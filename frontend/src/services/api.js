import axios from "axios";
import {
  clearTokens,
  getAccessToken,
  getRefreshToken,
  setNotice,
  storeTokens,
} from "../utils/session";

const baseURL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:5001/api";

const api = axios.create({
  baseURL,
  headers: {
    "Content-Type": "application/json",
  },
});

// Add a request interceptor to add the JWT token if present
api.interceptors.request.use((config) => {
  const token = getAccessToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

/**
 * Endpoints where a `401` means "these credentials are wrong", not "the session
 * has ended".
 *
 * They are handed back to the screen that made the request so it can show the
 * API's own wording. Redirecting to the sign-in page instead is why a mistyped
 * password used to look like nothing had happened at all.
 *
 * `/auth/mfa/verify` belongs here for the same reason (M-17): its `401` says the
 * pending token expired or its account changed, and the person is already on the
 * code screen, where that sentence belongs.
 */
const CREDENTIAL_PATHS = [
  "/auth/login",
  "/auth/mfa/verify",
  "/auth/refresh",
  "/auth/forgot-password",
  "/auth/reset-password",
];

function isCredentialRequest(url = "") {
  return CREDENTIAL_PATHS.some((path) => url.includes(path));
}

/**
 * Refusals a refresh cannot repair.
 *
 * `session_ended` is a token from before a password change and `token_revoked`
 * is one that was signed out, and both mean the refresh token went with it. The
 * exchange would only be refused too, so the session is ended straight away
 * with the API's sentence, which is the one worth showing.
 */
const UNRECOVERABLE_ERRORS = new Set(["session_ended", "token_revoked"]);

/**
 * One refresh at a time.
 *
 * A page that fires six requests at once with an expired access token must
 * rotate the refresh token once, not six times: the first exchange spends it,
 * so the other five would fail and sign the person out mid-page.
 */
let refreshInFlight = null;

async function performRefresh() {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return null;

  // A bare axios call rather than `api`: the interceptors on this instance must
  // not see the refresh, or a refresh that fails would try to refresh itself.
  const response = await axios.post(`${baseURL}/auth/refresh`, null, {
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${refreshToken}`,
    },
  });

  const { access_token: accessToken, refresh_token: rotated } =
    response.data || {};
  storeTokens(accessToken, rotated);
  return accessToken || null;
}

/**
 * Exchange the stored refresh token for a new pair, returning the new access
 * token (or `null` when there is no session to refresh).
 *
 * The auth store delegates to this, so the store and the interceptor share one
 * in-flight refresh instead of racing each other for the same spent token.
 */
export function refreshSession() {
  if (!refreshInFlight) {
    refreshInFlight = performRefresh().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

/**
 * The session is over: forget it, park why on the way to the sign-in screen,
 * and go there.
 */
function endSession(message) {
  clearTokens();
  setNotice(message || "Your session ended. Sign in again.");
  if (window.location.pathname !== "/login") {
    window.location.href = "/login";
  }
}

// Add a response interceptor to handle errors
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const response = error.response;
    const config = error.config || {};

    if (!response || response.status !== 401) return Promise.reject(error);

    // Wrong credentials belong to the screen that asked, not to a redirect.
    if (isCredentialRequest(config.url)) return Promise.reject(error);

    // A retry that also answered 401 has nothing left to try: the token that was
    // just issued is refused as well, so the session really is over.
    if (config._sessionRetried) {
      endSession(response.data?.msg);
      return Promise.reject(error);
    }

    if (UNRECOVERABLE_ERRORS.has(response.data?.error)) {
      endSession(response.data?.msg);
      return Promise.reject(error);
    }

    if (!getRefreshToken()) {
      endSession(response.data?.msg);
      return Promise.reject(error);
    }

    try {
      const accessToken = await refreshSession();
      if (!accessToken) throw new Error("The session could not be refreshed.");
    } catch {
      // The refresh token is spent, revoked, or from before a password change:
      // there is nothing left to try, so the session is over. The API's own
      // sentence ("Your password changed, so this session ended…") is what the
      // sign-in screen shows.
      endSession(response.data?.msg);
      return Promise.reject(error);
    }

    // The request interceptor attaches the token that was just stored, so the
    // original call is simply made again.
    config._sessionRetried = true;
    return api(config);
  },
);

export default api;
