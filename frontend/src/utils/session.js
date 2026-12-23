/**
 * The credentials of a signed-in session, and the one-shot message that belongs
 * to the screen after it.
 *
 * They live in `localStorage` rather than only in the store because the axios
 * client has to read them: it cannot import the Pinia store (the store imports
 * the client) and it runs outside a component, where no store is active. One
 * module owns the keys, so the client and the store cannot drift apart.
 */

/**
 * The access token. The key is the one the SPA has always used, so a session
 * that predates the refresh token keeps working.
 */
export const ACCESS_TOKEN_KEY = "token";

/**
 * The refresh token, stored beside the access token. Every refresh spends the
 * refresh token it presents, so this is rewritten whenever the API hands back a
 * new pair.
 */
export const REFRESH_TOKEN_KEY = "refresh_token";

/**
 * Where a one-shot message for the next screen is parked — why a session ended,
 * or that setup completed. `sessionStorage` and not the URL: a message in the
 * address bar survives a reload and ends up in a bookmarked link.
 */
const NOTICE_KEY = "session_notice";

export function getAccessToken() {
  return localStorage.getItem(ACCESS_TOKEN_KEY);
}

export function getRefreshToken() {
  return localStorage.getItem(REFRESH_TOKEN_KEY);
}

/** Store the pair the API issued, replacing whatever was there. */
export function storeTokens(accessToken, refreshToken) {
  if (accessToken) localStorage.setItem(ACCESS_TOKEN_KEY, accessToken);
  if (refreshToken) localStorage.setItem(REFRESH_TOKEN_KEY, refreshToken);
}

export function clearTokens() {
  localStorage.removeItem(ACCESS_TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);
}

export function setNotice(message) {
  if (message) sessionStorage.setItem(NOTICE_KEY, message);
}

/** The parked message, removed as it is read, so it is shown exactly once. */
export function takeNotice() {
  const message = sessionStorage.getItem(NOTICE_KEY);
  sessionStorage.removeItem(NOTICE_KEY);
  return message;
}
