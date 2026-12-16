(function () {
  "use strict";

  const form = document.getElementById("document-upload-form");
  const fileInput = document.getElementById("document-file");
  const uploadButton = document.getElementById("upload-document");
  const statusMessage = document.getElementById("document-status");
  const documentList = document.getElementById("document-list");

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

  function showMessage(message, isError) {
    statusMessage.className = `status-message${isError ? " error" : ""}`;
    statusMessage.textContent = message;
  }

  async function loadDocuments() {
    documentList.replaceChildren();
    try {
      const response = await fetch("/api/document/", {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
      const payload = await response.json();
      if (!response.ok || !Array.isArray(payload)) {
        throw new Error(payload.detail || "Unable to load documents.");
      }
      if (!payload.length) {
        const row = element("tr");
        const cell = element("td", "empty-note", "No documents uploaded yet.");
        cell.colSpan = 4;
        row.appendChild(cell);
        documentList.appendChild(row);
        return;
      }
      payload.forEach((document) => {
        const row = element("tr");
        row.appendChild(element("td", "document-table-title", document.title));
        row.appendChild(element("td", "", (document.file_type || "").toUpperCase()));
        row.appendChild(element(
          "td",
          "",
          document.uploaded_at ? new Date(document.uploaded_at).toLocaleString() : "Unavailable"
        ));
        const statusCell = element("td");
        statusCell.appendChild(element(
          "span",
          `document-status-badge ${document.status || "uploaded"}`,
          document.status || "uploaded"
        ));
        row.appendChild(statusCell);
        documentList.appendChild(row);
      });
    } catch (error) {
      const row = element("tr");
      const cell = element("td", "empty-note", error.message || "Unable to load documents.");
      cell.colSpan = 4;
      row.appendChild(cell);
      documentList.appendChild(row);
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
      const payload = await response.json();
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
