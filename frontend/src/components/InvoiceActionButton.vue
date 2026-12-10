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
import { computed, ref } from "vue";
import invoiceService from "../services/invoiceService";
import { INVOICE_ACTIONS, invoiceNextAction } from "../utils/invoiceWorkflow";

const props = defineProps({
  invoice: { type: Object, required: true },
  // Icon-only rendering for dense contexts such as the invoices table.
  compact: { type: Boolean, default: false },
});

const emit = defineEmits(["pay", "updated"]);

// Lifecycle transitions the button performs itself. Paying is different: it opens
// the payment modal, so it is delegated to the parent through the `pay` event.
const transitions = {
  approve: {
    request: (id) => invoiceService.approveInvoice(id),
    failure: "Failed to approve invoice.",
  },
  send: {
    request: (id) => invoiceService.sendInvoice(id),
    failure: "Failed to send invoice.",
  },
  "mark-paid": {
    request: (id) => invoiceService.markInvoicePaid(id),
    failure: "Failed to mark invoice as paid.",
  },
};

const isSubmitting = ref(false);

const action = computed(() => invoiceNextAction(props.invoice));
const config = computed(() => INVOICE_ACTIONS[action.value] || {});

const buttonClasses = computed(() => [
  "flex items-center justify-center rounded-full",
  props.compact ? "p-2" : "h-[40px] px-4 gap-2",
  config.value.tone === "success"
    ? "text-green-600 hover:bg-green-600/8"
    : "text-primary hover:bg-primary/8",
]);

const run = async () => {
  if (action.value === "pay") {
    emit("pay");
    return;
  }

  if (!confirm(config.value.confirmMessage(props.invoice))) return;

  const transition = transitions[action.value];
  isSubmitting.value = true;
  try {
    await transition.request(props.invoice.id);
    emit("updated");
  } catch (error) {
    console.error(`Failed to ${action.value} invoice:`, error);
    alert(error.response?.data?.message || transition.failure);
  } finally {
    isSubmitting.value = false;
  }
};
</script>
