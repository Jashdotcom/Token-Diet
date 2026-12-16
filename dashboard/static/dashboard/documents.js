(function () {
  "use strict";

  const form = document.getElementById("document-upload-form");
  const fileInput = document.getElementById("document-file");
  const uploadButton = document.getElementById("upload-document");
  const statusMessage = document.getElementById("document-status");
  const documentList = document.getElementById("document-list");
  const deleteDialog = document.getElementById("delete-confirmation");
  const confirmDeleteButton = document.getElementById("confirm-delete");
  let documents = [];
  let pendingDeleteId = null;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function csrfToken() {
    const cookie = document.cookie.split("; ").find((item) => item.startsWith("csrftoken="));
    return cookie ? decodeURIComponent(cookie.split("=")[1]) : "";
  }

  async function responseJSON(response) {
    const text = await response.text();
    if (!text) return {};
    try {
      return JSON.parse(text);
    } catch (error) {
      throw new Error("The server returned an invalid response.");
    }
  }

  function showMessage(message, isError) {
    statusMessage.className = `status-message${isError ? " error" : ""}`;
    statusMessage.textContent = message;
  }

  function renderStats(stats) {
    const counts = stats.statuses || {};
    document.getElementById("document-count").textContent =
      Number(stats.document_count) || 0;
    document.getElementById("chunk-count").textContent =
      Number(stats.chunk_count) || 0;
    document.getElementById("processed-count").textContent =
      Number(counts.processed) || 0;
    document.getElementById("processing-count").textContent =
      Number(counts.processing) || 0;
    document.getElementById("failed-count").textContent =
      Number(counts.failed) || 0;
    document.getElementById("uploaded-count").textContent =
      Number(counts.uploaded) || 0;
  }

  function renderDocuments() {
    documentList.replaceChildren();
    if (!documents.length) {
      const row = element("tr");
      const cell = element("td", "empty-note", "No documents uploaded yet.");
      cell.colSpan = 5;
      row.appendChild(cell);
      documentList.appendChild(row);
      return;
    }

    documents.forEach((document) => {
      const row = element("tr");
      row.dataset.documentId = document.id;
      row.appendChild(element("td", "document-table-title", document.title));
      row.appendChild(element(
        "td",
        "",
        (document.file_type || "").replace(/^\./, "").toUpperCase()
      ));
      row.appendChild(element(
        "td",
        "",
        document.uploaded_at
          ? new Date(document.uploaded_at).toLocaleString()
          : "Unavailable"
      ));

      const status = document.status || "uploaded";
      const statusCell = element("td");
      const statusClass = ["uploaded", "processing", "processed", "failed"].includes(status)
        ? status
        : "unknown";
      statusCell.appendChild(element(
        "span",
        `document-status-badge ${statusClass}`,
        status
      ));
      row.appendChild(statusCell);

      const actions = element("td", "document-actions");
      const deleteButton = element("button", "button danger delete-document", "Delete");
      deleteButton.type = "button";
      deleteButton.dataset.documentId = document.id;
      deleteButton.setAttribute("aria-label", `Delete ${document.title}`);
      actions.appendChild(deleteButton);
      row.appendChild(actions);
      documentList.appendChild(row);
    });
  }

  async function loadStats() {
    const response = await fetch("/api/document/stats/", {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    const payload = await responseJSON(response);
    if (!response.ok) {
      throw new Error(payload.detail || "Unable to update document statistics.");
    }
    renderStats(payload);
  }

  async function loadDocuments() {
    documentList.replaceChildren();
    const loadingRow = element("tr");
    const loadingCell = element("td", "empty-note", "Loading documents…");
    loadingCell.colSpan = 5;
    loadingRow.appendChild(loadingCell);
    documentList.appendChild(loadingRow);

    try {
      const response = await fetch("/api/document/", {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
      const payload = await responseJSON(response);
      if (!response.ok) {
        throw new Error(payload.detail || "Unable to load documents.");
      }
      documents = Array.isArray(payload)
        ? payload
        : Array.isArray(payload.results)
          ? payload.results
          : null;
      if (!documents) throw new Error("The document API returned an invalid list.");
      renderDocuments();
      try {
        await loadStats();
      } catch (error) {
        showMessage(error.message || "Unable to update document statistics.", true);
      }
    } catch (error) {
      documents = [];
      const row = element("tr");
      const cell = element("td", "empty-note", error.message || "Unable to load documents.");
      cell.colSpan = 5;
      row.appendChild(cell);
      documentList.replaceChildren(row);
      showMessage(error.message || "Unable to load documents.", true);
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = fileInput.files[0];
    if (!file) return;
    uploadButton.disabled = true;
    showMessage("Uploading and processing document…", false);

    const extension = file.name.split(".").pop().toLowerCase();
    const body = new FormData();
    body.append("file", file);
    body.append("title", file.name.replace(/\.[^.]+$/, ""));
    body.append("file_type", extension);

    try {
      const response = await fetch("/api/document/", {
        method: "POST",
        credentials: "same-origin",
        headers: { Accept: "application/json", "X-CSRFToken": csrfToken() },
        body,
      });
      const payload = await responseJSON(response);
      if (!response.ok) {
        throw new Error(payload.error || payload.detail || "The document upload failed.");
      }
      showMessage(`“${payload.title}” uploaded and ${payload.status}.`, false);
      form.reset();
      await loadDocuments();
    } catch (error) {
      showMessage(error.message || "The document upload failed.", true);
      await loadDocuments();
    } finally {
      uploadButton.disabled = false;
    }
  });

  documentList.addEventListener("click", (event) => {
    const button = event.target.closest(".delete-document");
    if (!button) return;
    pendingDeleteId = button.dataset.documentId;
    deleteDialog.showModal();
  });

  document.getElementById("cancel-delete").addEventListener("click", () => {
    deleteDialog.close();
    pendingDeleteId = null;
  });

  deleteDialog.addEventListener("close", () => {
    pendingDeleteId = null;
    confirmDeleteButton.disabled = false;
  });

  confirmDeleteButton.addEventListener("click", async () => {
    if (!pendingDeleteId) return;
    const documentId = pendingDeleteId;
    const document = documents.find((item) => String(item.id) === String(documentId));
    confirmDeleteButton.disabled = true;
    confirmDeleteButton.textContent = "Deleting…";
    try {
      const response = await fetch(`/api/document/${encodeURIComponent(documentId)}/`, {
        method: "DELETE",
        credentials: "same-origin",
        headers: {
          Accept: "application/json",
          "X-CSRFToken": csrfToken(),
        },
      });
      const payload = await responseJSON(response);
      if (!response.ok) {
        const detail = typeof payload.detail === "string" ? payload.detail : "";
        if (
          response.status === 401 ||
          /authentication credentials were not provided/i.test(detail)
        ) {
          throw new Error("Sign in using the link in the page header, then try deleting this document again.");
        }
        if (response.status === 403 && /csrf/i.test(detail)) {
          throw new Error("Your security token expired. Refresh the page and try again.");
        }
        if (response.status === 403) {
          throw new Error("Your account is not permitted to delete this document.");
        }
        if (response.status === 404) {
          throw new Error("This document no longer exists. Refresh the list and try again.");
        }
        throw new Error(payload.detail || `Document deletion failed (${response.status}).`);
      }

      deleteDialog.close();
      documents = documents.filter((item) => String(item.id) !== String(documentId));
      renderDocuments();
      showMessage(`“${document ? document.title : "Document"}” deleted successfully.`, false);
      try {
        await loadStats();
      } catch (error) {
        showMessage(
          "The document was deleted, but its statistics could not be refreshed.",
          true
        );
      }
    } catch (error) {
      showMessage(error.message || "Document deletion failed.", true);
      deleteDialog.close();
    } finally {
      confirmDeleteButton.disabled = false;
      confirmDeleteButton.textContent = "Confirm Delete";
    }
  });

  document.getElementById("refresh-documents").addEventListener("click", loadDocuments);
  loadDocuments();
})();
