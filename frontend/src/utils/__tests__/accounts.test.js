import { describe, it, expect } from "vitest";
import { isCreditCardAccount } from "../accounts";

// A card is the one liability account a statement arrives for (M-24). The test is
// made on the client only where the account is still being chosen — the form —
// because the API's bank-account payload carries `kind` for everything already
// saved. It has to agree with the server exactly, or the form would offer a credit
// limit for an account the API then refuses.
describe("isCreditCardAccount", () => {
  it("recognises the credit-card liability", () => {
    expect(
      isCreditCardAccount({
        type: "Liability",
        subtype: "Credit Card",
      }),
    ).toBe(true);
  });

  it("ignores case and padding, as the server does", () => {
    expect(
      isCreditCardAccount({ type: " liability ", subtype: "credit card" }),
    ).toBe(true);
  });

  it("does not treat other liabilities as cards", () => {
    expect(
      isCreditCardAccount({ type: "Liability", subtype: "Accounts Payable" }),
    ).toBe(false);
    expect(
      isCreditCardAccount({
        type: "Liability",
        subtype: "Long-term Liabilities",
      }),
    ).toBe(false);
  });

  it("does not treat an asset as a card", () => {
    expect(isCreditCardAccount({ type: "Asset", subtype: "Bank" })).toBe(false);
  });

  it("survives a row that is not there", () => {
    expect(isCreditCardAccount(null)).toBe(false);
    expect(isCreditCardAccount({})).toBe(false);
  });
});
