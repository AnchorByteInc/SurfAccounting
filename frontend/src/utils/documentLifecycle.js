/**
 * What a quote or a purchase order allows at its current status.
 *
 * Both documents are the step before an invoice or a bill, and both have the same
 * shape of lifecycle: a draft nobody has sent, a sent one the other party holds,
 * one more step (`accepted` for a quote, `received` for an order) that is the only
 * status a conversion may start from, and the ways it stops being open. The rules
 * live here so the list view and the form view agree on them instead of each
 * re-deriving them from the status string — the same reason `documentWorkflow.js`
 * holds the invoice rules.
 *
 * A conversion is not a status transition: it answers with the new document, which
 * the caller then works on. It is described here anyway, because "when may this
 * become an invoice" belongs next to "when may this be sent".
 */
export const QUOTE = "quote";
export const PURCHASE_ORDER = "purchase_order";

const LIFECYCLES = {
  [QUOTE]: {
    label: "quote",
    //: The field the API numbers the document in, and the one the screens print.
    numberField: "quote_number",
    listPath: "/quotes",
    statuses: [
      "draft",
      "sent",
      "accepted",
      "declined",
      "expired",
      "converted",
      "cancelled",
    ],
    //: Only a draft may be rewritten: what was sent is the record of what the
    //: customer was offered.
    editableStatuses: ["draft"],
    actions: {
      send: {
        label: "Send",
        icon: "send",
        tone: "primary",
        from: ["draft"],
        confirm: (quote) =>
          `Mark quote "${quote.quote_number}" as sent to the customer? It becomes the record of what was offered, and a change after that is a new quote.`,
      },
      accept: {
        label: "Accept",
        icon: "check_circle",
        tone: "success",
        from: ["draft", "sent"],
        confirm: (quote) =>
          `Record that the customer accepted quote "${quote.quote_number}"? An accepted quote is the only one that can be converted into an invoice.`,
      },
      decline: {
        label: "Decline",
        icon: "thumb_down",
        tone: "error",
        from: ["draft", "sent"],
        confirm: (quote) =>
          `Record that the customer turned down quote "${quote.quote_number}"? The quote is kept on record rather than deleted.`,
      },
      cancel: {
        label: "Cancel Quote",
        icon: "block",
        tone: "error",
        from: ["draft", "sent", "accepted", "declined"],
        confirm: (quote) =>
          `Withdraw quote "${quote.quote_number}"? No invoice will come of it, and the quote and its number stay on record.`,
      },
    },
    conversion: {
      label: "Convert to invoice",
      icon: "receipt_long",
      from: ["accepted"],
      //: The key the API answers with, and the document's own number field.
      documentKey: "invoice",
      numberField: "invoice_number",
      editPath: (invoice) => `/invoices/${invoice.id}/edit`,
      confirm: (quote) =>
        `Convert quote "${quote.quote_number}" into a draft invoice? Nothing is posted: the invoice is a draft you review and approve like any other.`,
    },
  },
  [PURCHASE_ORDER]: {
    label: "purchase order",
    numberField: "order_number",
    listPath: "/purchase-orders",
    statuses: ["draft", "sent", "received", "converted", "cancelled"],
    editableStatuses: ["draft"],
    actions: {
      send: {
        label: "Send",
        icon: "send",
        tone: "primary",
        from: ["draft"],
        confirm: (order) =>
          `Mark purchase order "${order.order_number}" as sent to the vendor? It becomes the record of what was ordered, and a change after that is a new order.`,
      },
      receive: {
        label: "Receive",
        icon: "inventory",
        tone: "success",
        from: ["draft", "sent"],
        confirm: (order) =>
          `Record that the goods or services on purchase order "${order.order_number}" arrived? A received order is the only one that can be converted into a bill.`,
      },
      cancel: {
        label: "Cancel Order",
        icon: "block",
        tone: "error",
        from: ["draft", "sent", "received"],
        confirm: (order) =>
          `Cancel purchase order "${order.order_number}"? No bill will come of it, and the order and its number stay on record.`,
      },
    },
    conversion: {
      label: "Convert to bill",
      icon: "request_quote",
      from: ["received"],
      documentKey: "bill",
      numberField: "bill_number",
      editPath: (bill) => `/bills/${bill.id}/edit`,
      confirm: (order) =>
        `Convert purchase order "${order.order_number}" into a draft bill? Nothing is posted: the bill is a draft you review and approve like any other.`,
    },
  },
};

