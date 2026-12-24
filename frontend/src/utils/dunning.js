/**
 * How a dunning row is described on screen.
 *
 * The API answers with where each overdue invoice stands — how late, how much,
 * how often chased, and whether another letter may go out today — and the list and
 * the detail panel both have to say the same thing about it. The wording lives
 * here so "next step" reads the same in the table as in the panel, and so the
 * screen does not have to know the reminder limit the API enforces.
 */

//: How many reminders the API sends before the next step is a person's decision.
//: Mirrors `MAX_DUNNING_LEVEL` in `backend/models/dunning.py`; the API is still
//: the authority — `next_level` is null once the limit is reached.
export const MAX_DUNNING_LEVEL = 3;

/** "Reminder 2" for a level, or an empty string when no reminder has gone out. */
export const reminderLabel = (level) =>
  Number(level) > 0 ? `Reminder ${level}` : "";

/**
 * How many reminders have been sent for this invoice.
 *
 * `level` is the count the API keeps, so it is the one that always answers; the
 * letters are only used when a row arrived without it.
 */
export const remindersSent = (row) =>
  Number(row?.level) || row?.letters?.length || 0;

/**
 * What happens to this invoice next, in one phrase.
 *
 * The three answers a reader needs: another letter is due (and which one), the
 * limit is reached so it is somebody's call, or the API has named a reason it
 * cannot be reminded today (too soon after the last letter, nothing outstanding).
 */
export const nextStepLabel = (row) => {
  if (!row) return "";
  if (row.can_send) {
    return row.next_level
      ? `Reminder ${row.next_level} is due`
      : "Ready to remind";
  }
  if (row.next_level == null && remindersSent(row) >= MAX_DUNNING_LEVEL) {
    return "No further reminder — a person's decision";
  }
  return "Waiting";
};

/** The sentence explaining why no reminder may be sent today, or an empty string. */
export const refusalReason = (row) => (row?.can_send ? "" : row?.reason || "");

/** "3 days" / "1 day" — how late the invoice is. */
export const daysOverdueLabel = (row) => {
  const days = Number(row?.days_overdue) || 0;
  return `${days} ${days === 1 ? "day" : "days"}`;
};

//: The statuses in which an invoice has been posted and is a receivable: a draft
//: owes nothing and a cancelled one is not owed.
const POSTED_INVOICE_STATUSES = ["approved", "sent", "overdue"];

/** Today as `YYYY-MM-DD` in the reader's own time zone, which is the day they mean. */
const localISODate = (date = new Date()) => {
  const offset = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 10);
};

/**
 * Whether an invoice is overdue in the sense the dunning API means.
 *
 * The API works this out from today's date rather than from a stored status — an
 * invoice that is past its due date is not automatically moved to `overdue` — so
 * the invoice list asks the same three questions to decide whether to offer a
 * reminder: is it posted, does it still owe something, and is its due date past.
 */
export const isOverdueInvoice = (invoice, asOf = new Date()) => {
  if (!invoice?.due_date) return false;
  if (!POSTED_INVOICE_STATUSES.includes(invoice.status)) return false;
  if (Number(invoice.balance) <= 0) return false;

  const today = typeof asOf === "string" ? asOf : localISODate(asOf);
  return String(invoice.due_date) < today;
};
