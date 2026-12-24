import api from "./api";

export default {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getAccounts(params, config) {
    return api.get("/accounts", { params, ...config });
  },
  getAccount(id) {
    return api.get(`/accounts/${id}`);
  },
  createAccount(data) {
    return api.post("/accounts", data);
  },
  updateAccount(id, data) {
    return api.put(`/accounts/${id}`, data);
  },
  deleteAccount(id) {
    return api.delete(`/accounts/${id}`);
  },
};
