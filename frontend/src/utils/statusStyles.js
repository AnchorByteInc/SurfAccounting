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

export const fallbackStatusClasses = mutedStatusClasses;

// Statuses of one row of a CSV import: a row that was written ("imported"), one
// that a dry run would write ("valid") and one that was refused ("error").
export const importRowStatusClasses = {
  imported: "bg-green-100 text-green-800",
  valid: "badge-primary",
  error: "bg-red-100 text-red-800",
};

export const resolveStatusClasses = (status, statusClasses) =>
  statusClasses?.[status] || fallbackStatusClasses;