/** The rules for one kind of document, or `undefined` for anything else. */
export const lifecycleOf = (kind) => LIFECYCLES[kind];

/** The document's number, whichever kind it is. */
export const documentNumber = (kind, document) =>
  document?.[lifecycleOf(kind)?.numberField] ?? "";

/** Whether the document may still be rewritten. */
export const isEditable = (kind, document) =>
  Boolean(document?.id) &&
  (lifecycleOf(kind)?.editableStatuses || []).includes(document?.status);

/**
 * The lifecycle steps this document may take now, in display order.
 *
 * Each entry is the action's own descriptor plus its `key`, so a caller can render
 * a button or a menu item and map the key to the request it makes.
 */
export const availableActions = (kind, document) => {
  const lifecycle = lifecycleOf(kind);
  if (!lifecycle || !document?.id) return [];

  return Object.entries(lifecycle.actions)
    .filter(([, action]) => action.from.includes(document.status))
    .map(([key, action]) => ({ key, ...action }));
};

/** The conversion this document may be turned into now, or `null`. */
export const availableConversion = (kind, document) => {
  const conversion = lifecycleOf(kind)?.conversion;
  if (!conversion || !document?.id) return null;
  return conversion.from.includes(document.status) ? conversion : null;
};

/**
 * The one step that leads the action bar, or `null` when there is nothing left.
 *
 * A document's next step is what its screen is for, so it is the action drawn with
 * its label. Converting is the furthest a quote or an order can go, so it wins when
 * the API allows it; otherwise the step that records the counterparty's answer
 * (accept / receive) comes before sending, and any remaining step is offered
 * instead of nothing. The caller maps the key back to the request it makes, the
 * same way `availableActions` is used.
 */
export const leadingAction = (kind, document) => {
  const conversion = availableConversion(kind, document);
  if (conversion) return { key: "convert", ...conversion };

  const actions = availableActions(kind, document);
  const preferred = kind === QUOTE ? "accept" : "receive";
  return (
    actions.find((action) => action.key === preferred) ||
    actions.find((action) => action.key === "send") ||
    actions[0] ||
    null
  );
};

/**
 * The number of the document this one became, once it was converted.
 *
 * A converted quote or order is frozen, so the number of the invoice or bill it
 * became is the only thing left to offer the reader.
 */
export const convertedDocumentNumber = (kind, document) => {
  const conversion = lifecycleOf(kind)?.conversion;
  if (!conversion || document?.status !== "converted") return "";
  return document?.[conversion.numberField] || "";
};

/**
 * Why the form is read-only, in the words the API refuses a rewrite with.
 *
 * The API's own sentence is the one the user would see if they managed to submit
 * the form, so saying it up front is kinder than letting them fill it in and be
 * refused. A converted document names the invoice or bill to work on instead.
 */
export const frozenReason = (kind, document) => {
  const lifecycle = lifecycleOf(kind);
  if (!lifecycle || !document?.status) return "";

  const number = documentNumber(kind, document);
  const became = convertedDocumentNumber(kind, document);
  if (became) {
    const target = lifecycle.conversion.documentKey;
    return `${capitalise(lifecycle.label)} ${number} has been converted into ${target} ${became}, so it can no longer be edited. The ${target} is the document to work on now.`;
  }

  const consequence =
    kind === QUOTE
      ? "A quote that has left draft is a record of what was offered, so a change is a new quote rather than an edit of this one."
      : "An order that has left draft is a record of what was ordered, so a change is a new order rather than an edit of this one.";

  return `${capitalise(lifecycle.label)} ${number} cannot be edited because it is ${document.status}. ${consequence}`;
};

const capitalise = (text) => text.charAt(0).toUpperCase() + text.slice(1);
