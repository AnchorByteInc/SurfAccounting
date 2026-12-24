import api from "./api";

export default {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getPayments(params, config) {
    return api.get("/payments", { params, ...config });
  },
  getPayment(id) {
    return api.get(`/payments/${id}`);
  },
  createPayment(data) {
    return api.post("/payments", data);
  },
  updatePayment(id, data) {
    return api.put(`/payments/${id}`, data);
  },
  deletePayment(id) {
    return api.delete(`/payments/${id}`);
  },
  // Applies a receipt that settles nothing yet to the invoice it was for (M-05).
  // The money is already in the ledger, so naming the document settles it without
  // restating the entry the receipt posted.
  applyPayment(id, invoiceId) {
    return api.post(`/payments/${id}/apply`, { invoice_id: invoiceId });
  },
  // Vendor payments
  getVendorPayments(params, config) {
    return api.get("/vendor_payments", { params, ...config });
  },
  getVendorPayment(id) {
    return api.get(`/vendor_payments/${id}`);
  },
  createVendorPayment(data) {
    return api.post("/vendor_payments", data);
  },
  updateVendorPayment(id, data) {
    return api.put(`/vendor_payments/${id}`, data);
  },
  deleteVendorPayment(id) {
    return api.delete(`/vendor_payments/${id}`);
  },
  // The mirror of `applyPayment`: a prepayment to a vendor, settled against the
  // bill it was for (M-05).
  applyVendorPayment(id, billId) {
    return api.post(`/vendor_payments/${id}/apply`, { bill_id: billId });
  },
};
