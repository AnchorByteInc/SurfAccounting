import api from "./api";

// Recurring templates: the invoice or bill a business raises every period (M-14).
// A template generates a **draft**, so nothing here posts anything to the ledger,
// and a run is explicit — there is no scheduler in this application.
export default {
  getRecurringDocuments(params) {
    return api.get("/recurring", { params });
  },
  getRecurringDocument(id) {
    return api.get(`/recurring/${id}`);
  },
  createRecurringDocument(data) {
    return api.post("/recurring", data);
  },
  updateRecurringDocument(id, data) {
    return api.put(`/recurring/${id}`, data);
  },
  // Deletes the template only: the documents it already generated are ordinary
  // invoices and bills by now and stay where they are.
  deleteRecurringDocument(id) {
    return api.delete(`/recurring/${id}`);
  },
  // Suspends a template without ending it, and lets it generate again.
  pauseRecurringDocument(id) {
    return api.post(`/recurring/${id}/pause`);
  },
  resumeRecurringDocument(id) {
    return api.post(`/recurring/${id}/resume`);
  },
  /**
   * Generate the next document from one template.
   *
   * `dryRun` reports what would be generated and writes nothing. A template that
   * is paused, finished or simply not due yet answers `400` with the reason, which
   * the screen shows as it is.
   */
  runRecurringDocument(id, { asOf, dryRun = false } = {}) {
    return api.post(`/recurring/${id}/run`, null, {
      params: runParams({ asOf, dryRun }),
    });
  },
  /**
   * Generate every document that is due, one per period owed.
   *
   * Called first with `dryRun: true`, which is what the confirmation dialog lists
   * before the real run writes anything.
   */
  runDueRecurringDocuments({ asOf, dryRun = false } = {}) {
    return api.post("/recurring/run", null, {
      params: runParams({ asOf, dryRun }),
    });
  },
};

// The API reads `as_of` and `dry_run` from the query string or the body, and a
// query string is what a cron script would use; `dry_run=1` is the form its flag
// parser accepts. An unset `as_of` is left out so the API dates the run itself.
function runParams({ asOf, dryRun }) {
  const params = {};
  if (asOf) params.as_of = asOf;
  if (dryRun) params.dry_run = 1;
  return params;
}
