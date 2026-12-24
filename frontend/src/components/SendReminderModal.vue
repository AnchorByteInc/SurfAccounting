<template>
  <!--
    Sending one reminder: the next letter for an overdue invoice, with the words
    left to the writer.

    A reminder nobody writes is a plain, polite letter the API composes; typing
    into the box replaces it. The dialog keeps the API's refusal on screen — too
    soon after the last letter, nothing outstanding, the limit reached — because
    that sentence names the date or the figure the person needs.
  -->
  <div v-if="isOpen" class="modal-backdrop" @click="emit('close')">
    <div class="modal-container" @click.stop>
      <form @submit.prevent="send">
        <h2 class="mb-2">Send a reminder</h2>
        <p class="text-sm text-muted">
          Invoice {{ row?.invoice_number }} for
          {{ row?.customer_name || "the customer" }} is
          {{ daysOverdueLabel(row) }} overdue, with
          {{ formatMoney(row?.balance, row?.currency) }} outstanding.
          <template v-if="row?.next_level">
            This is reminder {{ row.next_level }} of {{ maxLevel }}.
          </template>
        </p>

        <div class="form-group mt-6">
          <label class="form-label" for="dunning_message">Message</label>
          <textarea
            id="dunning_message"
            v-model="message"
            rows="5"
            class="form-input"
            placeholder="Leave empty to send the standard reminder letter."
          ></textarea>
          <p class="mt-2 text-xs text-muted">
            The invoice PDF is attached to the reminder.
          </p>
        </div>

        <p
          v-if="formError"
          class="mt-4 rounded-lg bg-error/10 p-4 text-sm font-bold text-error"
          role="alert"
        >
          {{ formError }}
        </p>

        <div class="mt-6 flex flex-col gap-4 sm:flex-row-reverse">
          <button
            type="submit"
            class="btn-primary w-full sm:w-auto"
            :disabled="isSending"
          >
            {{ isSending ? "Sending..." : "Send reminder" }}
          </button>
          <button
            type="button"
            class="btn-secondary w-full sm:w-auto"
            @click="emit('close')"
          >
            Cancel
          </button>
        </div>
      </form>
    </div>
  </div>
</template>

<script setup>
import { ref, watch } from "vue";
import dunningService from "../services/dunningService";
import { formatMoney } from "../utils/currencies";
import { daysOverdueLabel, MAX_DUNNING_LEVEL } from "../utils/dunning";
import { apiErrorMessage } from "../utils/apiErrors";

const props = defineProps({
  isOpen: { type: Boolean, default: false },
  //: One row of `GET /dunning`: the invoice, how late it is and what it owes.
  row: { type: Object, default: null },
});

const emit = defineEmits(["close", "sent"]);

const maxLevel = MAX_DUNNING_LEVEL;

const message = ref("");
const isSending = ref(false);
const formError = ref("");

// Opening the dialog starts from a blank message, which asks the API for its
// standard letter, and from nothing the previous invoice said.
watch(
  () => props.isOpen,
  (isOpen) => {
    if (!isOpen) return;
    message.value = "";
    formError.value = "";
  },
  { immediate: true },
);

const send = async () => {
  if (isSending.value || !props.row) return;

  isSending.value = true;
  formError.value = "";
  try {
    const body = message.value.trim() ? { message: message.value.trim() } : {};
    const response = await dunningService.sendReminder(
      props.row.invoice_id,
      body,
    );
    // The screen that opened the dialog shows the API's sentence — which says
    // whether the letter was e-mailed or only recorded — and reloads the list.
    emit("sent", response.data);
    emit("close");
  } catch (error) {
    console.error("Failed to send the reminder:", error);
    formError.value = apiErrorMessage(error, "Failed to send the reminder.");
  } finally {
    isSending.value = false;
  }
};
</script>
