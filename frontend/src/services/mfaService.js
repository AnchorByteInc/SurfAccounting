import api from "./api";

/**
 * The second factor (M-17).
 *
 * Five calls, and the split between them is the point of the feature:
 *
 * * `verify` finishes a sign-in. It is public — the caller holds a pending token
 *   that proves the password and nothing else — so it belongs to the sign-in
 *   flow rather than to a signed-in session, and the auth store is what stores
 *   the pair it answers with.
 * * `enroll`, `confirm`, `disable` and `regenerateRecoveryCodes` all need a
 *   session, and each one changes the account the session belongs to.
 *
 * The secret and the recovery codes come back exactly once, in the answer to
 * `enroll` and `confirm`/`regenerateRecoveryCodes`; nothing here caches them.
 */
export default {
  verify(mfaToken, code) {
    return api.post("/auth/mfa/verify", { mfa_token: mfaToken, code });
  },
  enroll() {
    return api.post("/auth/mfa/enroll");
  },
  confirm(code) {
    return api.post("/auth/mfa/confirm", { code });
  },
  disable(password) {
    return api.post("/auth/mfa/disable", { password });
  },
  regenerateRecoveryCodes(password) {
    return api.post("/auth/mfa/recovery-codes", { password });
  },
};
