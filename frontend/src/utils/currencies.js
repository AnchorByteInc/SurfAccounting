// Currency codes offered by the pickers, kept in one place so the vendor, bill
// and payment forms always offer the same choices. The API accepts any three
// letter ISO-4217 code, so a code outside this list still round-trips: the
// picker adds it to its options rather than dropping it.
export const CURRENCIES = [
  { code: "USD", name: "US Dollar" },
  { code: "EUR", name: "Euro" },
  { code: "GBP", name: "British Pound" },
  { code: "CAD", name: "Canadian Dollar" },
  { code: "AUD", name: "Australian Dollar" },
  { code: "NZD", name: "New Zealand Dollar" },
  { code: "CHF", name: "Swiss Franc" },
  { code: "SEK", name: "Swedish Krona" },
  { code: "NOK", name: "Norwegian Krone" },
  { code: "DKK", name: "Danish Krone" },
  { code: "PLN", name: "Polish Zloty" },
  { code: "CZK", name: "Czech Koruna" },
  { code: "HUF", name: "Hungarian Forint" },
  { code: "JPY", name: "Japanese Yen" },
  { code: "CNY", name: "Chinese Yuan" },
  { code: "INR", name: "Indian Rupee" },
  { code: "SGD", name: "Singapore Dollar" },
  { code: "HKD", name: "Hong Kong Dollar" },
  { code: "ZAR", name: "South African Rand" },
  { code: "BRL", name: "Brazilian Real" },
  { code: "MXN", name: "Mexican Peso" },
  { code: "ILS", name: "Israeli New Shekel" },
];

//: Currency assumed before the settings row has loaded.
export const DEFAULT_CURRENCY = "USD";

/**
 * Format an amount for display in `currency`.
 *
 * Falls back to a plain "CODE 1,234.56" when the browser does not recognise the
 * code, so an unusual currency can never blank out the row it appears in.
 */
export function formatMoney(amount, currency = DEFAULT_CURRENCY) {
  const value = Number(amount ?? 0);
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency,
    }).format(value);
  } catch {
    return `${currency} ${value.toFixed(2)}`;
  }
}
