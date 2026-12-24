import { describe, it, expect } from "vitest";
import {
  daysOverdueLabel,
  isOverdueInvoice,
  nextStepLabel,
  refusalReason,
  reminderLabel,
  remindersSent,
} from "../dunning";

const row = (extra = {}) => ({
  invoice_id: 1,
  invoice_number: "INV-0001",
  due_date: "2026-01-31",
  days_overdue: 12,
  balance: "120.00",
  currency: "USD",
  level: 1,
  next_level: 2,
  can_send: true,
  reason: null,
  letters: [{ level: 1 }],
  ...extra,
});

describe("dunning", () => {
  it("names the reminder that is due next", () => {
    expect(nextStepLabel(row())).toBe("Reminder 2 is due");
    expect(refusalReason(row())).toBe("");
  });

  it("says a person has to decide once the reminder limit is reached", () => {
    expect(
      nextStepLabel(row({ level: 3, next_level: null, can_send: false })),
    ).toBe("No further reminder — a person's decision");
  });

  it("passes the API's refusal on as the reason", () => {
    const reason =
      "The last reminder for invoice INV-0001 was sent on 2026-03-01; the next one becomes possible on 2026-03-08.";
    const refused = row({ can_send: false, reason });

    expect(refusalReason(refused)).toBe(reason);
    expect(nextStepLabel(refused)).toBe("Waiting");
  });

  it("counts the reminders sent and labels them", () => {
    expect(remindersSent(row())).toBe(1);
    expect(remindersSent(row({ level: 0, letters: [] }))).toBe(0);
    expect(reminderLabel(2)).toBe("Reminder 2");
    expect(reminderLabel(0)).toBe("");
  });

  it("reads the days overdue in words", () => {
    expect(daysOverdueLabel(row())).toBe("12 days");
    expect(daysOverdueLabel(row({ days_overdue: 1 }))).toBe("1 day");
  });

  it("treats an invoice as overdue the way the API does", () => {
    const asOf = "2026-03-01";
    const invoice = {
      status: "approved",
      due_date: "2026-02-01",
      balance: "120.00",
    };

    expect(isOverdueInvoice(invoice, asOf)).toBe(true);
    // A draft is not a receivable, and a settled invoice owes nothing.
    expect(isOverdueInvoice({ ...invoice, status: "draft" }, asOf)).toBe(false);
    expect(isOverdueInvoice({ ...invoice, balance: "0.00" }, asOf)).toBe(false);
    // Not late yet.
    expect(isOverdueInvoice({ ...invoice, due_date: "2026-03-01" }, asOf)).toBe(
      false,
    );
  });
});
