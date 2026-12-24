import api from "./api";

// Purchase orders: a bill seen one step earlier (M-14). An order commits the
// business to nothing in the ledger, so the endpoints here are about the order —
// sending it, recording that it arrived, and turning a received one into a draft
// bill.
export default {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getPurchaseOrders(params, config) {
    return api.get("/purchase_orders", { params, ...config });
  },
  getPurchaseOrder(id) {
    return api.get(`/purchase_orders/${id}`);
  },
  createPurchaseOrder(data) {
    return api.post("/purchase_orders", data);
  },
  // Drafts only: an order that has been sent is the record of what the vendor was
  // asked to supply, so the API refuses to rewrite it.
  updatePurchaseOrder(id, data) {
    return api.put(`/purchase_orders/${id}`, data);
  },
  deletePurchaseOrder(id) {
    return api.delete(`/purchase_orders/${id}`);
  },
  // The lifecycle steps, each of which validates the transition itself.
  sendPurchaseOrder(id) {
    return api.post(`/purchase_orders/${id}/send`);
  },
  receivePurchaseOrder(id) {
    return api.post(`/purchase_orders/${id}/receive`);
  },
  cancelPurchaseOrder(id) {
    return api.post(`/purchase_orders/${id}/cancel`);
  },
  // Raises the draft bill the received order becomes. Nothing is posted: the
  // answer carries both documents, and the bill is approved like any other.
  convertPurchaseOrder(id) {
    return api.post(`/purchase_orders/${id}/convert`);
  },
  // The order as the API renders it, for the copy the vendor is sent. It comes
  // back as a file rather than JSON, so axios has to keep the body a Blob.
  getPurchaseOrderPdf(id) {
    return api.get(`/purchase_orders/${id}/pdf`, { responseType: "blob" });
  },
};
