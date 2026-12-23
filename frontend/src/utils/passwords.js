/**
 * The password rules, checked in the browser before the request is sent.
 *
 * The API is the authority (`backend/utils/passwords.py`) and refuses with the
 * same sentences, but a round trip to be told that eleven characters is not
 * twelve is a poor way to find out. These are the rules that need no secret —
 * length, and "not your own name" — and nothing more: a longer copy of the
 * common-password list would only drift away from the server's.
 */

/** Shortest password the API accepts. */
export const MIN_PASSWORD_LENGTH = 12;

/**
 * Why `password` is unacceptable, most useful first. An empty list means it may
 * be submitted; the API still has the last word.
 *
 * `username` and `email` are optional because the setup screen validates before
 * the account it is validating for exists.
 */
export function passwordProblems(password, { username = "", email = "" } = {}) {
  const value = typeof password === "string" ? password : "";
  const problems = [];

  if (!value) {
    problems.push("A password is required.");
    return problems;
  }

  if (value.length < MIN_PASSWORD_LENGTH) {
    problems.push(
      `The password must be at least ${MIN_PASSWORD_LENGTH} characters long.`,
    );
  }

  for (const [label, candidate] of [
    ["username", username],
    ["email address", email],
  ]) {
    const needle = String(candidate || "")
      .trim()
      .toLowerCase();
    if (needle && value.toLowerCase().includes(needle)) {
      problems.push(`The password cannot contain your ${label}.`);
    }
  }

  if (new Set(value).size < 5) {
    problems.push("The password uses too few distinct characters.");
  }

  return problems;
}

/** Whether the confirmation matches. Only this side has a second field. */
export function confirmationProblem(password, confirmation) {
  if (password !== confirmation) return "The passwords do not match.";
  return "";
}
