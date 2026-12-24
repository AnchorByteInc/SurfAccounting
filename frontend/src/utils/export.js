/**
 * Downloading a list or a report as the file the API already offers (M-22).
 *
 * Every paginated list endpoint and every `/api/reports/*` GET answers
 * `?format=csv` with a `text/csv` attachment, built from the same filtered query
 * as the JSON it would otherwise send. The export is therefore the screen's own
 * request with one parameter added — not a second description of what the list
 * contains — so the file can never disagree with the rows on screen.
 *
 * The request is the caller's service function, called as `(params, config)`,
 * which is why each list getter in `services/` takes an optional axios config as
 * its second argument.
 */

import { filenameFromDisposition, saveBlob } from "./download";

/**
 * Fetch `params` as a CSV and hand it to the browser as a download.
 *
 * The name comes from the `Content-Disposition` header, because that is the one
 * place the API says what the file is called; `fallbackName` covers a proxy that
 * stripped the header. Returns the filename that was used, which is what a test
 * (and a caller that wants to say what it saved) needs.
 */
export async function downloadCsv(
  request,
  params = {},
  fallbackName = "export.csv",
) {
  const response = await request(
    { ...params, format: "csv" },
    // A file rather than JSON: axios would otherwise parse the body as text and
    // hand back a string that no longer knows its content type.
    { responseType: "blob" },
  );

  const filename =
    filenameFromDisposition(response.headers?.["content-disposition"]) ||
    fallbackName;
  saveBlob(response.data, filename);
  return filename;
}
