/**
 * Saving a file the API sent back.
 *
 * A download is answered with a Blob and named by the `Content-Disposition`
 * header, so the browser never sees a filename of its own: the caller has to
 * read the header, or invent a name when a proxy stripped it.
 */

/**
 * The filename a `Content-Disposition` header asks for, or an empty string.
 *
 * Handles both forms of RFC 6266: the plain `filename=` and the percent-encoded
 * `filename*=UTF-8''…` that a non-ASCII name is sent in. The latter wins when
 * both are present, because it is the one that survives the encoding.
 */
export function filenameFromDisposition(disposition) {
  if (typeof disposition !== "string") return "";

  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (encoded) {
    const value = encoded[1].trim();
    try {
      return decodeURIComponent(value);
    } catch {
      // A malformed escape sequence: the raw value is still better than none.
      return value;
    }
  }

  const plain = disposition.match(/filename="?([^";]+)"?/i);
  return plain ? plain[1].trim() : "";
}

/**
 * Hand a Blob to the browser as a download under the given name.
 *
 * The anchor is temporary and never shown; its object URL is released once the
 * click has been dispatched, so the Blob does not stay in memory for the rest of
 * the session.
 */
export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
