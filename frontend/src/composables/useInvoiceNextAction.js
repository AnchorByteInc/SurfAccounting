import { computed, ref } from "vue";
import invoiceService from "../services/invoiceService";
import { useAuthStore } from "../stores/auth";
import { apiErrorMessage } from "../utils/apiErrors";
import { creditLimitRefusal } from "../utils/creditLimit";
import { INVOICE_ACTIONS, invoiceNextAction } from "../utils/invoiceWorkflow";

/**
 * The next lifecycle step of an invoice, and the request it makes.
 *
 * The invoice screen and the invoices table both offer "the one thing left to do"
 * with this invoice — approve it, send it, pay it, mark it paid — and both have to
 * answer the same refusal (a credit limit an administrator may deliberately
 * exceed) and report the same failure. Keeping that in one place means the two
 * cannot drift apart as the lifecycle changes, and lets the screen render the step
 * as an ordinary bar action instead of a button of its own.
 *
 * `getInvoice` is a function rather than the object so the caller can pass a
 * reactive record, a prop or a `ref` and still be read at call time.
 */
export function useInvoiceNextAction(
  getInvoice,
  { onPay, onUpdated, onError } = {},
) {
  // Who may post past a customer's credit limit is a question about the session,
  // not about this action, so it is read from the store rather than passed in.
  const authStore = useAuthStore();

  // Lifecycle transitions the action performs itself. Paying is different: it
  // opens the payment dialog, so it is delegated to the caller through `onPay`.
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

  // Where a refusal is shown. A screen that has somewhere better to put it — the
  // banner at the top of the invoice form — passes `onError`; the invoices table,
  // which has no such place, keeps the browser's dialog.
  const report = (message) => {
    if (onError) onError(message);
    else alert(message);
  };

  const action = computed(() => invoiceNextAction(getInvoice()));
  const config = computed(() => INVOICE_ACTIONS[action.value] || {});

  /**
   * Offer an administrator the deliberate override when the posting was refused
   * by the customer's credit limit (M-16).
   *
   * The API sends `error: "credit_limit_exceeded"` with the figures, so this reacts
   * to the refusal rather than to its wording, and asks before exceeding a limit
   * the business set. Returns whether the posting was retried, so `run` knows not
   * to report the original failure as well.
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
      await transition.requestPastCreditLimit(getInvoice().id);
    } catch (retryError) {
      console.error("Failed to override the credit limit:", retryError);
      report(apiErrorMessage(retryError, transition.failure));
      return true;
    }

    onUpdated?.();
    return true;
  };

  const run = async () => {
    if (!action.value) return;

    if (action.value === "pay") {
      onPay?.();
      return;
    }

    if (!confirm(config.value.confirmMessage(getInvoice()))) return;

    const transition = transitions[action.value];
    isSubmitting.value = true;
    onError?.("");
    try {
      await transition.request(getInvoice().id);
      onUpdated?.();
    } catch (error) {
      if (await retryPastCreditLimit(error)) return;
      console.error(`Failed to ${action.value} invoice:`, error);
      report(apiErrorMessage(error, transition.failure));
    } finally {
      isSubmitting.value = false;
    }
  };

  return { action, config, isSubmitting, run };
}
