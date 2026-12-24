// Credit limits, as the screens see them (M-16).
//
// The API is where a limit is *enforced*: `ensure_within_credit_limit` runs in
// the service that posts an invoice or a bill, so every caller — the REST API,
// the MCP tools, a script — obeys the same ceiling. A screen needs two things on
// top of that, and both are here so the invoice form, the bill form and the two
// posting actions agree about them:
//
// * a **warning** while the document is still being prepared, computed from the
//   counterparty's own `balance` and `credit_limit` — both of which the API sends
//   with the customer or vendor — so the person is told before they commit;
// * the **figures behind a refusal**, read out of the `400` the posting path
//   answers with (`error: "credit_limit_exceeded"`), so an administrator can be
//   offered the deliberate override instead of being shown a sentence about a
//   query parameter.
//
// The amount compared is what the *ledger* will owe, which for a foreign document
// is its converted total, not the figure in the document's own currency.

import { roundMoney } from "./money";

/**
 * The credit check for `counterparty` once `amount` is posted, or `null` when
 * they have no limit.
 *
 * `amount` is in the ledger's currency (`invoice.total` after conversion), as is
 * the counterparty's `balance`, because that is the currency the limit is stated
 * in.
 */
export function creditLimitCheck(counterparty, amount, currency) {
  const limit = counterparty?.credit_limit;
  if (limit === null || limit === undefined || limit === "") return null;

  const outstanding = Number(counterparty?.balance ?? 0) || 0;
  const projected = roundMoney(outstanding + (Number(amount) || 0), currency);

  return {
    name: counterparty?.name || "this counterparty",
    limit: Number(limit),
    outstanding,
    projected,
    exceeded: projected > Number(limit),
  };
}

/**
 * The figures behind a `credit_limit_exceeded` refusal, or `null` for any other
 * failure.
 *
 * Read from the response body rather than from the message: the API sends the
 * code and the amounts precisely so a screen does not have to match prose.
 */
export function creditLimitRefusal(error) {
  const body = error?.response?.data;
  if (!body || typeof body !== "object") return null;
  if (body.error !== "credit_limit_exceeded") return null;

  const figures = body.credit_limit || {};
  return {
    message: typeof body.message === "string" ? body.message : "",
    limit: Number(figures.limit ?? 0),
    outstanding: Number(figures.outstanding ?? 0),
    projected: Number(figures.projected ?? 0),
  };
}
