import api from "./api";

// One reconciliation of one bank account over one period. The API answers every
// write with the summary the screen shows — the figures in it (cleared total,
// cleared balance, difference) are derived from the ledger and the statement, so
// the SPA always renders what it was last told rather than recomputing them.
export default {
  getReconciliations(params) {
    return api.get("/reconciliations", { params });
  },
  getReconciliation(id) {
    return api.get(`/reconciliations/${id}`);
  },
  createReconciliation(data) {
    return api.post("/reconciliations", data);
  },
  // Only a draft's statement balance and note may change after it is opened.
  updateReconciliation(id, data) {
    return api.put(`/reconciliations/${id}`, data);
  },
  // The bank's own export, sent unchanged: the API reads its header row.
  importStatement(id, file) {
    const formData = new FormData();
    formData.append("file", file);
    return api.post(`/reconciliations/${id}/statement`, formData, {
      headers: {
        "Content-Type": "multipart/form-data",
      },
    });
  },
  // A `PUT` because the ids are the whole set: a line left out is one the person
  // un-ticked, so the request replaces what the reconciliation holds.
  setClearedLines(id, journalEntryLineIds) {
    return api.put(`/reconciliations/${id}/cleared-lines`, {
      journal_entry_line_ids: journalEntryLineIds,
    });
  },
  completeReconciliation(id, data = {}) {
    return api.post(`/reconciliations/${id}/complete`, data);
  },
  // Drafts only.
  deleteReconciliation(id) {
    return api.delete(`/reconciliations/${id}`);
  },
};
