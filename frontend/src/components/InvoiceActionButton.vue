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
import { useAuthStore } from "../stores/auth";
import { apiErrorMessage } from "../utils/apiErrors";
import { creditLimitRefusal } from "../utils/creditLimit";
import { INVOICE_ACTIONS, invoiceNextAction } from "../utils/invoiceWorkflow";

const props = defineProps({
  invoice: { type: Object, required: true },
  // Icon-only rendering for dense contexts such as the invoices table.
  compact: { type: Boolean, default: false },
});

const emit = defineEmits(["pay", "updated"]);

// Who may post past a customer's credit limit is a question about the session,
// not about this button, so it is read from the store rather than passed in.
const authStore = useAuthStore();

// Lifecycle transitions the button performs itself. Paying is different: it opens
// the payment modal, so it is delegated to the parent through the `pay` event.
// Only approval can be retried past a customer's credit limit (M-16), so only it
// has a second request.
const transitions = {
  approve: {
    request: (id) => invoiceService.approveInvoice(id),
    requestPastCreditLimit: (id) =>
      invoiceService.approveInvoice(id, { overrideCreditLimit: true }),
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

/**
 * Offer an administrator the deliberate override when the posting was refused by
 * the customer's credit limit (M-16).
 *
 * The API sends `error: "credit_limit_exceeded"` with the figures, so this reacts
 * to the refusal rather than to its wording, and asks before exceeding a limit
 * the business set. Returns whether the posting was retried, so `run` knows not to
 * report the original failure as well.
 */
const retryPastCreditLimit = async (error) => {
  const refusal = creditLimitRefusal(error);
  const transition = transitions[action.value];
  if (!refusal || !authStore.isAdmin || !transition.requestPastCreditLimit) {
    return false;
  }

  const proceed = confirm(
    `${refusal.message}\n\nPost it anyway? This exceeds the credit limit the business set for this customer.`,
  );
  // Declining is still an answer: the refusal has been read in the dialog, so it
  // is not repeated as an alert on top.
  if (!proceed) return true;

  try {
    await transition.requestPastCreditLimit(props.invoice.id);
  } catch (retryError) {
    console.error("Failed to override the credit limit:", retryError);
    alert(apiErrorMessage(retryError, transition.failure));
    return true;
  }

  emit("updated");
  return true;
};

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
    if (await retryPastCreditLimit(error)) return;
    console.error(`Failed to ${action.value} invoice:`, error);
    alert(apiErrorMessage(error, transition.failure));
  } finally {
    isSubmitting.value = false;
  }
};
</script>
