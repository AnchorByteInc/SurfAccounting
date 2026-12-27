// Reading a chart-of-accounts row on the client (M-24).
//
// The API is where a ledger account is *classified*: `Account.is_credit_card()`
// decides whether an account is a card, and a bank account reports the answer as
// `kind`. A screen that is still choosing the account has only the
// chart-of-accounts row, so the same test is made here — the subtype matched
// exactly and case-insensitively, which is what the `?type=payment` filter and the
// bank-account validation apply server-side, so "an account you can pay from" and
// "an account a statement can be reconciled against" agree on what a card is.
export const CREDIT_CARD_SUBTYPE = "Credit Card";

/**
 * Whether a chart-of-accounts row is the credit-card liability a card statement
 * belongs to.
 */
export function isCreditCardAccount(account) {
  return (
    (account?.type || "").trim().toLowerCase() === "liability" &&
    (account?.subtype || "").trim().toLowerCase() ===
      CREDIT_CARD_SUBTYPE.toLowerCase()
  );
}
