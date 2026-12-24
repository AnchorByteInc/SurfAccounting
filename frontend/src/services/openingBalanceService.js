import api from "./api";

/**
 * Opening balances (M-13).
 *
 * One GET answers the whole screen: the entry the books were opened with (or
 * `null`), every balance-sheet account with the amount that entry posts and the
 * balance it carries today, and whether the set balances. The two POSTs answer
 * with that same table again, so a screen never has to guess what changed — it
 * renders what the API says the books look like now.
 *
 * A correction is a reversal, not a delete: `reverse` posts the mirror image and
 * leaves the original entry in the journal.
 */
export default {
  getOpeningBalances() {
    return api.get("/opening_balances");
  },
  postOpeningBalances(data) {
    return api.post("/opening_balances", data);
  },
  reverseOpeningBalances(date) {
    // The date is optional: without it the API dates the reversal today.
    return api.post("/opening_balances/reverse", date ? { date } : {});
  },
};
