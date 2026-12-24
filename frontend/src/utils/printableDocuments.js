/**
 * What each kind of document is on its printed page.
 *
 * Every document the application sends out — an invoice, a quote, a purchase
 * order, a bill, a credit note — is printed from one layout: the business and the
 * document's own number in the heading, the counterparty, the priced lines, the
 * totals and the free text the document carries. What differs is a handful of
 * facts, and they are collected here once so `DocumentPrintView.vue` never has to
 * ask "which kind is this?" in the middle of its markup.
 *
 * The screen's figures are the counterparty's, not the ledger's: `balance` and the
 * plain totals are kept in the installation's currency, and `currency_*` holds the
 * same amounts in the currency the document was written in. A printed document is
 * the counterparty's copy, so everything on it is converted back at the rate the
 * document was posted at — see `ownAmounts`.
 */

import invoiceService from "../services/invoiceService";
import quoteService from "../services/quoteService";
import purchaseOrderService from "../services/purchaseOrderService";
import billService from "../services/billService";
import creditNoteService from "../services/creditNoteService";
import { DEFAULT_CURRENCY, formatMoney } from "./currencies";
import { roundMoney } from "./money";

/**
 * The document's own currency, rate and figures.
 *
 * `subtotal`, `total` and `balance` are in the ledger's currency because that is
 * what was posted; the `currency_*` columns are the same amounts in the currency
 * the counterparty was given. The printed page shows the latter, and restates the
 * balance at the rate the document carries so it adds up against the total the
 * reader can see.
 */
export const ownAmounts = (document) => {
  const currency = document?.currency || DEFAULT_CURRENCY;
  const rate =
    Number(document?.exchange_rate) > 0 ? Number(document.exchange_rate) : 1;
  const total = Number(document?.currency_total ?? document?.total ?? 0);
  const balance = roundMoney(Number(document?.balance ?? 0) / rate, currency);

  return {
    currency,
    subtotal: Number(document?.currency_subtotal ?? document?.subtotal ?? 0),
    taxes: document?.currency_tax_breakdown || [],
    total,
    balance,
    paid: roundMoney(total - balance, currency),
  };
};

const money = (amount, currency) => formatMoney(amount, currency);

/**
 * Subtotal and one row per tax, in the document's own currency — the block every
 * printed accounting document starts its totals with.
 */
const subtotalRows = (document) => {
  const amounts = ownAmounts(document);
  const rows = [
    { label: "Subtotal", value: money(amounts.subtotal, amounts.currency) },
  ];
  amounts.taxes.forEach((tax) => {
    rows.push({ label: tax.name, value: money(tax.amount, amounts.currency) });
  });
  return { rows, amounts };
};

/** The row a total is printed in, emphasised because it is the figure people read. */
const totalRow = (amounts) => ({
  label: "Total",
  value: money(amounts.total, amounts.currency),
  emphasis: true,
});

/** A totals row that carries a sentence rather than a figure ("Valid until 2026-04-03"). */
const textRow = (text) => ({ label: text, value: "" });

/** A row naming a date, or `null` when the document carries none. */
const dateRow = (prefix, value) =>
  value ? textRow(`${prefix} ${value}`) : null;

