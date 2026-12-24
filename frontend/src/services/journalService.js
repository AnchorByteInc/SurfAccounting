import api from "./api";

export const journalService = {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getJournalEntries(params, config) {
    return api.get("/journal_entries", { params, ...config });
  },
  getJournalEntry(id) {
    return api.get(`/journal_entries/${id}`);
  },
  createJournalEntry(data) {
    return api.post("/journal_entries", data);
  },
  updateJournalEntry(id, data) {
    return api.put(`/journal_entries/${id}`, data);
  },
  deleteJournalEntry(id) {
    return api.delete(`/journal_entries/${id}`);
  },
  // The correction path for a posting that has already been reported on: the
  // original stays exactly as it was, and its mirror image is posted dated in an
  // open period. `date` is optional — the API defaults it to today.
  reverseJournalEntry(id, date) {
    return api.post(`/journal_entries/${id}/reverse`, date ? { date } : {});
  },
};

export default journalService;
