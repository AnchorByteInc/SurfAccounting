<template>
  <!--
    The figures under a priced document: what it is worth in its own currency, and
    — for a foreign one — what the ledger will carry. Shared by the quote, purchase
    order and recurring template forms, which all price lines the same way; the
    arithmetic itself is `utils/documentTotals.js`.
  -->
  <div class="flex justify-end px-6">
    <div class="w-full md:w-64 space-y-3">
      <div class="flex justify-between text-sm">
        <span class="text-muted">Subtotal</span>
        <span class="font-bold text-on-surface">{{
          formatMoney(totals.subtotal, currency)
        }}</span>
      </div>

      <!-- A document with more than one tax rate names each of them; one rate is
           simply "Tax". -->
      <template v-if="Object.keys(totals.taxBreakdown).length > 1">
        <div
          v-for="(amount, name) in totals.taxBreakdown"
          :key="name"
          class="flex justify-between text-sm"
        >
          <span class="text-muted">{{ name }}</span>
          <span class="font-bold text-on-surface">{{
            formatMoney(amount, currency)
          }}</span>
        </div>
      </template>
      <div v-else class="flex justify-between text-sm">
        <span class="text-muted">Tax</span>
        <span class="font-bold text-on-surface">{{
          formatMoney(totals.tax, currency)
        }}</span>
      </div>

      <div
        class="flex justify-between text-lg font-bold border-t border-divider pt-3 text-on-surface"
      >
        <span>Total</span>
        <span>{{ formatMoney(totals.total, currency) }}</span>
      </div>

      <template v-if="totals.isForeign">
        <div class="flex justify-between text-sm border-t border-divider pt-3">
          <span class="text-muted">In {{ baseCurrency }}</span>
          <span class="font-bold text-on-surface">{{
            totals.hasRate ? formatMoney(totals.posted, baseCurrency) : "—"
          }}</span>
        </div>
        <p v-if="!totals.hasRate" class="text-xs text-error text-right">
          Enter an exchange rate to see the amount the ledger will carry.
          {{ documentLabel }} can still be saved without one; the API refuses to
          post it until a rate is entered.
        </p>
      </template>
    </div>
  </div>
</template>

<script setup>
import { formatMoney } from "../utils/currencies";

defineProps({
  //: The result of `documentTotals()`.
  totals: { type: Object, required: true },
  currency: { type: String, default: "" },
  baseCurrency: { type: String, default: "" },
  //: What the document is called in the sentence about a missing rate.
  documentLabel: { type: String, default: "This document" },
});
</script>
