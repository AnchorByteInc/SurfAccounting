import {
  billStatusClasses,
  invoiceStatusClasses,
  purchaseOrderStatusClasses,
  quoteStatusClasses,
  recurringStatusClasses,
} from "./statusStyles";

// The status palettes already list every status a document can have, in
// lifecycle order, so they are reused here instead of duplicating the lists.
export const invoiceStatuses = Object.keys(invoiceStatusClasses);
export const billStatuses = Object.keys(billStatusClasses);
export const quoteStatuses = Object.keys(quoteStatusClasses);
export const purchaseOrderStatuses = Object.keys(purchaseOrderStatusClasses);
export const recurringStatuses = Object.keys(recurringStatusClasses);

// Statuses that need no further attention. Documents in these states are
// finished, so the list views hide them unless the user asks for them.
const DEFAULT_CLOSED_STATUSES = ["paid", "cancelled"];

/**
 * What "closed" means for each kind of document.
 *
 * An invoice or a bill is closed once it is paid; a quote is closed once it has
 * become an invoice, been turned down or run out of time, and a purchase order
 * once it has become a bill. `activeStatuses` needs the right list for each, or
 * "Active" would offer a converted quote as work still to do.
 */
export const closedStatuses = {
  quote: ["converted", "declined", "expired", "cancelled"],
  purchase_order: ["converted", "cancelled"],
  recurring: ["finished"],
};

// Filter values that are not themselves a status.
export const ACTIVE_STATUS_FILTER = "active";
export const ALL_STATUS_FILTER = "";

const statusLabels = {
  draft: "Draft",
  approved: "Approved",
  sent: "Sent",
  paid: "Paid",
  overdue: "Overdue",
  cancelled: "Cancelled",
  // Quotes and purchase orders.
  accepted: "Accepted",
  declined: "Declined",
  expired: "Expired",
  received: "Received",
  converted: "Converted",
  // Recurring templates. `active` is labelled "Running" so it does not read like
  // the "Active" filter above it in the same select.
  active: "Running",
  paused: "Paused",
  finished: "Finished",
};

export const activeStatuses = (statuses, closed = DEFAULT_CLOSED_STATUSES) =>
  statuses.filter((status) => !closed.includes(status));

// Options for a status <select>: the open documents (the default) first, then
// everything, then the individual statuses. `labels` lets a screen that reuses a
// status word with another meaning (a recurring template's `active`) say so.
export const statusFilterOptions = (statuses, labels = statusLabels) => [
  { value: ACTIVE_STATUS_FILTER, label: "Active" },
  { value: ALL_STATUS_FILTER, label: "All Statuses" },
  ...statuses.map((status) => ({
    value: status,
    label: labels[status] || status,
  })),
];

// Translates the selected filter into the `status` query parameter, which the
// API accepts as a comma separated list of statuses.
export const resolveStatusFilter = (
  filterValue,
  statuses,
  closed = DEFAULT_CLOSED_STATUSES,
) =>
  filterValue === ACTIVE_STATUS_FILTER
    ? activeStatuses(statuses, closed).join(",")
    : filterValue;
