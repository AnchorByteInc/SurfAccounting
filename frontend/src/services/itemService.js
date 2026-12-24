import api from "./api";

export default {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getItems(params, config) {
    return api.get("/items", { params, ...config });
  },
  getItem(id) {
    return api.get(`/items/${id}`);
  },
  createItem(data) {
    return api.post("/items", data);
  },
  updateItem(id, data) {
    return api.put(`/items/${id}`, data);
  },
  deleteItem(id) {
    return api.delete(`/items/${id}`);
  },
};
