/**
 * The documents a payment or a credit can be settled against.
 *
 * Three screens need the same answer — "which invoices (or bills) of this party
 * are posted and still owe something?" — the payments register (to show which
 * document a receipt settles, and to offer the open ones when an unapplied
 * receipt is applied), the credit note list and the credit note form (to apply an
 * open credit). The rule about which statuses may take money lives here once, and
 * so does the fetch, because a register of twenty payments would otherwise ask the
 * API for the same customer's invoices twenty times.
 *
 * The cache belongs to the composable's instance, so it lasts as long as the
 * screen that asked: a screen calls `forget()` after a write, because a payment or
 * a credit moves a balance and a cached list would then be wrong.
 */

import billService from "../services/billService";
import invoiceService from "../services/invoiceService";
import { PICKER_PAGE_SIZE } from "../utils/pagination";

/** The statuses in which a document has been posted and may take money. */
export const PAYABLE_STATUSES = {
  // A sent invoice is still waiting to be paid; a draft owes nothing.
  customer: ["approved", "sent", "overdue"],
  // A bill has no "sent" step: it is posted and then paid.
  vendor: ["approved", "overdue"],
};

/** The collection key each side's list endpoint answers with. */
const COLLECTION = { customer: "invoices", vendor: "bills" };

export function usePartyDocuments() {
  const cache = new Map();

  /**
   * Every document of `partyId`, fetched once and kept for this screen.
   *
   * `kind` is `"customer"` (invoices) or `"vendor"` (bills). A payment may name a
   * settled document as well as an open one, so the list is not narrowed here.
   */
  const documentsOf = async (kind, partyId) => {
    if (!partyId) return [];

    const key = `${kind}:${partyId}`;
    if (cache.has(key)) return cache.get(key);

    const response =
      kind === "customer"
        ? await invoiceService.getInvoices({
            customer_id: partyId,
            per_page: PICKER_PAGE_SIZE,
          })
        : await billService.getBills({
            vendor_id: partyId,
            per_page: PICKER_PAGE_SIZE,
          });

    const documents = response.data[COLLECTION[kind]] || [];
    cache.set(key, documents);
    return documents;
  };

  /** The subset of `documents` that is posted and still owes something. */
  const openDocuments = (documents, kind) =>
    (documents || []).filter(
      (document) =>
        PAYABLE_STATUSES[kind].includes(document.status) &&
        Number(document.balance) > 0,
    );

  /** Drop everything cached, after a write has moved a balance. */
  const forget = () => cache.clear();

  return { documentsOf, openDocuments, forget };
}
