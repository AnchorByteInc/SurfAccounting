import { describe, it, expect } from "vitest";
import { CURRENCIES, DEFAULT_CURRENCY, formatMoney } from "../currencies";

describe("formatMoney", () => {
  it("renders the amount in the currency's own notation", () => {
    expect(formatMoney(1070, "USD")).toBe("$1,070.00");
    expect(formatMoney("1000.5", "EUR")).toBe("€1,000.50");
    expect(formatMoney(0, "GBP")).toBe("£0.00");
  });

  it("falls back to the ledger's currency when none is given", () => {
    expect(formatMoney(12.5)).toBe(formatMoney(12.5, DEFAULT_CURRENCY));
  });

  it("treats a missing amount as zero", () => {
    expect(formatMoney(null, "USD")).toBe("$0.00");
    expect(formatMoney(undefined, "USD")).toBe("$0.00");
  });

  it("never blanks out a row it cannot format", () => {
    // A code the browser rejects must still produce something readable.
    expect(formatMoney(5, "NOTACURRENCY")).toBe("NOTACURRENCY 5.00");
  });

  it("formats a code that is valid but outside the shortlist", () => {
    expect(formatMoney(5, "XYZ")).toContain("5.00");
  });
});

describe("CURRENCIES", () => {
  it("offers unique three letter codes, including the default", () => {
    const codes = CURRENCIES.map((currency) => currency.code);

    expect(new Set(codes).size).toBe(codes.length);
    expect(codes.every((code) => /^[A-Z]{3}$/.test(code))).toBe(true);
    expect(codes).toContain(DEFAULT_CURRENCY);
  });
});
