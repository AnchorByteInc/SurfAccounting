<template>
  <!--
    Below 575px the dialog goes effectively full-screen (Design standards §7).
    The shared `.modal-backdrop` / `.modal-container` rules supply the default
    look; the phone overrides are plain utilities on top of them.
  -->
  <div v-if="isOpen" class="modal-backdrop max-[574px]:p-0" @click="close">
    <div
      class="modal-container max-[574px]:h-full max-[574px]:max-h-none max-[574px]:rounded-none"
      @click.stop
    >
      <form
        class="flex max-h-[calc(90dvh-3rem)] flex-col max-[574px]:h-full max-[574px]:max-h-none"
        @submit.prevent="send"
      >
        <!-- Only the fields scroll, so the action buttons stay reachable. -->
        <div class="min-h-0 flex-1 overflow-y-auto">
          <h2 class="mb-6">E-mail Invoice {{ invoice?.invoice_number }}</h2>
          <div class="space-y-4">
            <div class="form-group">
              <label class="form-label" for="email_to">To *</label>
              <input
                id="email_to"
                v-model="email.to"
                type="email"
                required
                class="form-input"
                placeholder="customer@example.com"
              />
              <p class="mt-2 text-xs text-muted">
                The invoice PDF is attached to the message.
              </p>
            </div>
            <div class="form-group">
              <label class="form-label" for="email_subject">Subject</label>
              <input
                id="email_subject"
                v-model="email.subject"
                type="text"
                class="form-input"
                :placeholder="`Invoice ${invoice?.invoice_number || ''}`"
              />
            </div>
            <div class="form-group">
              <label class="form-label" for="email_message">Message</label>
              <textarea
                id="email_message"
                v-model="email.message"
                rows="5"
                class="form-input"
                placeholder="Leave empty to send the standard message."
              ></textarea>
            </div>
          </div>
        </div>
        <div
          class="mt-6 flex shrink-0 flex-col gap-4 border-t border-divider pt-6 sm:flex-row-reverse"
        >
          <button
            type="submit"
            :disabled="isSending"
            class="btn-primary w-full sm:w-auto"
          >
            {{ isSending ? "Sending..." : "Send Invoice" }}
          </button>
          <button
            type="button"
            @click="close"
            class="btn-secondary w-full sm:w-auto"
          >
            Cancel
          </button>
        </div>
        <!-- The API refuses a draft, an invoice with no address to send it to and
             a deployment without a mail provider, and it says which; a provider
             that fails is a 502 with the same kind of sentence. -->
        <p
          v-if="formError"
          class="mt-4 rounded-lg bg-error/10 p-4 text-sm font-bold text-error"
          role="alert"
        >
          {{ formError }}
        </p>
      </form>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref, watch } from "vue";
import invoiceService from "../services/invoiceService";
import { apiErrorMessage } from "../utils/apiErrors";

const props = defineProps({
  isOpen: Boolean,
  //: The invoice being sent: its number names the message and its customer
  //: supplies the address the recipient box starts from.
  invoice: Object,
});

const emit = defineEmits(["close", "sent"]);

const isSending = ref(false);
const formError = ref("");

const email = reactive({
  to: "",
  subject: "",
  message: "",
});

// Opening the dialog starts from what the invoice already knows: the customer's
// address, and a subject naming the document. The message is left empty, which
// asks the API for its standard wording.
watch(
  () => props.isOpen,
  (isOpen) => {
    if (!isOpen) return;

    formError.value = "";
    email.to = props.invoice?.customer?.email || "";
    email.subject = props.invoice
      ? `Invoice ${props.invoice.invoice_number}`
      : "";
    email.message = "";
  },
  { immediate: true },
);

// Only what was actually written is sent: an empty subject or message is left
// out, so the API writes its own instead of sending a blank one.
const payload = () => {
  const body = {};
  if (email.to.trim()) body.to = email.to.trim();
  if (email.subject.trim()) body.subject = email.subject.trim();
  if (email.message.trim()) body.message = email.message.trim();
  return body;
};

const close = () => emit("close");

const send = async () => {
  if (isSending.value) return;

  isSending.value = true;
  formError.value = "";
  try {
    const response = await invoiceService.emailInvoice(
      props.invoice.id,
      payload(),
    );
    // The screen that opened the dialog shows the API's sentence ("Invoice
    // INV-0001 was e-mailed to ...") and reloads the document, whose status has
    // moved on if it was still `approved`.
    emit("sent", response.data);
    close();
  } catch (error) {
    console.error("Failed to e-mail the invoice:", error);
    formError.value = apiErrorMessage(error, "Failed to e-mail the invoice.");
  } finally {
    isSending.value = false;
  }
};
</script>
