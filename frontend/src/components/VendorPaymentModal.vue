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
              Opened without a bill, the dialog records money that settles
              nothing yet: a prepayment to a vendor. The vendor is chosen here,
              and the bill it was for is optional (M-05).
            -->
            <template v-if="isUnapplied">
              <div class="form-group">
                <label class="form-label" for="vendor_payment_vendor">
                  Vendor *
                </label>
                <select
                  id="vendor_payment_vendor"
                  v-model="payment.vendor_id"
                  required
                  class="form-select"
                  @change="onVendorChange"
                >
                  <option value="" disabled>Select a vendor</option>
                  <option v-for="v in vendors" :key="v.id" :value="v.id">
                    {{ v.name }}
                  </option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label" for="vendor_payment_bill">Bill</label>
                <select
                  id="vendor_payment_bill"
                  v-model="payment.bill_id"
                  class="form-select"
                >
                  <!-- Paying against no bill is a real choice: the money then
                       sits as a prepayment the vendor owes us. -->
                  <option :value="null">Leave unapplied (prepayment)</option>
                  <option
                    v-for="openBill in vendorBills"
                    :key="openBill.id"
                    :value="openBill.id"
                  >
                    {{ openBill.bill_number }} · {{ openBill.issue_date }} ·
                    {{ formatMoney(openBill.balance, baseCurrency) }}
                    outstanding
                  </option>
                </select>
                <p class="mt-2 text-xs text-muted">
                  Leave it unapplied for a prepayment: the money has left the
                  account and settles no bill until it is applied to one.
                </p>
              </div>
            </template>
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
                :max="settledDocument?.balance"
              />
              <!-- Nothing is being settled, so there is no balance to show. -->
              <p v-if="settledDocument" class="mt-2 text-xs text-muted">
                Outstanding:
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
                Nothing is settled yet: the whole amount becomes a prepayment to
                this vendor.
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
import vendorService from "../services/vendorService";
import settingsService from "../services/settingsService";
import DateInput from "./DateInput.vue";
import { apiErrorMessage } from "../utils/apiErrors";
import { DEFAULT_CURRENCY, formatMoney } from "../utils/currencies";
import { roundMoney } from "../utils/money";
import { PICKER_PAGE_SIZE } from "../utils/pagination";
import { usePartyDocuments } from "../composables/usePartyDocuments";

const props = defineProps({
  isOpen: Boolean,
  //: The bill this payment settles. Without one the dialog records money that
  //: settles nothing yet — a prepayment to a vendor (M-05).
  bill: Object,
});

const emit = defineEmits(["close", "saved"]);

const isSubmitting = ref(false);
const formError = ref("");
const bankAccounts = ref([]);
const vendors = ref([]);
const vendorBills = ref([]);
//: The ledger's currency, used while no bill is named: there is no document to
//: take it from.
const ledgerCurrency = ref("");

const payment = reactive({
  date: new Date().toISOString().split("T")[0],
  amount: 0,
  settlement_amount: 0,
  method: "Bank Transfer",
  account_id: "",
  reference: "",
  vendor_id: "",
  bill_id: null,
});

//: Opened without a bill, the dialog is in its unapplied mode.
const isUnapplied = computed(() => !props.bill);

const title = computed(() =>
  props.bill
    ? `Record Payment for Bill ${props.bill.bill_number}`
    : "Record Vendor Payment",
);

//: The document this payment settles, when one is named: the bill the dialog was
//: opened for, or the one picked in unapplied mode.
const settledDocument = computed(() => {
  if (props.bill) return props.bill;
  return vendorBills.value.find((bill) => bill.id === payment.bill_id) || null;
});

//: The ledger's currency, which is what the bill's balance is kept in.
const baseCurrency = computed(
  () => props.bill?.base_currency || ledgerCurrency.value || DEFAULT_CURRENCY,
);

//: True when the bill was issued in a currency other than the ledger's own.
const isForeign = computed(
  () =>
    !!settledDocument.value?.currency &&
    settledDocument.value.currency !== baseCurrency.value,
);

//: Positive when the account was charged more than the bill owes, rounded in the
//: ledger's currency the way the receipt against a customer invoice is (Q-08):
//: `Math.round(x * 100) / 100` assumed two decimals, which a ledger kept in JPY
//: or KWD does not have.
const exchangeDifference = computed(() =>
  roundMoney(
    (Number(payment.settlement_amount) || 0) - (Number(payment.amount) || 0),
    baseCurrency.value,
  ),
);

const fetchBankAccounts = async () => {
  try {
    const response = await accountService.getAccounts({
      per_page: PICKER_PAGE_SIZE,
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

const fetchVendors = async () => {
  try {
    const response = await vendorService.getVendors({
      per_page: PICKER_PAGE_SIZE,
    });
    vendors.value = response.data.vendors;
  } catch (error) {
    console.error("Failed to fetch vendors:", error);
  }
};

//: The ledger's currency is only needed while nothing names a bill.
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

const fetchVendorBills = async () => {
  vendorBills.value = [];
  if (!payment.vendor_id) return;

  try {
    // A bill can only be paid once it is approved, and only one that still owes
    // something has anything left to settle — the shared lookup knows both rules.
    const bills = await documentsOf("vendor", payment.vendor_id);
    vendorBills.value = openDocuments(bills, "vendor");
  } catch (error) {
    console.error("Failed to fetch the vendor's bills:", error);
  }
};

//: A payment cannot settle a bill of another vendor, so the choice is dropped
//: when the vendor changes.
const onVendorChange = async () => {
  payment.bill_id = null;
  await fetchVendorBills();
};

// Picking a bill fills the amounts in from its balance, the same way opening the
// dialog for that bill would: the payment clears the liability, and the two
// amounts only differ once the statement says what actually left the account.
watch(
  () => payment.bill_id,
  (billId) => {
    const bill = vendorBills.value.find((entry) => entry.id === billId);
    if (!bill) return;
    payment.amount = bill.balance;
    payment.settlement_amount = bill.balance;
  },
);

watch(
  () => props.isOpen,
  (newVal) => {
    if (!newVal) return;

    formError.value = "";
    payment.date = new Date().toISOString().split("T")[0];

    if (props.bill) {
      payment.amount = props.bill.balance;
      // Until the statement arrives the two amounts are the same, so a payment
      // recorded in a hurry books no exchange difference.
      payment.settlement_amount = props.bill.balance;
    } else {
      // Nothing is settled, so there is no balance to default the amount to.
      payment.amount = 0;
      payment.settlement_amount = 0;
      payment.vendor_id = "";
      payment.bill_id = null;
      vendorBills.value = [];
      fetchVendors();
      fetchLedgerCurrency();
    }

    fetchBankAccounts();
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
      // In unapplied mode the money is recorded against the vendor and settles no
      // bill: it is a prepayment until it is applied to one.
      bill_id: props.bill ? props.bill.id : payment.bill_id || null,
      vendor_id: props.bill ? props.bill.vendor_id : payment.vendor_id,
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
