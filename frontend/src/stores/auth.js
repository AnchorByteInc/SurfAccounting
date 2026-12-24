import { defineStore } from "pinia";
import api, { refreshSession } from "../services/api";
import mfaService from "../services/mfaService";
import setupService from "../services/setupService";
import { apiErrorMessage } from "../utils/apiErrors";
import {
  clearTokens,
  getAccessToken,
  getRefreshToken,
  storeTokens,
} from "../utils/session";

/**
 * Who is signed in, and the two credentials that say so.
 *
 * The session is a pair now: a short access token for requests and a refresh
 * token that is spent on every refresh. Both are kept in `localStorage` through
 * `utils/session`, because the axios client has to read them without a store.
 */
export const useAuthStore = defineStore("auth", {
  state: () => ({
    user: null,
    accessToken: getAccessToken(),
    refreshToken: getRefreshToken(),
    /**
     * The answer to `GET /api/setup/status`, or `null` until it has been asked.
     * Cached because the router guard needs it on every navigation to a public
     * screen, and invalidated by `markSetupComplete()` once it changes.
     */
    setupStatus: null,
  }),

  getters: {
    /** Kept alongside `accessToken`: the rest of the SPA reads `token`. */
    token: (state) => state.accessToken,
    isAuthenticated: (state) => Boolean(state.accessToken),
    isAdmin: (state) => Boolean(state.user?.is_admin),
    setupRequired: (state) => state.setupStatus?.required === true,
    setupDefaultUsername: (state) =>
      state.setupStatus?.default_username || "admin",
  },

  actions: {
    /** Store a token pair, and the identity that goes with it when there is one. */
    setSession(accessToken, refreshToken, user = null) {
      this.accessToken = accessToken || null;
      this.refreshToken = refreshToken || null;
      storeTokens(accessToken, refreshToken);
      if (user) this.user = user;
    },

    setUser(user) {
      this.user = user;
    },

    clearSession() {
      this.user = null;
      this.accessToken = null;
      this.refreshToken = null;
      clearTokens();
    },

    /**
     * Sign in.
     *
     * Rejects with the API's own sentence, so the screen can say that the
     * account is locked for a minute, that it has been disabled, or that the
     * password is wrong — three different problems that used to read the same.
     *
     * An account with a second factor is answered with `{ mfa_required,
     * mfa_token, expires_in }` and **no tokens at all**: the password is right,
     * the sign-in is not finished, and the caller has to collect a code before
     * there is a session. That answer is returned as it came, so the screen can
     * tell the two apart; a completed sign-in still returns the identity.
     */
    async login(username, password) {
      try {
        const response = await api.post("/auth/login", { username, password });
        const data = response.data || {};
        if (data.mfa_required) return data;

        const { access_token: accessToken, refresh_token, user } = data;
        this.setSession(accessToken, refresh_token, user);
        return this.user;
      } catch (error) {
        throw new Error(
          apiErrorMessage(error, "Sign-in failed. Please try again."),
          { cause: error },
        );
      }
    },

    /**
     * Finish a sign-in that was challenged for a code (M-17).
     *
     * The pending token is what proves the password was already given, so this
     * needs no session of its own; the pair it answers with is stored through the
     * same `setSession` the password-only path uses, which is what makes the rest
     * of the application unable to tell the two apart afterwards.
     */
    async verifyMfa(mfaToken, code) {
      try {
        const response = await mfaService.verify(mfaToken, code);
        const {
          access_token: accessToken,
          refresh_token,
          user,
        } = response.data || {};
        this.setSession(accessToken, refresh_token, user);
        return this.user;
      } catch (error) {
        throw new Error(
          apiErrorMessage(error, "That code could not be checked."),
          { cause: error },
        );
      }
    },

    /** Re-read the signed-in identity, which is where `is_admin` comes from. */
    async fetchUser() {
      const response = await api.get("/auth/me");
      const data = response.data || {};
      this.user = data.user || data;
      return this.user;
    },

    /**
     * Exchange the refresh token for a new pair.
     *
     * The exchange is shared with the API client (one refresh in flight at a
     * time, and the rotated pair is stored there), so this only mirrors the
     * result into the store.
     */
    async refresh() {
      const accessToken = await refreshSession();
      if (!accessToken) throw new Error("There is no session to refresh.");
      this.accessToken = accessToken;
      this.refreshToken = getRefreshToken();
      return accessToken;
    },

    /**
     * Sign out: end the session on the server, then forget it here.
     *
     * Revoking server-side is what makes signing out mean something — the
     * access token goes on the denylist and the refresh token is spent — but a
     * request that fails (a session that has already ended, a server that is
     * unreachable) must still leave the browser signed out.
     */
    async logout() {
      const refreshToken = this.refreshToken || getRefreshToken();
      try {
        await api.post(
          "/auth/logout",
          refreshToken ? { refresh_token: refreshToken } : {},
        );
      } catch {
        // Already ended, or the API is unreachable: local state is cleared below.
      } finally {
        this.clearSession();
      }
    },

    /**
     * Change the signed-in person's password.
     *
     * The call ends every session opened with the old password, this one
     * included, so the pair it returns is what keeps them signed in rather than
     * logging them out.
     */
    async changePassword(currentPassword, newPassword) {
      try {
        const response = await api.post("/auth/change-password", {
          current_password: currentPassword,
          new_password: newPassword,
        });
        const { access_token: accessToken, refresh_token: refreshToken } =
          response.data || {};
        this.setSession(accessToken, refreshToken);
        return response.data;
      } catch (error) {
        throw new Error(
          apiErrorMessage(error, "Could not change your password."),
          { cause: error },
        );
      }
    },

    /**
     * Whether this installation still has to be claimed, asked once and cached.
     *
     * A status that cannot be read must not lock anybody out of the sign-in
     * screen: a claimed installation answers `200`, so a failure here is a
     * network or server problem rather than an empty database.
     */
    async checkSetup({ force = false } = {}) {
      if (this.setupStatus && !force) return this.setupStatus.required;

      try {
        const response = await setupService.getStatus();
        const data = response.data || {};
        this.setupStatus = {
          required: Boolean(data.required),
          default_username: data.default_username || "admin",
        };
      } catch {
        this.setupStatus = { required: false, default_username: "admin" };
      }

      return this.setupStatus.required;
    },

    /** Forget a cached "required" as soon as the account has been created. */
    markSetupComplete() {
      this.setupStatus = {
        required: false,
        default_username: this.setupDefaultUsername,
      };
    },
  },
});
