<template>
  <div class="space-y-4">
    <CurrencySelect
      :model-value="currency"
      :label="label"
      :hint="hint"
      @update:model-value="emit('update:currency', $event)"
    />

    <!--
      A document in the ledger's own currency converts at a factor of one, so
      there is no rate to ask for. Saying why is better than an empty box the
      user thinks they have to fill in.
    -->
    <p v-if="!isForeign" class="text-xs text-muted">
      This document is in the ledger's currency ({{ baseCurrency }}), so it
      posts at a rate of 1. There is no rate to enter.
    </p>

    <template v-else>
      <div class="form-group">
        <label class="form-label"
          >Exchange Rate ({{ currency }} → {{ baseCurrency }}) *</label
        >
        <input
          :value="exchangeRate ?? ''"
          type="number"
          step="0.00000001"
          min="0"
          class="form-input"
          placeholder="e.g. 1.0700"
          @input="emit('update:exchangeRate', readRate($event))"
        />
        <p class="mt-2 text-xs text-muted">
          {{ rateHint }}
        </p>
      </div>

      <div class="form-group">
        <label class="form-label">Where the Rate Came From</label>
        <select
          :value="rateSource"
          class="form-select"
          @change="emit('update:rateSource', $event.target.value)"
        >
          <option value="statement">The card statement</option>
          <option value="manual">Entered by hand</option>
          <option value="estimated">Estimated — still to be confirmed</option>
        </select>
        <!-- An estimated rate is a placeholder: the ledger posts with it, so the
             user has to know the figures are provisional until it is confirmed. -->
        <p v-if="isProvisional" class="mt-2 text-xs text-error">
          This rate is provisional. The amounts posted to the ledger use it
          until you confirm the rate from the statement that settled the
          document.
        </p>
      </div>

      <div class="form-group">
        <label class="form-label">Rate Date</label>
        <DateInput
          :model-value="rateDate"
          placeholder="Same as the issue date"
          @update:model-value="emit('update:rateDate', $event)"
        />
        <p class="mt-2 text-xs text-muted">
          The day the rate applied. Left empty, it follows the issue date.
        </p>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed } from "vue";
import CurrencySelect from "./CurrencySelect.vue";
import DateInput from "./DateInput.vue";
import { DEFAULT_CURRENCY } from "../utils/currencies";

const props = defineProps({
  //: The document's own currency and the ledger's, which decides whether a rate
  //: is meaningful at all.
  currency: { type: String, default: DEFAULT_CURRENCY },
  baseCurrency: { type: String, default: DEFAULT_CURRENCY },
  exchangeRate: { type: [Number, String], default: null },
  rateSource: { type: String, default: "manual" },
  rateDate: { type: String, default: "" },
  label: { type: String, default: "Currency *" },
  hint: { type: String, default: "" },
  rateHint: {
    type: String,
    default:
      "Foreign documents rarely print a rate — take it from the statement that settled it. A draft can be saved without one; posting it needs it.",
  },
});

const emit = defineEmits([
  "update:currency",
  "update:exchangeRate",
  "update:rateSource",
  "update:rateDate",
]);

// A document is foreign when it is in anything but the ledger's own currency;
// only then does the rate mean anything.
const isForeign = computed(
  () => !!props.currency && props.currency !== props.baseCurrency,
);

const isProvisional = computed(() => props.rateSource === "estimated");

// An empty box means "not known yet" rather than a rate of zero, and the box
// holds a number: the API stores the rate as a decimal, not as text.
const readRate = (event) => {
  const raw = event.target.value;
  return raw === "" ? null : Number(raw);
};
</script>
