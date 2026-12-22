import { describe, it, expect } from "vitest";
import {
  canDelete,
  canVoid,
  isDraft,
  isEditable,
  isPosted,
  voidConfirmation,
} from "../documentWorkflow";

const document = (status) => ({ id: 1, status, document_number: "DOC-0001" });

describe("isEditable", () => {
  it("lets a draft be edited", () => {
    expect(isEditable(document("draft"))).toBe(true);
  });

  it("freezes every posted document, because its amounts are in the ledger", () => {
    ["approved", "sent", "paid", "overdue"].forEach((status) => {
      expect(isEditable(document(status))).toBe(false);
    });
  });

  it("keeps a voided document fixed as well", () => {
    expect(isEditable(document("cancelled"))).toBe(false);
  });

  it("lets an unsaved document be edited", () => {
    // A new document carries no id yet, but it is a draft until it is saved.
    expect(isEditable({ status: "draft" })).toBe(true);
  });
});

describe("isDraft and isPosted", () => {
  it("separates the draft, the posted statuses and the voided one", () => {
    expect(isDraft(document("draft"))).toBe(true);
    expect(isPosted(document("draft"))).toBe(false);

    expect(isPosted(document("approved"))).toBe(true);
    expect(isPosted(document("paid"))).toBe(true);

    expect(isDraft(document("cancelled"))).toBe(false);
    expect(isPosted(document("cancelled"))).toBe(false);
  });
});

describe("canVoid and canDelete", () => {
  it("voids a posted document and deletes a draft", () => {
    expect(canVoid(document("approved"))).toBe(true);
    expect(canDelete(document("approved"))).toBe(false);

    expect(canVoid(document("draft"))).toBe(false);
    expect(canDelete(document("draft"))).toBe(true);
  });

  it("offers neither for a voided document", () => {
    expect(canVoid(document("cancelled"))).toBe(false);
    expect(canDelete(document("cancelled"))).toBe(false);
  });

  it("offers neither before the document has been saved", () => {
    expect(canVoid({ status: "approved" })).toBe(false);
    expect(canDelete({ status: "draft" })).toBe(false);
  });
});

describe("voidConfirmation", () => {
  it("says the document is kept and reversed rather than deleted", () => {
    const message = voidConfirmation("invoice", "INV-0001");

    expect(message).toContain('invoice "INV-0001"');
    expect(message).toContain("reversing entry");
  });
});
