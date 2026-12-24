import api from "./api";

export default {
  getUsers() {
    return api.get("/users");
  },
  createUser(data) {
    return api.post("/users", data);
  },
  updateUser(id, data) {
    return api.put(`/users/${id}`, data);
  },
  deleteUser(id) {
    return api.delete(`/users/${id}`);
  },
  /**
   * The modules an account may be granted write rights on, and the signed-in
   * account's own approval limit (M-11).
   *
   * Asked rather than hard-coded: a module the API does not enforce must not be
   * offered on the form, and a new one shows up here without the SPA changing.
   */
  getPermissions() {
    return api.get("/permissions");
  },
  forgotPassword(email) {
    return api.post("/auth/forgot-password", { email });
  },
  resetPassword(data) {
    return api.post("/auth/reset-password", data);
  },
};
