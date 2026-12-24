import api from "./api";

export default {
  // `config` is the axios config the CSV export adds (`responseType: "blob"`),
  // so the list and its `?format=csv` file come from one getter (M-22).
  getInvoices(params, config) {
    return api.get("/invoices", { params, ...config });
  },
  getInvoice(id) {
    return api.get(`/invoices/${id}`);
  },
  createInvoice(data) {
    return api.post("/invoices", data);
  },
  updateInvoice(id, data) {
    return api.put(`/invoices/${id}`, data);
  },
  deleteInvoice(id) {
    return api.delete(`/invoices/${id}`);
  },
  // Cancels a posted invoice the only way the books allow: the invoice and its
  // number stay, and a reversing entry takes its amount back out of the ledger.
  voidInvoice(id, data) {
    return api.post(`/invoices/${id}/void`, data);
  },
  // Posts the invoice. `overrideCreditLimit` is the administrator's deliberate
  // decision to exceed the customer's credit limit (M-16); the API checks the
  // role, so the flag alone grants nothing.
  approveInvoice(id, { overrideCreditLimit = false } = {}) {
    return api.post(`/invoices/${id}/post`, null, {
      params: overrideCreditLimit ? { override_credit_limit: true } : undefined,
    });
  },
  // Marks an approved invoice as sent to the customer. The ledger entry was
  // already posted on approval, so this has no financial impact.
  sendInvoice(id) {
    return api.post(`/invoices/${id}/send`);
  },
  // Completes a posted invoice that has nothing left to collect, e.g. a
  // zero-value invoice issued for documentation purposes.
  markInvoicePaid(id) {
    return api.post(`/invoices/${id}/mark-paid`);
  },
  // The invoice as the API renders it, which is the copy the customer is sent
  // (M-07). It comes back as a file rather than JSON, so axios has to keep the
  // body a Blob instead of parsing it.
  getInvoicePdf(id) {
    return api.get(`/invoices/${id}/pdf`, { responseType: "blob" });
  },
  // E-mails the invoice with that PDF attached. The API refuses a draft, an
  // invoice whose customer has no address, and a deployment without a mail
  // provider; a delivery it accepts advances an approved invoice to `sent`.
  emailInvoice(id, data = {}) {
    return api.post(`/invoices/${id}/email`, data);
  },
  // Invoice lines (usually handled within the invoice creation/update, but available)
  getInvoiceLines(params) {
    return api.get("/invoice_lines", { params });
  },
  getInvoiceLine(id) {
    return api.get(`/invoice_lines/${id}`);
  },
  createInvoiceLine(data) {
    return api.post("/invoice_lines", data);
  },
  updateInvoiceLine(id, data) {
    return api.put(`/invoice_lines/${id}`, data);
  },
  deleteInvoiceLine(id) {
    return api.delete(`/invoice_lines/${id}`);
  },
};
