<template>
  <!--
    The aging table shared by the A/R and A/P reports: the two differ only in the
    column heading and in which field carries the party's name, so the buckets
    and the totals footer live here once.
  -->
  <div class="table-scroll">
    <table class="standard-table">
      <thead>
        <tr class="uppercase text-[10px] tracking-widest">
          <th>{{ partyLabel }}</th>
          <th class="text-right">Current</th>
          <th class="text-right">1-30 Days</th>
          <th class="text-right">31-60 Days</th>
          <th class="text-right">61-90 Days</th>
          <th class="text-right">Over 90 Days</th>
          <th class="text-right">Total</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row[nameKey]">
          <td class="whitespace-nowrap font-medium text-on-surface">
            {{ row[nameKey] }}
          </td>
          <td
            v-for="bucket in BUCKETS"
            :key="bucket"
            class="whitespace-nowrap text-right text-on-surface"
          >
            {{ formatMoney(row[bucket], currency) }}
          </td>
          <td class="whitespace-nowrap text-right font-bold text-on-surface">
            {{ formatMoney(row.total, currency) }}
          </td>
        </tr>
        <tr v-if="rows.length === 0">
          <td
            :colspan="BUCKETS.length + 2"
            class="px-6 py-10 text-center text-muted"
          >
            Nothing outstanding.
          </td>
        </tr>
      </tbody>
      <tfoot class="font-bold bg-background">
        <tr>
          <td class="px-4 py-4 text-on-surface">Total</td>
          <td
            v-for="bucket in BUCKETS"
            :key="bucket"
            class="px-4 py-4 text-right text-on-surface"
          >
            {{ formatMoney(summary[bucket], currency) }}
          </td>
          <td class="px-4 py-4 text-right text-on-surface">
            {{ formatMoney(summary.total, currency) }}
          </td>
        </tr>
      </tfoot>
    </table>
  </div>
</template>

<script setup>
import { formatMoney } from "../utils/currencies";

defineProps({
  /** Heading of the first column, e.g. "Customer". */
  partyLabel: { type: String, required: true },
  /** The row field holding the party's name: `customer_name` or `vendor_name`. */
  nameKey: { type: String, required: true },
  rows: { type: Array, default: () => [] },
  /** The report's `summary` object, one bucket plus `total`. */
  summary: { type: Object, default: () => ({}) },
  /** ISO-4217 code the amounts are in. */
  currency: { type: String, default: undefined },
});

// The bucket keys the API returns, in aging order.
const BUCKETS = ["current", "1-30", "31-60", "61-90", "90+"];
</script>
