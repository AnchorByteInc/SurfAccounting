import api from "./api";

// Quotes: an invoice seen one step earlier (M-14). A quote posts nothing and is
// not in the customer's balance, so the endpoints here are about the offer —
// sending it, recording what the customer decided, and turning an accepted one
// into a draft invoice.
export default {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getQuotes(params, config) {
    return api.get("/quotes", { params, ...config });
  },
  getQuote(id) {
    return api.get(`/quotes/${id}`);
  },
  createQuote(data) {
    return api.post("/quotes", data);
  },
  // Drafts only: a quote that has been sent is the record of what the customer was
  // offered, so the API refuses to rewrite it (and refuses `status` and the number
  // on any update).
  updateQuote(id, data) {
    return api.put(`/quotes/${id}`, data);
  },
  deleteQuote(id) {
    return api.delete(`/quotes/${id}`);
  },
  // The lifecycle steps, each of which validates the transition itself.
  sendQuote(id) {
    return api.post(`/quotes/${id}/send`);
  },
  acceptQuote(id) {
    return api.post(`/quotes/${id}/accept`);
  },
  declineQuote(id) {
    return api.post(`/quotes/${id}/decline`);
  },
  cancelQuote(id) {
    return api.post(`/quotes/${id}/cancel`);
  },
  // Raises the draft invoice the accepted quote becomes. Nothing is posted: the
  // answer carries both documents, and the invoice is approved like any other.
  convertQuote(id) {
    return api.post(`/quotes/${id}/convert`);
  },
  // The quote as the API renders it, for the copy the customer is sent. It comes
  // back as a file rather than JSON, so axios has to keep the body a Blob.
  getQuotePdf(id) {
    return api.get(`/quotes/${id}/pdf`, { responseType: "blob" });
  },
};
