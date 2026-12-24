/**
 * How a recurring template is described on screen.
 *
 * A template is not a document: it is the standing instruction that produces one
 * per period. What a screen needs to say about it — which kind of document it
 * raises, how often, and who it is for — is spelled out here once, because the list
 * and the form both ask the same questions and would otherwise answer them with
 * slightly different words.
 */

//: The kinds the API accepts, with what the screen calls them.
export const RECURRING_KINDS = [
  { value: "invoice", label: "Invoice" },
  { value: "bill", label: "Bill" },
];

//: The frequencies the API accepts.
export const RECURRING_FREQUENCIES = [
  { value: "weekly", label: "Weekly" },
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly" },
  { value: "yearly", label: "Yearly" },
];

const labelOf = (options, value) =>
  options.find((option) => option.value === value)?.label || value || "";

/** "Invoice" or "Bill". */
export const kindLabel = (kind) => labelOf(RECURRING_KINDS, kind);

/** "Monthly", "Quarterly", … */
export const frequencyLabel = (frequency) =>
  labelOf(RECURRING_FREQUENCIES, frequency);

/**
 * What the counterparty of this kind of template is called.
 *
 * A template that raises invoices bills a customer; one that raises bills owes a
 * vendor. The form asks for the one the chosen kind needs, and says which.
 */
export const counterpartyLabel = (kind) =>
  kind === "bill" ? "Vendor" : "Customer";

/** The field the chosen kind's counterparty id is sent in. */
export const counterpartyField = (kind) =>
  kind === "bill" ? "vendor_id" : "customer_id";

/** Where a generated document is opened for review. */
export const generatedDocumentPath = (documentType, documentId) =>
  documentType === "bill"
    ? `/bills/${documentId}/edit`
    : `/invoices/${documentId}/edit`;

/** A template only generates while it is `active`. */
export const isRunning = (template) => template?.status === "active";

/** A template may be paused only while it is running, and resumed only while paused. */
export const canPause = (template) => template?.status === "active";
export const canResume = (template) => template?.status === "paused";
