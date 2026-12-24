import api from "./api";

export default {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getVendors(params, config) {
    return api.get("/vendors", { params, ...config });
  },
  getVendor(id) {
    return api.get(`/vendors/${id}`);
  },
  createVendor(data) {
    return api.post("/vendors", data);
  },
  updateVendor(id, data) {
    return api.put(`/vendors/${id}`, data);
  },
  deleteVendor(id) {
    return api.delete(`/vendors/${id}`);
  },
};
