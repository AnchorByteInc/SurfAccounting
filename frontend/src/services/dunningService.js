import api from "./api";

// Dunning: the reminders for invoices nobody has paid (M-14). Nothing here posts
// to the ledger — a reminder is a request, not a transaction — and the list is
// computed from today's date rather than stored as a status.
export default {
  // Every overdue invoice, most overdue first, with its reminder history. `asOf`
  // asks the question on another day.
  getDunning(params) {
    return api.get("/dunning", { params });
  },
  // One invoice's reminders and state, overdue or not. An invoice that cannot be
  // reminded answers with `can_send: false` and the reason.
  getInvoiceDunning(invoiceId, params) {
    return api.get(`/dunning/${invoiceId}`, { params });
  },
  /**
   * Send the next reminder for one invoice, with the invoice attached.
   *
   * A refusal is a `400` carrying the reason (not overdue, nothing outstanding,
   * the reminder limit reached, or too soon after the last letter). A letter that
   * could not be e-mailed is still recorded and answers `201` with
   * `delivered: false` and a sentence saying so.
   */
  sendReminder(invoiceId, data = {}) {
    return api.post(`/dunning/${invoiceId}/remind`, data);
  },
  /**
   * Remind every invoice that can be reminded.
   *
   * Called first with `dryRun: true`, which reports what a run would send and
   * writes nothing — the confirmation the screen shows before the real run.
   */
  runReminders({ asOf, dryRun = false } = {}) {
    const params = {};
    if (asOf) params.as_of = asOf;
    if (dryRun) params.dry_run = 1;
    return api.post("/dunning/run", null, { params });
  },
};
