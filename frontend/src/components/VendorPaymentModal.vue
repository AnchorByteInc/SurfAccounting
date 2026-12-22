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
          <h2 class="mb-6">Record Payment for Bill {{ bill?.bill_number }}</h2>
          <div class="space-y-4">
            <div class="form-group">
              <label class="form-label">Payment Date</label>
              <DateInput v-model="payment.date" required />
            </div>
            <div class="form-group">
              <label class="form-label">Amount</label>
              <input
                v-model.number="payment.amount"
                type="number"
                step="0.01"
                min="0.01"
                required
                class="form-input"
                :max="bill?.balance"
              />
              <p class="mt-2 text-xs text-muted">
                Outstanding: {{ formatMoney(bill?.balance, baseCurrency) }}
                <template v-if="isForeign">
                  ({{ formatMoney(bill?.currency_total, bill?.currency) }} at
                  {{ bill?.exchange_rate }})
                </template>
              </p>
            </div>
            <!--
              A bill in a foreign currency is recorded at one rate and settled at
              another, and the statement is the only place the settled one shows
              up. Entering both amounts is what lets the difference be booked as
              an exchange gain or loss instead of leaving a residue on A/P.
            -->
            <div v-if="isForeign" class="form-group">
              <label class="form-label"
                >Amount Charged to the Account ({{ baseCurrency }})</label
              >
              <input
                v-model.number="payment.settlement_amount"
                type="number"
                step="0.01"
                min="0.01"
                class="form-input"
              />
              <p class="mt-2 text-xs text-muted">
                What the bank or card statement actually shows. Leave it equal
                to the amount above until the statement arrives.
              </p>
              <p
                v-if="exchangeDifference !== 0"
                class="mt-2 text-xs"
                :class="exchangeDifference > 0 ? 'text-error' : 'text-muted'"
              >
                {{ exchangeDifference > 0 ? "Exchange loss" : "Exchange gain" }}
                of
                {{ formatMoney(Math.abs(exchangeDifference), baseCurrency) }}
                will be posted.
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
              <label class="form-label">Withdraw From Account</label>
              <select v-model="payment.account_id" required class="form-select">
                <option v-for="a in bankAccounts" :key="a.id" :value="a.id">
                  {{ a.code }} - {{ a.name }}
                </option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label">Reference / Memo</label>
              <input
                v-model="payment.reference"
                type="text"
                class="form-input"
                placeholder="Check #, statement line, etc."
              />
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
        <!-- The API refuses a payment it cannot post (unapproved bill, an amount
             above the balance, an account without the funds, a closed period),
             and the reason is what the user needs in order to correct it. -->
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
import { ref, reactive, watch, computed } from "vue";
import billService from "../services/billService";
import accountService from "../services/accountService";
import DateInput from "./DateInput.vue";
import { apiErrorMessage } from "../utils/apiErrors";
import { DEFAULT_CURRENCY, formatMoney } from "../utils/currencies";

const props = defineProps({
  isOpen: Boolean,
  bill: Object,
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
  reference: "",
});

//: The ledger's currency, which is what the bill's balance is kept in.
const baseCurrency = computed(
  () => props.bill?.base_currency || DEFAULT_CURRENCY,
);

//: True when the bill was issued in a currency other than the ledger's own.
const isForeign = computed(
  () => !!props.bill?.currency && props.bill.currency !== baseCurrency.value,
);

//: Positive when the account was charged more than the bill owes.
const exchangeDifference = computed(
  () =>
    Math.round(
      ((Number(payment.settlement_amount) || 0) -
        (Number(payment.amount) || 0)) *
        100,
    ) / 100,
);

const fetchBankAccounts = async () => {
  try {
    const response = await accountService.getAccounts({
      per_page: 100,
      type: "payment",
    });
    // Filter for bank/cash/credit card accounts
    bankAccounts.value = response.data.accounts;
    if (bankAccounts.value.length > 0 && !payment.account_id) {
      payment.account_id = bankAccounts.value[0].id;
    }
  } catch (error) {
    console.error("Failed to fetch bank accounts:", error);
  }
};

watch(
  () => props.isOpen,
  (newVal) => {
    if (newVal && props.bill) {
      payment.amount = props.bill.balance;
      // Until the statement arrives the two amounts are the same, so a payment
      // recorded in a hurry books no exchange difference.
      payment.settlement_amount = props.bill.balance;
      payment.date = new Date().toISOString().split("T")[0];
      formError.value = "";
      fetchBankAccounts();
    }
  },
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
      bill_id: props.bill.id,
      vendor_id: props.bill.vendor_id,
      settlement_amount: isForeign.value ? payment.settlement_amount : null,
    };
    await billService.createVendorPayment(paymentData);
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
