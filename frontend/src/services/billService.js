import api from "./api";

export default {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getBills(params, config) {
    return api.get("/bills", { params, ...config });
  },
  getBill(id) {
    return api.get(`/bills/${id}`);
  },
  createBill(data) {
    return api.post("/bills", data);
  },
  updateBill(id, data) {
    return api.put(`/bills/${id}`, data);
  },
  deleteBill(id) {
    return api.delete(`/bills/${id}`);
  },
  // Cancels a posted bill the only way the books allow: the bill and its number
  // stay, and a reversing entry takes its amount back out of the ledger.
  voidBill(id, data) {
    return api.post(`/bills/${id}/void`, data);
  },
  // Approves the bill. `overrideCreditLimit` is the administrator's deliberate
  // decision to exceed the vendor's credit limit (M-16); the API checks the role,
  // so the flag alone grants nothing.
  approveBill(id, { overrideCreditLimit = false } = {}) {
    return api.post(`/bills/${id}/post`, null, {
      params: overrideCreditLimit ? { override_credit_limit: true } : undefined,
    });
  },
  // The bill as the API renders it, for the copy the vendor is sent (M-07). It
  // comes back as a file rather than JSON, so axios has to keep the body a Blob
  // instead of parsing it.
  getBillPdf(id) {
    return api.get(`/bills/${id}/pdf`, { responseType: "blob" });
  },
  // Bill lines
  getBillLines(params) {
    return api.get("/bill_lines", { params });
  },
  getBillLine(id) {
    return api.get(`/bill_lines/${id}`);
  },
  createBillLine(data) {
    return api.post("/bill_lines", data);
  },
  updateBillLine(id, data) {
    return api.put(`/bill_lines/${id}`, data);
  },
  deleteBillLine(id) {
    return api.delete(`/bill_lines/${id}`);
  },
  // Vendor Payments
  getVendorPayments(params) {
    return api.get("/vendor_payments", { params });
  },
  createVendorPayment(data) {
    return api.post("/vendor_payments", data);
  },
};