export const PRINTABLE_DOCUMENTS = {
  invoice: {
    title: "Invoice",
    partyLabel: "Bill To",
    party: (document) => document.customer,
    number: (document) => document.invoice_number,
    dates: (document) => [
      { label: "Invoice Date", value: document.issue_date },
      { label: "Due Date", value: document.due_date },
    ],
    showStatus: true,
    email: true,
    fetch: (id) => invoiceService.getInvoice(id),
    pdf: (id) => invoiceService.getInvoicePdf(id),
    notes: (document) => document.notes,
    totals: (document) => {
      const { rows, amounts } = subtotalRows(document);
      rows.push(totalRow(amounts));
      if (amounts.paid > 0) {
        rows.push({
          label: "Amount Paid",
          value: `-${money(amounts.paid, amounts.currency)}`,
        });
      }
      rows.push({
        label: "Balance Due",
        value: money(amounts.balance, amounts.currency),
        emphasis: true,
      });
      return rows;
    },
  },

  quote: {
    title: "Quote",
    partyLabel: "Prepared For",
    party: (document) => document.customer,
    number: (document) => document.quote_number,
    dates: (document) => [
      { label: "Issued", value: document.issue_date },
      { label: "Expires", value: document.expiry_date },
    ],
    showStatus: true,
    email: false,
    fetch: (id) => quoteService.getQuote(id),
    pdf: (id) => quoteService.getQuotePdf(id),
    notes: (document) => document.notes,
    terms: (document) => document.terms,
    totals: (document) => {
      const { rows, amounts } = subtotalRows(document);
      rows.push(totalRow(amounts));
      // The day the offer stops standing, printed under the total it applies to.
      const validity = dateRow("Valid until", document.expiry_date);
      if (validity) rows.push(validity);
      return rows;
    },
  },

  purchase_order: {
    title: "Purchase Order",
    partyLabel: "Ordered From",
    party: (document) => document.vendor,
    number: (document) => document.order_number,
    //: An order prices its lines with `unit_cost`, the way a bill does.
    unitAmountField: "unit_cost",
    dates: (document) => [
      { label: "Order Date", value: document.order_date },
      { label: "Expected", value: document.expected_date },
    ],
    showStatus: true,
    email: false,
    fetch: (id) => purchaseOrderService.getPurchaseOrder(id),
    pdf: (id) => purchaseOrderService.getPurchaseOrderPdf(id),
    notes: (document) => document.notes,
    terms: (document) => document.terms,
    totals: (document) => {
      const { rows, amounts } = subtotalRows(document);
      rows.push(totalRow(amounts));
      const expected = dateRow("Expected", document.expected_date);
      if (expected) rows.push(expected);
      return rows;
    },
  },

  bill: {
    title: "Bill",
    partyLabel: "From",
    party: (document) => document.vendor,
    number: (document) => document.bill_number,
    unitAmountField: "unit_cost",
    dates: (document) => [
      { label: "Bill Date", value: document.issue_date },
      { label: "Due Date", value: document.due_date },
    ],
    showStatus: true,
    email: false,
    fetch: (id) => billService.getBill(id),
    pdf: (id) => billService.getBillPdf(id),
    notes: (document) => document.notes,
    totals: (document) => {
      const { rows, amounts } = subtotalRows(document);
      rows.push(totalRow(amounts));
      rows.push({
        label: "Balance Due",
        value: money(amounts.balance, amounts.currency),
        emphasis: true,
      });
      return rows;
    },
  },

  credit_note: {
    title: "Credit Note",
    partyLabel: "Credited To",
    party: (document) => document.customer,
    number: (document) => document.credit_note_number,
    //: A credit note has no due date and no lifecycle of its own to report.
    dates: (document) => [{ label: "Issued", value: document.issue_date }],
    showStatus: false,
    email: false,
    fetch: (id) => creditNoteService.getCreditNote(id),
    pdf: (id) => creditNoteService.getCreditNotePdf(id),
    notes: (document) => document.reason,
    terms: () => null,
    totals: (document) => {
      const { rows, amounts } = subtotalRows(document);
      rows.push(totalRow(amounts));
      rows.push({
        label: "Credited",
        value: money(amounts.total, amounts.currency),
      });
      if (document.invoice_number) {
        // The invoice this note corrects is named on it, so the two documents can
        // be read side by side.
        rows.push(textRow(`Against invoice ${document.invoice_number}`));
      }
      return rows;
    },
  },
};

/** The printed form of one kind of document, or `undefined` for anything else. */
export const printableDocument = (kind) => PRINTABLE_DOCUMENTS[kind];
