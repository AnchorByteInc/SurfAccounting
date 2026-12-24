// Small conversions every form needs between what an input holds and what the
// API stores.

/**
 * A number typed into a form, or `null` when the field was left blank.
 *
 * An HTML form has no way to say "no value": a cleared input submits `""`, and a
 * nullable integer or decimal column rejects that string while accepting `null`.
 * A field the person emptied means "not set" — the installation's default terms,
 * no credit limit, no exchange rate — so that is what this returns.
 */
export function optionalNumber(value) {
  if (value === null || value === undefined) return null;
  if (typeof value === "string" && !value.trim()) return null;

  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}
