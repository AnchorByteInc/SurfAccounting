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
        @submit.prevent="submitPayment"
      >
        <!-- Only the fields scroll, so the action buttons stay reachable. -->
        <div class="min-h-0 flex-1 overflow-y-auto">
          <h2 class="mb-6">
            Record Payment for Invoice {{ invoice?.invoice_number }}
          </h2>
          <div class="space-y-4">
            <div class="form-group">
              <label class="form-label">Payment Date</label>
              <DateInput v-model="payment.date" required />
            </div>
            <div class="form-group">
              <label class="form-label" for="payment_amount">
                Amount ({{ baseCurrency }})
              </label>
              <input
                id="payment_amount"
                v-model.number="payment.amount"
                type="number"
                step="0.01"
                required
                class="form-input"
                :max="invoice?.balance"
              />
              <p class="mt-2 text-xs text-muted">
                Remaining Balance:
                {{ formatMoney(invoice?.balance, baseCurrency) }}
                <template v-if="isForeign">
                  ({{
                    formatMoney(invoice?.currency_total, invoice?.currency)
                  }}
                  at {{ invoice?.exchange_rate }})
                </template>
              </p>
            </div>
            <!--
              A foreign invoice is cleared at the rate it was posted at and
              settled at whatever the bank converted the receipt at. Entering
              both amounts is what lets the difference be booked as a realised
              exchange gain or loss instead of leaving a residue on A/R.
            -->
            <div v-if="isForeign" class="form-group">
              <label class="form-label" for="payment_settlement_amount">
                Amount received ({{ baseCurrency }})
              </label>
              <input
                id="payment_settlement_amount"
                v-model.number="payment.settlement_amount"
                type="number"
                step="0.01"
                min="0.01"
                class="form-input"
              />
              <p class="mt-2 text-xs text-muted">
                What the bank or card statement actually shows, in
                {{ baseCurrency }}. Leave it equal to the amount above until the
                statement arrives.
              </p>
              <p
                v-if="exchangeDifference !== 0"
                class="mt-2 text-xs font-bold"
                :class="exchangeDifference > 0 ? 'text-primary' : 'text-error'"
              >
                {{
                  exchangeDifference > 0 ? "Exchange gain" : "Exchange loss"
                }}:
                {{ formatMoney(Math.abs(exchangeDifference), baseCurrency) }}
              </p>
            </div>
            <div class="form-group">
              <label class="form-label">Payment Method</label>
              <select v-model="payment.method" required class="form-select">
                <option value="Cash">Cash</option>
                <option value="Check">Check</option>
                <option value="Credit Card">Credit Card</option>
                <option value="Bank Transfer">Bank Transfer</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label">Deposit To Account</label>
              <select v-model="payment.account_id" required class="form-select">
                <option v-for="a in bankAccounts" :key="a.id" :value="a.id">
                  {{ a.code }} - {{ a.name }}
                </option>
              </select>
            </div>
          </div>
        </div>
        <div
          class="mt-6 flex shrink-0 flex-col gap-4 border-t border-divider pt-6 sm:flex-row-reverse"
        >
          <button
            type="submit"
            :disabled="isSubmitting"
            class="btn-primary w-full sm:w-auto"
          >
            {{ isSubmitting ? "Recording..." : "Record Payment" }}
          </button>
          <button
            type="button"
            @click="close"
            class="btn-secondary w-full sm:w-auto"
          >
            Cancel
          </button>
        </div>
        <!-- The API refuses a payment it cannot post (draft invoice, an amount
             above the balance, a closed period), and the reason is what the user
             needs in order to correct it. -->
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
import { ref, reactive, computed, watch } from "vue";
import paymentService from "../services/paymentService";
import accountService from "../services/accountService";
import DateInput from "./DateInput.vue";
import { apiErrorMessage } from "../utils/apiErrors";
import { DEFAULT_CURRENCY, formatMoney } from "../utils/currencies";
import { roundMoney } from "../utils/money";

const props = defineProps({
  isOpen: Boolean,
  invoice: Object,
});

const emit = defineEmits(["close", "saved"]);

const isSubmitting = ref(false);
const formError = ref("");
const bankAccounts = ref([]);

const payment = reactive({
  date: new Date().toISOString().split("T")[0],
  amount: 0,
  settlement_amount: 0,
  method: "Bank Transfer",
  account_id: "",
});

//: The ledger's currency, which is what the invoice's balance and a payment
//: against it are both kept in.
const baseCurrency = computed(
  () => props.invoice?.base_currency || DEFAULT_CURRENCY,
);

//: True when the invoice was issued in a currency other than the ledger's own;
//: only then can the receipt settle at a rate of its own.
const isForeign = computed(
  () =>
    !!props.invoice?.currency && props.invoice.currency !== baseCurrency.value,
);

//: Positive when more arrived than the receivable the payment clears.
const exchangeDifference = computed(() =>
  roundMoney(
    (Number(payment.settlement_amount) || 0) - (Number(payment.amount) || 0),
    baseCurrency.value,
  ),
);

//: Only a settlement the user actually changed is sent: a payment that arrived
//: at the posted rate books no difference at all.
const settlementWasChanged = computed(
  () =>
    isForeign.value &&
    roundMoney(payment.settlement_amount, baseCurrency.value) !==
      roundMoney(payment.amount, baseCurrency.value),
);

const fetchBankAccounts = async () => {
  try {
    const response = await accountService.getAccounts({
      per_page: 100,
      type: "payment",
    });
    bankAccounts.value = response.data.accounts;
    if (bankAccounts.value.length > 0 && !payment.account_id) {
      // Try to find "Cash" or "Bank" as default
      const defaultAcc =
        bankAccounts.value.find(
          (a) => a.name === "Cash" || a.name === "Bank",
        ) || bankAccounts.value[0];
      payment.account_id = defaultAcc.id;
    }
  } catch (error) {
    console.error("Failed to fetch bank accounts:", error);
  }
};

watch(
  () => props.isOpen,
  (newVal) => {
    if (newVal && props.invoice) {
      payment.amount = props.invoice.balance;
      // Until the statement arrives the two amounts are the same, so a receipt
      // recorded in a hurry books no exchange difference.
      payment.settlement_amount = props.invoice.balance;
      payment.date = new Date().toISOString().split("T")[0];
      formError.value = "";
      fetchBankAccounts();
    }
  },
  { immediate: true },
);

const close = () => {
  emit("close");
};

const submitPayment = async () => {
  isSubmitting.value = true;
  formError.value = "";
  try {
    const paymentData = {
      ...payment,
      settlement_amount: settlementWasChanged.value
        ? payment.settlement_amount
        : null,
      invoice_id: props.invoice.id,
      customer_id: props.invoice.customer_id,
    };
    await paymentService.createPayment(paymentData);
    emit("saved");
    close();
  } catch (error) {
    console.error("Failed to record payment:", error);
    formError.value = apiErrorMessage(error, "Failed to record payment.");
  } finally {
    isSubmitting.value = false;
  }
};
</script>
