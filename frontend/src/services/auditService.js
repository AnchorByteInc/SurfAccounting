import api from "./api";

/**
 * Reading the audit trail (M-12).
 *
 * Three thin wrappers, one per route, because the screen needs all three and
 * nothing else: a page of entries, the filter values that actually occur in the
 * table, and a single entry (kept for a permalink, even though the screen reads
 * the before/after out of the page it already has).
 *
 * The filters travel as query parameters untouched — an empty string is dropped
 * by the caller rather than here, because only the caller knows which of them it
 * means to send.
 */
export default {
  // `config` carries the CSV export's `responseType: "blob"` (M-22).
  getEntries(params, config) {
    return api.get("/audit-log", { params, ...config });
  },
  getEntry(id) {
    return api.get(`/audit-log/${id}`);
  },
  getFacets() {
    return api.get("/audit-log/facets");
  },
};
