import api from "./api";

// Credit notes: the document that corrects a posted invoice without voiding it
// (M-03). A note is numbered and dated like an invoice, and its own lifecycle
// endpoints (`/post`, `/apply`, `/void`) are the only way its status changes —
// a plain update is refused once the note has reached the ledger.
export default {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getCreditNotes(params, config) {
    return api.get("/credit_notes", { params, ...config });
  },
  getCreditNote(id) {
    return api.get(`/credit_notes/${id}`);
  },
  createCreditNote(data) {
    return api.post("/credit_notes", data);
  },
  // Drafts only: a posted note's amounts are in the ledger and the API refuses
  // to rewrite them (and refuses `status`/`credit_note_number` on any update).
  updateCreditNote(id, data) {
    return api.put(`/credit_notes/${id}`, data);
  },
  deleteCreditNote(id) {
    return api.delete(`/credit_notes/${id}`);
  },
  // Posts a draft: debits the revenue and the tax, credits A/R. A note that names
  // an invoice becomes `applied`, one that names nothing stays an open credit.
  postCreditNote(id) {
    return api.post(`/credit_notes/${id}/post`);
  },
  // Attaches an open credit to the invoice it settles.
  applyCreditNote(id, invoiceId) {
    return api.post(`/credit_notes/${id}/apply`, { invoice_id: invoiceId });
  },
  // Keeps the note, its number and its entry, and posts a reversal.
  voidCreditNote(id, data) {
    return api.post(`/credit_notes/${id}/void`, data);
  },
  // The printed note comes back as a file rather than JSON, so axios has to keep
  // the body a Blob instead of parsing it.
  getCreditNotePdf(id) {
    return api.get(`/credit_notes/${id}/pdf`, { responseType: "blob" });
  },
  // Credit note lines. A new note carries its lines in the create payload; these
  // are for changing the lines of a note that already exists.
  getCreditNoteLines(params) {
    return api.get("/credit_note_lines", { params });
  },
  getCreditNoteLine(id) {
    return api.get(`/credit_note_lines/${id}`);
  },
  createCreditNoteLine(data) {
    return api.post("/credit_note_lines", data);
  },
  updateCreditNoteLine(id, data) {
    return api.put(`/credit_note_lines/${id}`, data);
  },
  deleteCreditNoteLine(id) {
    return api.delete(`/credit_note_lines/${id}`);
  },
};
