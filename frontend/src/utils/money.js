// Rounding money in a currency's own minor unit.
//
// The API sends every amount as a string that already carries the ledger
// currency's full precision, so the SPA mostly just formats. The exception is an
// amount the SPA itself derives — a rate restatement, a difference of two report
// figures — which has to be rounded the way the ledger rounds it, or the browser
// and `backend/utils/money.py` disagree by a cent. This mirrors that module: the
// same minor-unit table, the same half-up rule.
//
// `formatMoney` deliberately does not live here: `utils/currencies.js` is the
// home for display formatting, this file is only about the arithmetic.

//: ISO-4217 currencies whose minor unit is not two decimal places. Mirrors
//: `_MINOR_UNITS` in `backend/utils/money.py`; anything else has cents.
const MINOR_UNITS = {
  // No minor unit at all.
  BIF: 0,
  CLP: 0,
  DJF: 0,
  GNF: 0,
  ISK: 0,
  JPY: 0,
  KMF: 0,
  KRW: 0,
  PYG: 0,
  RWF: 0,
  UGX: 0,
  UYI: 0,
  VND: 0,
  VUV: 0,
  XAF: 0,
  XOF: 0,
  XPF: 0,
  // Three decimals.
  BHD: 3,
  IQD: 3,
  JOD: 3,
  KWD: 3,
  LYD: 3,
  OMR: 3,
  TND: 3,
};

//: Decimals assumed for a currency nobody asked about.
export const DEFAULT_MINOR_UNITS = 2;

/**
 * How many decimal places `currency` is divided into.
 */
export function minorUnits(currency) {
  if (!currency) return DEFAULT_MINOR_UNITS;
  return (
    MINOR_UNITS[String(currency).trim().toUpperCase()] ?? DEFAULT_MINOR_UNITS
  );
}

/**
 * `value` rounded to `currency`'s minor unit, half away from zero.
 *
 * The shift to whole units goes through the decimal *string* (`"1.005e2"`)
 * rather than a multiplication, because `1.005 * 100` is `100.49999999999999` in
 * binary floating point and would round down to 1.00 where the ledger's
 * `ROUND_HALF_UP` says 1.01.
 */
export function roundMoney(value, currency) {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return 0;

  const decimals = minorUnits(currency);
  const scale = 10 ** decimals;
  const text = String(Math.abs(amount));
  const shifted =
    text.includes("e") || text.includes("E")
      ? Math.abs(amount) * scale
      : Number(`${text}e${decimals}`);

  // `Math.round` rounds -0.5 to -0, so the sign is applied after rounding to get
  // "half away from zero" on both sides of the ledger.
  const rounded = Math.round(shifted) / scale;
  return amount < 0 ? -rounded : rounded;
}

/**
 * `values` added up and rounded to `currency`'s minor unit.
 *
 * A screen that totals a document's lines is adding amounts the API sent as
 * strings, and binary floating point adds them to something like
 * `299.99999999999994`. The ledger adds Decimals, so a total shown beside the
 * lines has to agree with the total the ledger posts — rounding once, in the
 * currency's own unit, is what makes the two the same figure (Q-08).
 */
export function sumMoney(values, currency) {
  const total = (values || []).reduce(
    (sum, value) => sum + (Number(value) || 0),
    0,
  );
  return roundMoney(total, currency);
}

/**
 * A money field's value as the decimal string the API stores.
 *
 * `Decimal(as_string=True)` fields take `"123.45"`, and a `parseFloat` on the way
 * out is how an amount the person typed reaches the ledger as a different number:
 * a binary float carries 15-17 significant digits, so a figure with more is
 * changed by the round trip. The text goes as typed, trimmed; a field left blank
 * is `null`, and so is text that is not a number at all, which the API would
 * refuse as a decimal anyway.
 */
export function moneyString(value) {
  if (value === null || value === undefined) return null;
  const text = String(value).trim();
  if (!text) return null;
  return /^[+-]?(\d+(\.\d*)?|\.\d+)$/.test(text) ? text : null;
}

// --- Rates -----------------------------------------------------------------
//
// A tax rate is stored as a decimal (`"0.08875"`) and typed as a percentage
// (`"8.875"`). The two are shifted by two places in the decimal *string*, for
// the same reason `roundMoney` shifts a string: `0.08875 * 100` is
// `8.874999999999999` in binary floating point, which is how a form that
// round-trips a rate through `parseFloat` used to turn 8.875 % into 8.87 %.

//: The digits of `text` with the decimal point moved `places` to the right
//: (negative moves it left), or `null` when `text` is not a decimal number.
function shiftDecimalPoint(text, places) {
  const match = /^([+-]?)(\d*)(?:\.(\d*))?$/.exec(String(text).trim());
  if (!match) return null;

  const [, sign, whole = "", fraction = ""] = match;
  if (!whole && !fraction) return null;

  const digits = `${whole}${fraction}`;
  // Where the point lands among `digits` once the whole part has grown/shrunk.
  const point = whole.length + places;

  let result;
  if (point <= 0) {
    result = `0.${"0".repeat(-point)}${digits}`;
  } else if (point >= digits.length) {
    result = `${digits}${"0".repeat(point - digits.length)}`;
  } else {
    result = `${digits.slice(0, point)}.${digits.slice(point)}`;
  }

  // Trim the zeros the shift leaves behind, keeping one digit before the point.
  const [integer, decimals = ""] = result.split(".");
  const trimmedInteger = integer.replace(/^0+(?=\d)/, "");
  const trimmedDecimals = decimals.replace(/0+$/, "");
  const normalised = trimmedDecimals
    ? `${trimmedInteger}.${trimmedDecimals}`
    : trimmedInteger;

  return sign === "-" ? `-${normalised}` : normalised;
}

/**
 * A stored rate as the percentage a form shows: `"0.08875"` → `"8.875"`.
 *
 * Trailing zeros are dropped, so 7 % reads "7" rather than "7.000000", and a
 * rate the API sent as a number is handled the same way as one it sent as a
 * string. Anything unreadable comes back as an empty string, which leaves the
 * field blank rather than showing `NaN`.
 */
export function rateToPercent(rate) {
  if (rate === null || rate === undefined || rate === "") return "";
  const text = typeof rate === "number" ? String(rate) : String(rate).trim();

  const shifted = shiftDecimalPoint(text, 2);
  if (shifted !== null) return shifted;

  // An exponent is beyond what the ledger's six decimals produce; fall back to
  // arithmetic rather than refusing to show the value at all.
  const numeric = Number(text);
  return Number.isFinite(numeric) ? String(numeric * 100) : "";
}

/**
 * A typed percentage as the rate the API stores: `"8.875"` → `"0.08875"`.
 *
 * Returns `null` when the text is not a number, so a caller can tell "not a
 * rate" from a rate of zero and refuse the save instead of sending `NaN`.
 */
export function percentToRate(percent) {
  if (percent === null || percent === undefined) return null;
  const text = String(percent).trim();
  if (!text) return null;
  return shiftDecimalPoint(text, -2);
}
