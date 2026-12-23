import api from "./api";

// Period-end foreign exchange revaluation (F-25).
//
// Two calls: what is still open in a foreign currency, and the posting that
// restates it at a closing rate. The posting is the only write in the reporting
// area, so it lives on its own service rather than on `reportService`, whose
// methods are all reads.
export const fxService = {
  /** The foreign balances still open on `asOfDate`, per currency. */
  getOpenBalances(asOfDate) {
    const params = asOfDate ? `?as_of_date=${asOfDate}` : "";
    return api.get(`/fx/open-balances${params}`);
  },

  /**
   * Post the unrealised difference on the open foreign balances.
   *
   * `rates` maps a currency code to the closing rate — how many units of the
   * ledger's currency one unit of it is worth on `asOfDate`. A 400 comes back as
   * `{ message }` when the date falls in a closed period or a rate is missing.
   */
  postRevaluation(asOfDate, rates) {
    return api.post("/fx/revaluation", { as_of_date: asOfDate, rates });
  },
};

export default fxService;
