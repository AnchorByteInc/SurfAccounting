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
              <div class="relative">
                <span
                  class="absolute left-4 top-1/2 -translate-y-1/2 text-on-surface/50"
                  >$</span
                >
                <input
                  v-model.number="payment.amount"
                  type="number"
                  step="0.01"
                  required
                  class="form-input pl-8"
                  :max="bill?.balance"
                />
              </div>
              <p class="mt-2 text-xs text-muted">
                Remaining Balance: ${{ Number(bill?.balance || 0).toFixed(2) }}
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
                placeholder="Check #, Transaction ID, etc."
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
      </form>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, watch } from "vue";
import billService from "../services/billService";
import accountService from "../services/accountService";
import DateInput from "./DateInput.vue";

const props = defineProps({
  isOpen: Boolean,
  bill: Object,
});

const emit = defineEmits(["close", "saved"]);

const isSubmitting = ref(false);
const bankAccounts = ref([]);

const payment = reactive({
  date: new Date().toISOString().split("T")[0],
  amount: 0,
  method: "Bank Transfer",
  account_id: "",
  reference: "",
});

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
      payment.date = new Date().toISOString().split("T")[0];
      fetchBankAccounts();
    }
  },
);

const close = () => {
  emit("close");
};

const submitPayment = async () => {
  isSubmitting.value = true;
  try {
    const paymentData = {
      ...payment,
      bill_id: props.bill.id,
      vendor_id: props.bill.vendor_id,
    };
    await billService.createVendorPayment(paymentData);
    emit("saved");
    close();
  } catch (error) {
    console.error("Failed to record payment:", error);
    alert("Failed to record payment.");
  } finally {
    isSubmitting.value = false;
  }
};
</script>
