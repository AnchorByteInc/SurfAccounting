<template>
  <button
    v-if="action"
    @click.stop="run"
    :disabled="isSubmitting"
    :title="config.title"
    :class="buttonClasses"
  >
    <span class="material-icons text-[20px]">{{ config.icon }}</span>
    <span v-if="!compact" class="text-sm font-medium">{{ config.label }}</span>
  </button>
</template>

<script setup>
import { computed } from "vue";
import { useInvoiceNextAction } from "../composables/useInvoiceNextAction";

const props = defineProps({
  invoice: { type: Object, required: true },
  // Icon-only rendering for dense contexts such as the invoices table.
  compact: { type: Boolean, default: false },
});

const emit = defineEmits(["pay", "updated"]);

// The rules about which step comes next, and what taking it does, live in the
// composable so this button and the invoice screen's bar offer the same one.
const { action, config, isSubmitting, run } = useInvoiceNextAction(
  () => props.invoice,
  { onPay: () => emit("pay"), onUpdated: () => emit("updated") },
);

const buttonClasses = computed(() => [
  "flex items-center justify-center rounded-full",
  props.compact ? "p-2" : "h-[40px] px-4 gap-2",
  config.value.tone === "success"
    ? "text-green-600 hover:bg-green-600/8"
    : "text-primary hover:bg-primary/8",
]);
</script>
