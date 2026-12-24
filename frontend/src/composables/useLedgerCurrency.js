/**
 * The ledger's currency, for a screen that has to format money (Q-09).
 *
 * `GET /api/settings` is where the installation records the currency its books
 * are kept in, and the amounts the API sends are already in it — or in the
 * document's own currency, where the document says so. A screen that printed
 * `$` and `toFixed(2)` was printing a dollar sign in a euro ledger; this is the
 * one place that asks the API for the code instead, so every screen formats with
 * `formatMoney(amount, currency)` and none of them guesses.
 *
 * The default is only what is shown between mount and the settings answer: an
 * amount is never left unformatted, and the code is replaced before anybody can
 * read a wrong one.
 */

import { ref } from "vue";
import settingsService from "../services/settingsService";
import { DEFAULT_CURRENCY } from "../utils/currencies";

export function useLedgerCurrency() {
  const currency = ref(DEFAULT_CURRENCY);

  /** Ask the API for the ledger currency; call it from the screen's `onMounted`. */
  const load = async () => {
    try {
      const response = await settingsService.getSettingsList();
      currency.value =
        response.data?.settings?.[0]?.default_currency || DEFAULT_CURRENCY;
    } catch (error) {
      // The rows are still worth showing, and the default is what the rest of the
      // SPA falls back to; the amounts are simply formatted in it.
      console.error("Failed to fetch the ledger currency:", error);
    }
  };

  return { currency, load };
}
