import api from "./api";

export default {
  /**
   * Whether this installation still has to be claimed. Public: the SPA asks
   * before it holds a token, because an empty database has no account to sign
   * in with.
   */
  getStatus() {
    return api.get("/setup/status");
  },
  /**
   * Create the first administrator. Answers `201` with the created user, `400`
   * with the reason a password or address was refused, `409` when the
   * installation has already been set up, and `429` while the address is
   * throttled.
   */
  complete(data) {
    return api.post("/setup", data);
  },
};
