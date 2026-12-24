import { describe, it, expect } from "vitest";
import {
  PURCHASE_ORDER,
  QUOTE,
  availableActions,
  availableConversion,
  convertedDocumentNumber,
  documentNumber,
  frozenReason,
  isEditable,
} from "../documentLifecycle";

const quote = (status, extra = {}) => ({
  id: 1,
  quote_number: "QUO-0001",
  status,
  ...extra,
});

const order = (status, extra = {}) => ({
  id: 2,
  order_number: "PO-0001",
  status,
  ...extra,
});

const keys = (actions) => actions.map((action) => action.key);

describe("documentLifecycle", () => {
  it("offers a draft quote every step it can still take", () => {
    expect(keys(availableActions(QUOTE, quote("draft")))).toEqual([
      "send",
      "accept",
      "decline",
      "cancel",
    ]);
  });

  it("stops offering Send once the quote has been sent", () => {
    expect(keys(availableActions(QUOTE, quote("sent")))).toEqual([
      "accept",
      "decline",
      "cancel",
    ]);
    // A declined quote can only be withdrawn: the offer is over either way.
    expect(keys(availableActions(QUOTE, quote("declined")))).toEqual([
      "cancel",
    ]);
    expect(availableActions(QUOTE, quote("converted"))).toEqual([]);
  });

  it("only offers a conversion from the status the API accepts", () => {
    expect(availableConversion(QUOTE, quote("draft"))).toBeNull();
    expect(
      availableConversion(QUOTE, quote("accepted")).editPath,
    ).toBeInstanceOf(Function);
    expect(
      availableConversion(QUOTE, quote("accepted")).editPath({ id: 7 }),
    ).toBe("/invoices/7/edit");

    // A purchase order converts from `received`, and becomes a bill.
    expect(availableConversion(PURCHASE_ORDER, order("sent"))).toBeNull();
    const conversion = availableConversion(PURCHASE_ORDER, order("received"));
    expect(conversion.editPath({ id: 9 })).toBe("/bills/9/edit");
    expect(keys(availableActions(PURCHASE_ORDER, order("received")))).toEqual([
      "cancel",
    ]);
  });

  it("says which document a converted one became", () => {
    const converted = quote("converted", {
      invoice_id: 12,
      invoice_number: "INV-0012",
    });

    expect(convertedDocumentNumber(QUOTE, converted)).toBe("INV-0012");
    expect(documentNumber(QUOTE, converted)).toBe("QUO-0001");
    expect(frozenReason(QUOTE, converted)).toBe(
      "Quote QUO-0001 has been converted into invoice INV-0012, so it can no longer be edited. The invoice is the document to work on now.",
    );
  });

  it("explains a frozen document in the words the API refuses a rewrite with", () => {
    expect(frozenReason(QUOTE, quote("sent"))).toBe(
      "Quote QUO-0001 cannot be edited because it is sent. A quote that has left draft is a record of what was offered, so a change is a new quote rather than an edit of this one.",
    );
    expect(frozenReason(PURCHASE_ORDER, order("received"))).toBe(
      "Purchase order PO-0001 cannot be edited because it is received. An order that has left draft is a record of what was ordered, so a change is a new order rather than an edit of this one.",
    );
  });

  it("treats only a saved draft as editable", () => {
    expect(isEditable(QUOTE, quote("draft"))).toBe(true);
    expect(isEditable(QUOTE, quote("sent"))).toBe(false);
    expect(isEditable(QUOTE, { ...quote("draft"), id: undefined })).toBe(false);
    expect(isEditable(PURCHASE_ORDER, order("draft"))).toBe(true);
    expect(isEditable(PURCHASE_ORDER, order("cancelled"))).toBe(false);
  });
});
