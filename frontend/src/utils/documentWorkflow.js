/**
 * What a document (invoice or bill) allows at its current status.
 *
 * A document is only editable while it is a draft. Approving it posts its
 * amounts to the General Ledger, and the API refuses to rewrite a posted one:
 * the correction is a void — which keeps the document and posts a reversing
 * entry — plus a corrected document. Deleting is reserved for drafts too, since
 * erasing a posted document would take its ledger entry and its number with it.
 *
 * The rules live here so the list views and the detail forms agree on them
 * instead of each re-deriving them from the status string.
 */
export const DRAFT_STATUS = "draft";
export const VOIDED_STATUS = "cancelled";

// The statuses a document can hold once the ledger has it: approved, sent,
// paid and overdue. Neither a draft (nothing posted yet) nor a voided one (its
// entry is reversed) is a posted document.
const POSTED_STATUSES = ["approved", "sent", "paid", "overdue"];

export const isDraft = (document) => document?.status === DRAFT_STATUS;

export const isPosted = (document) =>
  POSTED_STATUSES.includes(document?.status);

export const isEditable = (document) => isDraft(document);

// Only a saved document can be acted on: a new one has no id yet.
export const canVoid = (document) =>
  Boolean(document?.id) && isPosted(document);

export const canDelete = (document) =>
  Boolean(document?.id) && isDraft(document);

/**
 * Confirm text for a void. It says the document is kept and reversed rather
 * than deleted, because that is the difference the user is choosing between.
 */
export const voidConfirmation = (label, number) =>
  `Void ${label} "${number}"? The ${label} is kept and a reversing entry is posted to the General Ledger, so the books show it as cancelled instead of erasing it.`;
