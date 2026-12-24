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
          <h2 class="mb-6">{{ title }}</h2>
          <div class="space-y-4">
            <!--
              Opened without an invoice, the dialog records money that settles
              nothing yet: a deposit or a prepayment. The customer is chosen here,
              and the invoice it was for is optional (M-05).
            -->
            <template v-if="isUnapplied">
              <div class="form-group">
                <label class="form-label" for="payment_customer">
                  Customer *
                </label>
                <select
                  id="payment_customer"
                  v-model="payment.customer_id"
                  required
                  class="form-select"
                  @change="onCustomerChange"
                >
                  <option value="" disabled>Select a customer</option>
                  <option v-for="c in customers" :key="c.id" :value="c.id">
                    {{ c.name }}
                  </option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label" for="payment_invoice">Invoice</label>
                <select
                  id="payment_invoice"
                  v-model="payment.invoice_id"
                  class="form-select"
                >
                  <!-- Recording it against no invoice is a real choice: the money
                       then sits as a credit the customer holds. -->
                  <option :value="null">
                    Leave unapplied (customer credit)
                  </option>
                  <option
                    v-for="openInvoice in customerInvoices"
                    :key="openInvoice.id"
                    :value="openInvoice.id"
                  >
                    {{ openInvoice.invoice_number }} ·
                    {{ openInvoice.issue_date }} ·
                    {{ formatMoney(openInvoice.balance, baseCurrency) }}
                    outstanding
                  </option>
                </select>
                <p class="mt-2 text-xs text-muted">
                  Leave it unapplied for a deposit or a prepayment: the money is
                  in the account and the customer holds it as a credit until it
                  is applied to an invoice.
                </p>
              </div>
            </template>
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
                :min="isUnapplied ? 0.01 : null"
                :max="settledDocument?.balance"
              />
              <!-- Nothing is being settled, so there is no balance to show; the
                   amount is simply what arrived. -->
              <p v-if="settledDocument" class="mt-2 text-xs text-muted">
                Remaining Balance:
                {{ formatMoney(settledDocument.balance, baseCurrency) }}
                <template v-if="isForeign">
                  ({{
                    formatMoney(
                      settledDocument.currency_total,
                      settledDocument.currency,
                    )
                  }}
                  at {{ settledDocument.exchange_rate }})
                </template>
              </p>
              <p v-else class="mt-2 text-xs text-muted">
                Nothing is settled yet: the whole amount becomes a credit the
                customer holds.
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
import customerService from "../services/customerService";
import settingsService from "../services/settingsService";
import { usePartyDocuments } from "../composables/usePartyDocuments";
import DateInput from "./DateInput.vue";
import { apiErrorMessage } from "../utils/apiErrors";
import { DEFAULT_CURRENCY, formatMoney } from "../utils/currencies";
import { roundMoney } from "../utils/money";
import { PICKER_PAGE_SIZE } from "../utils/pagination";

const props = defineProps({
  isOpen: Boolean,
  //: The invoice this receipt settles. Without one the dialog records money that
  //: settles nothing yet — a deposit or a prepayment (M-05).
  invoice: Object,
});

const emit = defineEmits(["close", "saved"]);

const isSubmitting = ref(false);
const formError = ref("");
const bankAccounts = ref([]);
const customers = ref([]);
const customerInvoices = ref([]);
//: The ledger's currency, used while no invoice is named: there is no document
//: to take it from.
const ledgerCurrency = ref("");

const payment = reactive({
  date: new Date().toISOString().split("T")[0],
  amount: 0,
  settlement_amount: 0,
  method: "Bank Transfer",
  account_id: "",
  customer_id: "",
  invoice_id: null,
});

//: Opened without an invoice, the dialog is in its unapplied mode.
const isUnapplied = computed(() => !props.invoice);

const title = computed(() =>
  props.invoice
    ? `Record Payment for Invoice ${props.invoice.invoice_number}`
    : "Record Receipt",
);

//: The document this receipt settles, when one is named: the invoice the dialog
//: was opened for, or the one picked in unapplied mode.
const settledDocument = computed(() => {
  if (props.invoice) return props.invoice;
  return (
    customerInvoices.value.find(
      (invoice) => invoice.id === payment.invoice_id,
    ) || null
  );
});

//: The ledger's currency, which is what an invoice's balance and a payment
//: against it are both kept in.
const baseCurrency = computed(
  () =>
    props.invoice?.base_currency || ledgerCurrency.value || DEFAULT_CURRENCY,
);

//: True when the invoice was issued in a currency other than the ledger's own;
//: only then can the receipt settle at a rate of its own.
const isForeign = computed(
  () =>
    !!settledDocument.value?.currency &&
    settledDocument.value.currency !== baseCurrency.value,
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
      per_page: PICKER_PAGE_SIZE,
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

const fetchCustomers = async () => {
  try {
    const response = await customerService.getCustomers({
      per_page: PICKER_PAGE_SIZE,
    });
    customers.value = response.data.customers;
  } catch (error) {
    console.error("Failed to fetch customers:", error);
  }
};

//: The ledger's currency is only needed while nothing names an invoice.
const fetchLedgerCurrency = async () => {
  try {
    const response = await settingsService.getSettingsList();
    ledgerCurrency.value =
      response.data.settings?.[0]?.default_currency || DEFAULT_CURRENCY;
  } catch (error) {
    console.error("Failed to fetch settings:", error);
  }
};

const { documentsOf, openDocuments } = usePartyDocuments();

const fetchCustomerInvoices = async () => {
  customerInvoices.value = [];
  if (!payment.customer_id) return;

  try {
    // Only a posted invoice owes anything; one that is settled has no balance
    // left for a receipt to clear. The shared lookup knows both rules.
    const invoices = await documentsOf("customer", payment.customer_id);
    customerInvoices.value = openDocuments(invoices, "customer");
  } catch (error) {
    console.error("Failed to fetch the customer's invoices:", error);
  }
};

//: A receipt cannot settle an invoice of another customer, so the choice is
//: dropped when the customer changes.
const onCustomerChange = async () => {
  payment.invoice_id = null;
  await fetchCustomerInvoices();
};

// Picking an invoice fills the amounts in from its balance, the same way opening
// the dialog for that invoice would: the receipt clears the receivable, and the
// two amounts only differ once the statement says what actually arrived.
watch(
  () => payment.invoice_id,
  (invoiceId) => {
    const invoice = customerInvoices.value.find(
      (entry) => entry.id === invoiceId,
    );
    if (!invoice) return;
    payment.amount = invoice.balance;
    payment.settlement_amount = invoice.balance;
  },
);

watch(
  () => props.isOpen,
  (newVal) => {
    if (!newVal) return;

    formError.value = "";
    payment.date = new Date().toISOString().split("T")[0];

    if (props.invoice) {
      payment.amount = props.invoice.balance;
      // Until the statement arrives the two amounts are the same, so a receipt
      // recorded in a hurry books no exchange difference.
      payment.settlement_amount = props.invoice.balance;
    } else {
      // Nothing is settled, so there is no balance to default the amount to.
      payment.amount = 0;
      payment.settlement_amount = 0;
      payment.customer_id = "";
      payment.invoice_id = null;
      customerInvoices.value = [];
      fetchCustomers();
      fetchLedgerCurrency();
    }

    fetchBankAccounts();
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
      // In unapplied mode the money is recorded against the customer and settles
      // no invoice: it is a credit until it is applied to one.
      invoice_id: props.invoice ? props.invoice.id : payment.invoice_id || null,
      customer_id: props.invoice
        ? props.invoice.customer_id
        : payment.customer_id,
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
