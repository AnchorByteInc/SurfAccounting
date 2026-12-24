import api from "./api";

export default {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getCustomers(params, config) {
    return api.get("/customers", { params, ...config });
  },
  getCustomer(id) {
    return api.get(`/customers/${id}`);
  },
  createCustomer(data) {
    return api.post("/customers", data);
  },
  updateCustomer(id, data) {
    return api.put(`/customers/${id}`, data);
  },
  deleteCustomer(id) {
    return api.delete(`/customers/${id}`);
  },
};
