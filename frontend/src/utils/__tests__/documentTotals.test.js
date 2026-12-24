import { describe, it, expect } from "vitest";
import { documentTotals, lineTotal } from "../documentTotals";

describe("documentTotals", () => {
  it("rounds each line in the document's currency before summing", () => {
    // Three thirds of a unit are one unit, not 0.99: the line is rounded on its
    // own, the way the API prices it.
    expect(
      lineTotal({ quantity: 3, unit_price: 0.333 }, { currency: "USD" }),
    ).toBe(1);

    const totals = documentTotals({
      lines: [{ quantity: 3, unit_price: 0.333, tax_ids: [] }],
      currency: "USD",
      baseCurrency: "USD",
    });

    expect(totals.subtotal).toBe(1);
    expect(totals.total).toBe(1);
    expect(totals.isForeign).toBe(false);
  });

  it("prices a purchase order's line from unit_cost", () => {
    expect(
      lineTotal(
        { quantity: 2, unit_cost: 12.5 },
        { currency: "USD", unitAmountField: "unit_cost" },
      ),
    ).toBe(25);
  });

  it("rounds each tax on its own line and names it in the breakdown", () => {
    const totals = documentTotals({
      lines: [{ quantity: 2, unit_price: 50, tax_ids: [1, 2] }],
      taxes: [
        { id: 1, name: "VAT", rate: "0.2" },
        { id: 2, name: "City", rate: "0.05" },
      ],
      currency: "USD",
      baseCurrency: "USD",
    });

    expect(totals.subtotal).toBe(100);
    expect(totals.taxBreakdown).toEqual({ VAT: 20, City: 5 });
    expect(totals.tax).toBe(25);
    expect(totals.total).toBe(125);
  });

  it("reports what the ledger will carry for a foreign document", () => {
    const totals = documentTotals({
      lines: [{ quantity: 1, unit_price: 100, tax_ids: [1] }],
      taxes: [{ id: 1, name: "VAT", rate: "0.1" }],
      currency: "EUR",
      baseCurrency: "USD",
      exchangeRate: "1.07",
    });

    // The line and the tax on it are converted and rounded separately, as the
    // API's converted totals are.
    expect(totals.isForeign).toBe(true);
    expect(totals.hasRate).toBe(true);
    expect(totals.total).toBe(110);
    expect(totals.posted).toBe(117.7);
  });

  it("says so when a foreign document has no rate yet", () => {
    const totals = documentTotals({
      lines: [{ quantity: 1, unit_price: 100 }],
      currency: "EUR",
      baseCurrency: "USD",
      exchangeRate: null,
    });

    expect(totals.isForeign).toBe(true);
    expect(totals.hasRate).toBe(false);
    // Without a rate the converted figure is the unconverted one, which is why the
    // forms show a dash instead of it.
    expect(totals.posted).toBe(100);
  });
});
