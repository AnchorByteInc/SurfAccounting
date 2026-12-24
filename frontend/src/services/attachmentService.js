import api from "./api";

/**
 * Supporting documents filed against an invoice or a bill (M-06).
 *
 * Both documents are served by the same endpoints, so `kind` picks the parent
 * path instead of every caller building a URL of its own. A file that has been
 * filed is then addressed on its own (`/attachments/<id>`), which is what lets
 * one panel serve both documents.
 */
const PARENT_PATHS = { invoice: "invoices", bill: "bills" };

function parentPath(kind) {
  const path = PARENT_PATHS[kind];
  if (!path) throw new Error(`Unknown document kind "${kind}".`);
  return path;
}

export default {
  // Metadata only: the bytes have a URL of their own, so listing a document's
  // files never pulls them through the JSON response.
  getAttachments(kind, documentId) {
    return api.get(`/${parentPath(kind)}/${documentId}/attachments`);
  },
  // `multipart/form-data` with the file in a part named `file`. The boundary is
  // the browser's to add, so the header only names the type, as
  // `reconciliationService.importStatement` does.
  uploadAttachment(kind, documentId, file) {
    const formData = new FormData();
    formData.append("file", file);
    return api.post(
      `/${parentPath(kind)}/${documentId}/attachments`,
      formData,
      {
        headers: {
          "Content-Type": "multipart/form-data",
        },
      },
    );
  },
  // The stored bytes, served under the name the file was filed as.
  downloadAttachment(id) {
    return api.get(`/attachments/${id}`, { responseType: "blob" });
  },
  deleteAttachment(id) {
    return api.delete(`/attachments/${id}`);
  },
};
