<template>
  <!--
    The credit-limit warning on an invoice or a bill being prepared (M-16).

    Shown only when the document would take the counterparty past their ceiling,
    so it never becomes furniture on the page: the figures come from
    `utils/creditLimit.js`, which reads the limit and the balance the API sends
    with the customer or vendor. The API refuses the posting either way — this is
    the sentence that arrives before the person tries, rather than after.
  -->
  <div
    v-if="check && check.exceeded"
    class="rounded-[14px] border-2 border-warning/50 bg-warning/5 px-4 py-3 text-sm"
    role="status"
  >
    <p class="flex items-center gap-2 font-bold text-on-surface">
      <span class="material-icons text-[20px] text-warning">warning</span>
      Above {{ check.name }}'s credit limit
    </p>
    <p class="mt-1 text-muted">
      This {{ kind }} would take them to
      <strong class="text-on-surface">{{ money(check.projected) }}</strong>,
      above their limit of
      <strong class="text-on-surface">{{ money(check.limit) }}</strong>
      (they already owe {{ money(check.outstanding) }}). An administrator has to
      {{ kind === "bill" ? "approve" : "post" }} it anyway.
    </p>
  </div>
</template>

<script setup>
import { formatMoney } from "../utils/currencies";

const props = defineProps({
  //: What `creditLimitCheck()` returned, or `null` when there is no limit.
  check: { type: Object, default: null },
  //: `invoice` or `bill` — the word the sentence uses for the document.
  kind: { type: String, default: "invoice" },
  //: The ledger's currency, which is the one the limit is stated in.
  currency: { type: String, required: true },
});

const money = (amount) => formatMoney(amount, props.currency);
</script>
