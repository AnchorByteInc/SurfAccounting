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

/**
 * The handler a form's Save action calls when the button lives outside the form.
 *
 * Every form's Save button sits in the top nav, which is outside the `<form>`
 * element, so a `type="submit"` button there cannot submit it and the browser's
 * own constraint validation (`required`, `min`, `maxlength`) would never run.
 * Asking the form to submit itself puts the click back through the browser: an
 * incomplete form is refused at the field that needs attention — the same refusal
 * it gave when the button sat at the bottom of the card — and a complete one fires
 * the form's `submit` handler.
 *
 * @param {import("vue").Ref<HTMLFormElement|null>} formRef The form to submit.
 * @returns {() => void} The `onSave` handler for `saveCancelActions`.
 */
export function submitForm(formRef) {
  return () => formRef.value?.requestSubmit();
}
