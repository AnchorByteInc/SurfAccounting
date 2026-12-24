/**
 * Readable messages out of a failed API request.
 *
 * The API answers a rejected payload with marshmallow's per-field map —
 * `{ "email": ["Not a valid email address."] }` — and everything else with a
 * sentence under `message` or `msg`. A form needs both: the per-field messages
 * next to the inputs that caused them, and one general sentence for failures
 * that do not belong to a single field.
 */

// Keys that carry a whole-response message rather than a form field.
const RESPONSE_KEYS = new Set(["message", "msg", "error", "_schema"]);

/**
 * What a banner says when the request never reached the API at all.
 *
 * axios describes that case with its own wording — "Network Error", "timeout of
 * 0ms exceeded" — which is accurate and tells the person reading the banner
 * nothing they can act on. From the browser, an API that is not running, an API
 * that was restarted mid-request and a machine that is offline all look the
 * same, so the sentence names the two things worth checking instead.
 */
const UNREACHABLE =
  "The server could not be reached. Check your connection, then try again.";

/**
 * Whether the failure happened before the API answered, rather than in it.
 *
 * axios puts `request` on every error it raises and `response` only on the ones
 * that came back with a status, so a request that never landed is the error
 * with the first and without the second. Anything that is not an axios error is
 * left alone: an `Error` a service throws itself carries a message worth reading.
 */
function neverReachedApi(error) {
  return !error?.response && Boolean(error?.isAxiosError || error?.request);
}

function payload(error) {
  const data = error?.response?.data;
  if (!data || typeof data !== "object" || Array.isArray(data)) return null;
  return data;
}

/**
 * The per-field messages of a validation failure, keyed by field name and kept
 * as arrays so a field can report more than one rule.
 *
 * Returns an empty object when the request failed for another reason, so a
 * caller can tell "this field is wrong" from "this request failed".
 */
export function fieldErrors(error) {
  const data = payload(error);
  if (!data) return {};

  return Object.fromEntries(
    Object.entries(data)
      .filter(
        ([key, value]) =>
          !RESPONSE_KEYS.has(key) && Array.isArray(value) && value.length,
      )
      .map(([key, value]) => [key, value.map(String)]),
  );
}

/**
 * One sentence describing why the request failed, for a banner or an alert.
 *
 * Prefers the API's own wording, falls back to summarising a pure validation
 * payload, and finally to a sentence about a request that never landed.
 */
export function apiErrorMessage(error, fallback = "Something went wrong.") {
  const data = error?.response?.data;
  if (typeof data === "string" && data.trim()) return data.trim();

  const body = payload(error);
  if (body) {
    const schemaMessages = Array.isArray(body._schema) ? body._schema : [];
    const sentence = [body.message, body.msg, ...schemaMessages].find(
      (value) => typeof value === "string" && value.trim(),
    );
    if (sentence) return sentence.trim();

    const summary = Object.values(fieldErrors(error))
      .map((messages) => messages[0])
      .join(" ");
    if (summary) return summary;
  }

  // No response at all means the request never reached the API. Its own
  // wording is replaced with something the person can act on; the technical
  // detail is still in the console, where the caller logged it.
  if (neverReachedApi(error)) return UNREACHABLE;
  if (!error?.response && error?.message) return error.message;
  return fallback;
}

/**
 * One sentence describing why a download failed.
 *
 * A request made with `responseType: "blob"` receives its error body as a Blob
 * as well, so the JSON the API sent — and the `message` inside it — is invisible
 * to `apiErrorMessage`. It is read back out here; a body that is not JSON (an
 * HTML error page, or nothing at all) falls through to the normal handling.
 */
export async function blobErrorMessage(
  error,
  fallback = "Something went wrong.",
) {
  const data = error?.response?.data;
  if (typeof Blob !== "undefined" && data instanceof Blob) {
    try {
      const body = JSON.parse(await data.text());
      if (typeof body?.message === "string" && body.message.trim()) {
        return body.message.trim();
      }
    } catch {
      // Not a JSON body; the message below is the best available.
    }
  }
  return apiErrorMessage(error, fallback);
}
