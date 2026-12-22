import { describe, it, expect } from "vitest";
import { INVOICE_ACTIONS, invoiceNextAction } from "../invoiceWorkflow";

const invoice = (status, balance = "100.00", total = "100.00") => ({
  id: 1,
  status,
  balance,
  total,
});

describe("invoiceNextAction", () => {
  it("offers approval for a draft, even when it owes nothing", () => {
    expect(invoiceNextAction(invoice("draft"))).toBe("approve");
    expect(invoiceNextAction(invoice("draft", "0.00", "0.00"))).toBe("approve");
  });

  it("offers sending once the invoice is approved", () => {
    expect(invoiceNextAction(invoice("approved"))).toBe("send");
  });

  it("offers payment once the invoice is sent and still owes money", () => {
    expect(invoiceNextAction(invoice("sent"))).toBe("pay");
    expect(invoiceNextAction(invoice("overdue"))).toBe("pay");
  });

  it("offers completion when a sent invoice has nothing outstanding", () => {
    expect(invoiceNextAction(invoice("sent", "0.00", "0.00"))).toBe(
      "mark-paid",
    );
  });

  it("offers nothing to a valued invoice whose balance reads zero", () => {
    // The API derives `paid` from the payments recorded, not from the balance,
    // so marking a valued invoice paid would be refused (F-22).
    expect(invoiceNextAction(invoice("sent", "0.00", "100.00"))).toBeNull();
    expect(invoiceNextAction(invoice("overdue", "0.00", "100.00"))).toBeNull();
  });

  it("offers nothing for closed invoices or an unsaved invoice", () => {
    expect(invoiceNextAction(invoice("paid", "0.00"))).toBeNull();
    expect(invoiceNextAction(invoice("cancelled", "0.00"))).toBeNull();
    expect(invoiceNextAction({ status: "draft" })).toBeNull();
    expect(invoiceNextAction(null)).toBeNull();
  });
});

describe("INVOICE_ACTIONS", () => {
  it("labels every lifecycle step", () => {
    expect(Object.keys(INVOICE_ACTIONS)).toEqual([
      "approve",
      "send",
      "pay",
      "mark-paid",
    ]);
  });

  it("explains that approving a zero-value invoice skips the ledger", () => {
    expect(
      INVOICE_ACTIONS.approve.confirmMessage(invoice("draft", "0.00", "0.00")),
    ).toContain("documentation only");
    expect(INVOICE_ACTIONS.approve.confirmMessage(invoice("draft"))).toContain(
      "post it to the General Ledger",
    );
  });
});
