<template>
  <!--
    Period-end foreign exchange revaluation.
    Two steps, because they are two decisions: first look at what is still open in
    a foreign currency, then supply the closing rate for each of those currencies
    and post the difference. Nothing is posted until the second button is pressed.
  -->
  <div class="card">
    <h3 class="mb-2">Period-end revaluation</h3>
    <p class="text-sm text-muted mb-6">
      Restates the open balances in a foreign currency at a closing rate and
      posts the unrealised exchange difference. Review the balances first; the
      posting is a journal entry dated the date below.
    </p>

    <div class="flex flex-wrap gap-6 items-end">
      <div class="mb-0">
        <label class="form-label">As of Date</label>
        <DateInput v-model="asOfDate" />
      </div>
      <button @click="loadBalances" :disabled="busy" class="btn-secondary">
        {{ balances === null ? "Load open balances" : "Refresh balances" }}
      </button>
    </div>

    <p v-if="errorMessage" class="text-error font-bold mt-4" role="alert">
      {{ errorMessage }}
    </p>

    <div v-if="balances && balances.length === 0" class="text-muted mt-6">
      Nothing is open in a foreign currency on {{ asOfDate }}.
    </div>

    <!-- One row per currency: what is open, and the rate to restate it at. -->
    <div
      v-else-if="balances && balances.length"
      class="table-scroll mt-6 border-t border-divider"
    >
      <table class="standard-table">
        <thead>
          <tr class="uppercase text-[10px] tracking-widest">
            <th>Currency</th>
            <th class="text-right">Receivable</th>
            <th class="text-right">Payable</th>
            <th>Documents</th>
            <th>Closing rate ({{ baseCurrency }})</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="balance in balances" :key="balance.currency">
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ balance.currency }}
            </td>
            <td class="whitespace-nowrap text-right text-on-surface">
              {{ formatMoney(balance.receivable, balance.base_currency) }}
            </td>
            <td class="whitespace-nowrap text-right text-on-surface">
              {{ formatMoney(balance.payable, balance.base_currency) }}
            </td>
            <td class="text-muted text-xs">
              {{ [...balance.invoices, ...balance.bills].join(", ") || "—" }}
            </td>
            <td>
              <input
                v-model="rates[balance.currency]"
                type="number"
                step="0.000001"
                min="0"
                :placeholder="`1 ${balance.currency} = ? ${balance.base_currency}`"
                class="form-input"
                :aria-label="`Closing rate for ${balance.currency}`"
              />
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div
      v-if="balances && balances.length"
      class="flex flex-wrap items-center gap-4 mt-6"
    >
      <button @click="postRevaluation" :disabled="busy" class="btn-primary">
        {{ busy ? "Posting..." : "Post revaluation" }}
      </button>
      <span class="text-sm text-muted">
        A rate is needed for every currency listed above.
      </span>
    </div>

    <!-- What the posting did, as the API describes it. -->
    <div v-if="result" class="mt-6 border-t border-divider pt-6 space-y-4">
      <p class="font-bold text-on-surface mb-0">
        Posted the exchange difference on
        {{ result.rows.length }}
        {{ result.rows.length === 1 ? "currency" : "currencies" }} as of
        {{ result.as_of_date }}.
      </p>
      <div class="table-scroll">
        <table class="standard-table">
          <thead>
            <tr class="uppercase text-[10px] tracking-widest">
              <th>Currency</th>
              <th class="text-right">Rate</th>
              <th class="text-right">Receivable</th>
              <th class="text-right">Payable</th>
              <th class="text-right">Difference</th>
              <th>Reference</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in result.rows" :key="row.currency">
              <td class="whitespace-nowrap font-medium text-on-surface">
                {{ row.currency }}
              </td>
              <td class="whitespace-nowrap text-right text-muted">
                {{ row.rate }}
              </td>
              <td class="whitespace-nowrap text-right text-on-surface">
                {{ formatMoney(row.receivable_booked, result.base_currency) }}
                <span class="text-muted">
                  →
                  {{
                    formatMoney(row.receivable_revalued, result.base_currency)
                  }}
                </span>
              </td>
              <td class="whitespace-nowrap text-right text-on-surface">
                {{ formatMoney(row.payable_booked, result.base_currency) }}
                <span class="text-muted">
                  →
                  {{ formatMoney(row.payable_revalued, result.base_currency) }}
                </span>
              </td>
              <td
                class="whitespace-nowrap text-right font-bold text-on-surface"
              >
                {{ formatMoney(row.net_difference, result.base_currency) }}
              </td>
              <td class="whitespace-nowrap text-muted text-xs">
                {{ row.reference }}
              </td>
            </tr>
          </tbody>
          <tfoot class="font-bold bg-background">
            <tr>
              <td colspan="4" class="px-4 py-4 text-on-surface">Total</td>
              <td class="px-4 py-4 text-right text-on-surface">
                {{
                  formatMoney(result.total_net_difference, result.base_currency)
                }}
              </td>
              <td></td>
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from "vue";
import { fxService } from "../services/fxService";
import { formatMoney } from "../utils/currencies";
import DateInput from "./DateInput.vue";

const today = new Date().toISOString().split("T")[0];

const asOfDate = ref(today);
const balances = ref(null);
const rates = ref({});
const result = ref(null);
const errorMessage = ref("");
const busy = ref(false);

const baseCurrency = computed(
  () => balances.value?.[0]?.base_currency || result.value?.base_currency,
);

const loadBalances = async () => {
  busy.value = true;
  errorMessage.value = "";
  result.value = null;
  try {
    const response = await fxService.getOpenBalances(asOfDate.value);
    balances.value = response.data.balances || [];
    // Keep whatever rates were already typed; a refresh must not clear them.
    const typed = { ...rates.value };
    rates.value = Object.fromEntries(
      balances.value.map((balance) => [
        balance.currency,
        typed[balance.currency] ?? "",
      ]),
    );
  } catch (error) {
    console.error("Error loading open foreign balances:", error);
    errorMessage.value =
      error.response?.data?.message ||
      "Failed to load the open foreign balances.";
  } finally {
    busy.value = false;
  }
};

const postRevaluation = async () => {
  // A rate is needed for every currency that still has a balance: the API
  // refuses a partial set, and "1 EUR = " is not a rate.
  const missing = (balances.value || []).filter(
    (balance) => !rates.value[balance.currency],
  );
  if (missing.length) {
    errorMessage.value = `Enter a closing rate for ${missing
      .map((balance) => balance.currency)
      .join(", ")} before posting.`;
    return;
  }

  busy.value = true;
  errorMessage.value = "";
  try {
    // The API takes rates as decimal strings, so the number a `<input
    // type="number">` produces is converted rather than sent as a float.
    const payload = Object.fromEntries(
      Object.entries(rates.value).map(([currency, rate]) => [
        currency,
        String(rate),
      ]),
    );
    const response = await fxService.postRevaluation(asOfDate.value, payload);
    result.value = response.data;
    // The balances have been restated, so what was open is now out of date.
    balances.value = null;
  } catch (error) {
    console.error("Error posting revaluation:", error);
    errorMessage.value =
      error.response?.data?.message || "Failed to post the revaluation.";
  } finally {
    busy.value = false;
  }
};
</script>
