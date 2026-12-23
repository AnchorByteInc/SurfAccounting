/**
 * Dates as a person reads them.
 *
 * A timestamp from the API is ISO-8601 UTC, and every screen that shows one
 * wants the reader's own locale — so the conversion lives here rather than being
 * repeated as `new Date(value).toLocaleDateString()` in each view. A missing or
 * unparseable value renders as an empty string, because a record without a
 * timestamp is a normal state (an account that has never signed in, a key that
 * has never been used) and not an error worth showing.
 */

const DATE_OPTIONS = { dateStyle: "medium" };
const DATE_TIME_OPTIONS = { dateStyle: "medium", timeStyle: "short" };

function toDate(value) {
  if (!value) return null;
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** `12 Mar 2026` — the day something happened, in the reader's locale. */
export function formatDate(value) {
  const date = toDate(value);
  return date ? date.toLocaleDateString(undefined, DATE_OPTIONS) : "";
}

/** `12 Mar 2026, 14:05` — the moment something happened. */
export function formatDateTime(value) {
  const date = toDate(value);
  return date ? date.toLocaleString(undefined, DATE_TIME_OPTIONS) : "";
}
