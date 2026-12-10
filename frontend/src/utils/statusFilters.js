import { billStatusClasses, invoiceStatusClasses } from "./statusStyles";

// The status palettes already list every status a document can have, in
// lifecycle order, so they are reused here instead of duplicating the lists.
export const invoiceStatuses = Object.keys(invoiceStatusClasses);
export const billStatuses = Object.keys(billStatusClasses);

// Statuses that need no further attention. Documents in these states are
// finished, so the list views hide them unless the user asks for them.
const closedStatuses = ["paid", "cancelled"];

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
};

export const activeStatuses = (statuses) =>
  statuses.filter((status) => !closedStatuses.includes(status));

// Options for a status <select>: the open documents (the default) first, then
// everything, then the individual statuses.
export const statusFilterOptions = (statuses) => [
  { value: ACTIVE_STATUS_FILTER, label: "Active" },
  { value: ALL_STATUS_FILTER, label: "All Statuses" },
  ...statuses.map((status) => ({
    value: status,
    label: statusLabels[status] || status,
  })),
];

// Translates the selected filter into the `status` query parameter, which the
// API accepts as a comma separated list of statuses.
export const resolveStatusFilter = (filterValue, statuses) =>
  filterValue === ACTIVE_STATUS_FILTER
    ? activeStatuses(statuses).join(",")
    : filterValue;
