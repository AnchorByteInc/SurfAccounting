// The invoice lifecycle is draft -> approved -> sent -> paid.
//
// Approval is the step that posts the invoice to the General Ledger, sending only
// records that the document reached the customer, and payment closes it out. The
// rules live here so the invoices table and the invoice detail page always offer
// the same next step.
export const INVOICE_ACTIONS = {
  approve: {
    label: "Approve",
    title: "Approve Invoice",
    icon: "check_circle",
    tone: "primary",
    confirmMessage: (invoice) =>
      isZeroValue(invoice)
        ? "Approve this zero-value invoice? It is issued for documentation only, so nothing will be posted to the General Ledger. Send it and mark it as paid afterwards to complete it."
        : "Are you sure you want to approve this invoice? This will post it to the General Ledger.",
  },
  send: {
    label: "Send",
    title: "Mark as Sent",
    icon: "send",
    tone: "primary",
    confirmMessage: (invoice) =>
      `Mark invoice "${invoice.invoice_number}" as sent to the customer? The ledger entry was already posted when it was approved.`,
  },
  pay: {
    label: "Pay",
    title: "Record Payment",
    icon: "payments",
    tone: "success",
  },
  "mark-paid": {
    label: "Mark as Paid",
    title: "Mark as Paid (nothing outstanding)",
    icon: "task_alt",
    tone: "success",
    confirmMessage: (invoice) =>
      `Mark invoice "${invoice.invoice_number}" as paid? Nothing is outstanding on it, so no payment needs to be recorded.`,
  },
};

// A zero-value invoice is issued for documentation purposes only: nothing is owed,
// so nothing is posted to the General Ledger when it is approved.
const isZeroValue = (invoice) => Number(invoice?.total || 0) === 0;

/**
 * Resolve the next lifecycle step for an invoice, or `null` when it is closed
 * (paid, cancelled) or has nothing left for the user to do.
 *
 * Completing an invoice is the payment's job, so `mark-paid` is only offered for
 * a document issued with no value at all: the API refuses it for an invoice that
 * has an amount, however its balance reads.
 */
export const invoiceNextAction = (invoice) => {
  if (!invoice || !invoice.id) return null;

  switch (invoice.status) {
    case "draft":
      return "approve";
    case "approved":
      return "send";
    case "sent":
    case "overdue":
      if (Number(invoice.balance) > 0) return "pay";
      return isZeroValue(invoice) ? "mark-paid" : null;
    default:
      return null;
  }
};
