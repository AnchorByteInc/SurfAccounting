// Muted palette for statuses that carry no urgency (draft, or an unknown
// value). It is a tint of --color-on-surface rather than a plain gray, because
// `bg-gray-100` is all but identical to the app background (#f1f6f9) and made
// the pill disappear.
const mutedStatusClasses = "bg-on-surface/20 text-on-surface";

// Status → badge classes, shared by every place that renders a status pill so
// the palette only has to be maintained once.
export const invoiceStatusClasses = {
  draft: mutedStatusClasses,
  approved: "badge-primary",
  sent: "badge-primary",
  paid: "bg-green-100 text-green-800",
  overdue: "bg-red-100 text-red-800",
  cancelled: "bg-gray-400 text-white",
};

export const billStatusClasses = {
  draft: mutedStatusClasses,
  approved: "bg-blue-100 text-blue-800",
  paid: "bg-green-100 text-green-800",
  overdue: "badge-primary",
  cancelled: "bg-error text-white",
};

// A credit note's four states: a draft that is not in the ledger yet, an open
// credit the customer holds (`approved`), one that has been spent on an invoice
// (`applied`), and a voided one. An open credit still has money in it, so it
// carries the primary palette; an applied note is finished business and reads
// like a paid invoice.
export const creditNoteStatusClasses = {
  draft: mutedStatusClasses,
  approved: "badge-primary",
  applied: "bg-green-100 text-green-800",
  cancelled: "bg-gray-400 text-white",
};

// A quote is an offer, so its palette says how far the offer got: `sent` is the
// customer holding it, `accepted` is the one status that can become an invoice,
// and the three ways an offer stops being one (`declined`, `expired`,
// `cancelled`) are closed. `converted` reads like an applied credit note: the
// quote is finished because the invoice is where the work continues.
export const quoteStatusClasses = {
  draft: mutedStatusClasses,
  sent: "badge-primary",
  accepted: "bg-green-100 text-green-800",
  declined: "bg-red-100 text-red-800",
  expired: "bg-amber-100 text-amber-800",
  converted: "bg-blue-100 text-blue-800",
  cancelled: "bg-gray-400 text-white",
};

// A purchase order has one step fewer than a quote — the vendor supplies what was
// ordered and that is `received` — and the same two ways of ending.
export const purchaseOrderStatusClasses = {
  draft: mutedStatusClasses,
  sent: "badge-primary",
  received: "bg-green-100 text-green-800",
  converted: "bg-blue-100 text-blue-800",
  cancelled: "bg-gray-400 text-white",
};

// A recurring template is a standing instruction rather than a document: it runs
// (`active`), waits (`paused`) or has reached the end of its series (`finished`).
export const recurringStatusClasses = {
  active: "bg-green-100 text-green-800",
  paused: "bg-amber-100 text-amber-800",
  finished: mutedStatusClasses,
};

export const fallbackStatusClasses = mutedStatusClasses;

// Statuses of one row of a CSV import: a row that was written ("imported"), one
// that a dry run would write ("valid") and one that was refused ("error").
export const importRowStatusClasses = {
  imported: "bg-green-100 text-green-800",
  valid: "badge-primary",
  error: "bg-red-100 text-red-800",
};

// What importing a snapshot does to one table: overwrite it ("replace"), upsert
// into it ("merge"), fill it because it is currently empty ("insert"), or leave
// it alone because the snapshot has no rows for it ("untouched"). Replace is the
// destructive one, so it reads like an error.
export const transferActionClasses = {
  replace: "bg-red-100 text-red-800",
  merge: "bg-blue-100 text-blue-800",
  insert: "bg-green-100 text-green-800",
  untouched: mutedStatusClasses,
};

export const resolveStatusClasses = (status, statusClasses) =>
  statusClasses?.[status] || fallbackStatusClasses;
