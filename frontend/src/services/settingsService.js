import api from "./api";

export default {
  getSettingsList(params) {
    return api.get("/settings", { params });
  },
  getSettings(id) {
    return api.get(`/settings/${id}`);
  },
  createSettings(data) {
    return api.post("/settings", data);
  },
  updateSettings(id, data) {
    return api.put(`/settings/${id}`, data);
  },
  deleteSettings(id) {
    return api.delete(`/settings/${id}`);
  },
  uploadLogo(file, kind = "app") {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("kind", kind);
    return api.post("/settings/upload-logo", formData, {
      headers: {
        "Content-Type": "multipart/form-data",
      },
    });
  },
};
