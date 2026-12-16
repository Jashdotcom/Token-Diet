(function () {
  "use strict";

  const form = document.getElementById("document-upload-form");
  const fileInput = document.getElementById("document-file");
  const uploadButton = document.getElementById("upload-document");
  const statusMessage = document.getElementById("document-status");
  const documentList = document.getElementById("document-list");
  let documents = [];

  function setTextContent(target, text) {
    const node = typeof target === "string"
      ? document.getElementById(target)
      : target;
    if (node) node.textContent = text;
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) setTextContent(node, text);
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
    if (statusMessage) {
      statusMessage.className = `status-message${isError ? " error" : ""}`;
    }
    setTextContent(statusMessage, message);
  }

  function renderStats(stats) {
    const counts = stats.statuses || {};
    setTextContent("document-count", Number(stats.document_count) || 0);
    setTextContent("chunk-count", Number(stats.chunk_count) || 0);
    setTextContent("processed-count", Number(counts.processed) || 0);
    const failedCount = Number(counts.failed) || 0;
    setTextContent("failed-count", failedCount);
    setTextContent(
      "failed-subtext",
      failedCount > 0 ? "Needs attention" : "Failed to process"
    );
  }

  function renderDocuments() {
    documentList.replaceChildren();
    if (!documents.length) {
      const row = element("tr");
      const cell = element("td", "empty-note", "No documents uploaded yet.");
      cell.colSpan = 4;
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
    loadingCell.colSpan = 4;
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
      cell.colSpan = 4;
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

  document.getElementById("refresh-documents").addEventListener("click", loadDocuments);
  loadDocuments();
})();
