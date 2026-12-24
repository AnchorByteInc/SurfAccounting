/**
 * The figures a priced document shows while it is being written.
 *
 * A quote, a purchase order, a recurring template and the invoice and credit note
 * forms all add up the same way: each line rounded in the document's own currency,
 * each tax rounded on that line, and only then summed — the order the API prices
 * in, so the figure on screen is the figure it stores instead of one that differs
 * by a cent of rounding. A document in a foreign currency also shows what the
 * ledger will carry: each line and each tax on it converted and rounded in the
 * ledger's currency before being summed, exactly as the API's converted totals do.
 *
 * The arithmetic lives here rather than in each form so the screens cannot drift
 * apart; `money.js` owns the rounding itself.
 */
import { roundMoney } from "./money";

//: The field a line keeps its price in. A purchase order's line calls it
//: `unit_cost`, the way the bill it becomes does.
export const DEFAULT_UNIT_AMOUNT_FIELD = "unit_price";

/**
 * One line's total, rounded in the document's own currency.
 *
 * `unitAmountField` is `unit_price` for a quote or a template and `unit_cost` for
 * a purchase order, so the same helper prices both.
 */
export function lineTotal(
  line,
  { currency, unitAmountField = DEFAULT_UNIT_AMOUNT_FIELD } = {},
) {
  const amount =
    (Number(line?.quantity) || 0) * (Number(line?.[unitAmountField]) || 0);
  return roundMoney(amount, currency);
}

/**
 * Subtotal, tax and total of a document, in its own currency and in the ledger's.
 *
 * `posted` is what the ledger carries: the same figures converted at
 * `exchangeRate` and rounded in `baseCurrency`. A document in the ledger's own
 * currency converts at one, and a foreign one whose rate is not known yet reports
 * `hasRate: false`, which is the flag the forms use to say the posted figure is
 * still to come rather than showing a number that is wrong.
 */
export function documentTotals({
  lines = [],
  taxes = [],
  currency,
  baseCurrency,
  exchangeRate = null,
  unitAmountField = DEFAULT_UNIT_AMOUNT_FIELD,
} = {}) {
  const isForeign = Boolean(
    currency && baseCurrency && currency !== baseCurrency,
  );
  const hasRate = Number(exchangeRate) > 0;
  const rate = isForeign && hasRate ? Number(exchangeRate) : 1;

  let subtotal = 0;
  let tax = 0;
  const taxBreakdown = {};
  let posted = 0;

  (lines || []).forEach((line) => {
    const lineSubtotal = lineTotal(line, { currency, unitAmountField });
    subtotal += lineSubtotal;
    posted += roundMoney(lineSubtotal * rate, baseCurrency);

    (line?.tax_ids || []).forEach((taxId) => {
      const applied = (taxes || []).find((entry) => entry.id === taxId);
      if (!applied) return;

      const taxAmount = roundMoney(
        lineSubtotal * Number(applied.rate),
        currency,
      );
      tax += taxAmount;
      posted += roundMoney(taxAmount * rate, baseCurrency);
      taxBreakdown[applied.name] =
        (taxBreakdown[applied.name] || 0) + taxAmount;
    });
  });

  return {
    subtotal,
    tax,
    taxBreakdown,
    total: subtotal + tax,
    posted,
    isForeign,
    hasRate,
  };
}
