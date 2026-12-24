<template>
  <div class="space-y-6">
    <Teleport to="#navbar-title">
      <StatusPill :status="bill.status" :status-classes="billStatusClasses" />
    </Teleport>

    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!--
      Why the last save or lifecycle step was refused. The banner sits at the top
      rather than under the form — the Save button is in the action bar, so a
      message appended after the last field is one nobody sees — and it scrolls
      itself into view when it appears.
    -->
    <FormAlert :message="saveError" @dismiss="saveError = ''" />

    <!-- A posted bill is frozen: its amounts are already in the ledger, so the
         API refuses a rewrite. Saying so up front is kinder than letting the
         user fill the form in and be refused on save. -->
    <div v-if="!isBillEditable" class="card text-sm text-muted">
      This bill is {{ bill.status }} and can no longer be edited.
      <template v-if="isVoidable">
        Void it and enter a corrected bill instead.
      </template>
    </div>

    <!-- The vendor's ceiling, said before the approval is attempted rather than
         after it is refused (M-16). Only while the bill is still a draft: once it
         is approved the limit has either been applied or knowingly exceeded. -->
    <CreditLimitNotice
      v-if="isBillEditable"
      :check="creditLimit"
      kind="bill"
      :currency="baseCurrency"
    />

    <form @submit.prevent="saveBill">
      <!-- `fieldset[disabled]` switches off every control below it at once, so
           the lines cannot be edited either. -->
      <fieldset
        :disabled="!isBillEditable"
        class="space-y-6 m-0 min-w-0 border-0 p-0"
      >
        <!-- Main Bill Details -->
        <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
          <div class="space-y-4">
            <div class="form-group">
              <label class="form-label">Vendor *</label>
              <select
                v-model="bill.vendor_id"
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
              <label class="form-label">Bill Number *</label>
              <input
                v-model="bill.bill_number"
                type="text"
                required
                class="form-input"
                placeholder="BILL-0001"
              />
            </div>
            <CurrencyFields
              v-model:currency="bill.currency"
              v-model:exchange-rate="bill.exchange_rate"
              v-model:rate-source="bill.rate_source"
              v-model:rate-date="bill.rate_date"
              :base-currency="baseCurrency"
              hint="The currency the vendor billed in. Amounts below are entered in it."
            />
          </div>
          <div class="space-y-4">
            <div class="form-group">
              <label class="form-label">Issue Date *</label>
              <DateInput v-model="bill.issue_date" required />
            </div>
            <div class="form-group">
              <label class="form-label">Due Date *</label>
              <DateInput
                v-model="bill.due_date"
                required
                :min="bill.issue_date"
              />
            </div>
          </div>
        </div>

        <!-- Bill Lines -->
        <div class="card p-0 overflow-hidden">
          <div class="px-6 py-4 border-b border-divider">
            <h3 class="text-lg font-bold text-on-surface">Bill Lines</h3>
          </div>
          <!-- The lines table is wider than a phone; it scrolls on its own so the
             card's rounded corners do not clip the last column. -->
          <div class="table-scroll">
            <table class="standard-table">
              <thead>
                <tr>
                  <th class="w-48">Product/Service</th>
                  <th>Description</th>
                  <th>Account</th>
                  <th class="w-24">Qty</th>
                  <th class="w-32">Unit Cost</th>
                  <th class="w-48">Taxes</th>
                  <th class="text-right w-32">Total</th>
                  <th class="w-16"></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(line, index) in bill.lines" :key="index">
                  <td class="p-2">
                    <select
                      v-model="line.item_id"
                      @change="onItemChange(line)"
                      class="form-select rounded-[10px]"
                    >
                      <option :value="null">-- Select --</option>
                      <option
                        v-for="item in availableItems"
                        :key="item.id"
                        :value="item.id"
                      >
                        {{ item.name }}
                      </option>
                    </select>
                  </td>
                  <td class="p-2">
                    <input
                      v-model="line.description"
                      type="text"
                      required
                      class="form-input rounded-[10px]"
                    />
                  </td>
                  <td class="p-2">
                    <select
                      v-model="line.account_id"
                      required
                      class="form-select rounded-[10px]"
                    >
                      <option
                        v-for="a in expenseAccounts"
                        :key="a.id"
                        :value="a.id"
                      >
                        {{ a.code }} - {{ a.name }}
                      </option>
                    </select>
                  </td>
                  <td class="p-2">
                    <input
                      v-model.number="line.quantity"
                      type="number"
                      step="0.01"
                      min="0.01"
                      required
                      class="form-input rounded-[10px]"
                    />
                  </td>
                  <td class="p-2">
                    <input
                      v-model.number="line.unit_cost"
                      type="number"
                      step="0.01"
                      min="0"
                      required
                      class="form-input rounded-[10px]"
                    />
                  </td>
                  <td class="p-2">
                    <div class="flex flex-wrap gap-x-3 gap-y-1">
                      <label
                        v-for="tax in availableTaxes"
                        :key="tax.id"
                        class="inline-flex items-center text-xs cursor-pointer hover:bg-primary/8 p-1 rounded"
                      >
                        <input
                          type="checkbox"
                          :value="tax.id"
                          v-model="line.tax_ids"
                          class="w-3 h-3 rounded text-primary focus:ring-primary mr-1"
                        />
                        {{ tax.name }}
                      </label>
                    </div>
                    <div
                      v-if="availableTaxes.length === 0"
                      class="text-xs text-muted italic"
                    >
                      No taxes defined
                    </div>
                  </td>
                  <td class="px-6 py-2 text-right font-bold text-on-surface">
                    {{
                      formatMoney(
                        line.quantity * line.unit_cost || 0,
                        bill.currency,
                      )
                    }}
                  </td>
                  <td class="p-2 text-center">
                    <button
                      type="button"
                      @click="removeLine(index)"
                      class="p-2 hover:bg-primary/8 rounded-full text-error"
                      :disabled="bill.lines.length === 1"
                      title="Remove"
                    >
                      <span class="material-icons">delete</span>
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="p-6 border-t border-divider">
            <button
              type="button"
              @click="addLine"
              class="h-[40px] px-4 rounded-full text-sm text-primary font-bold hover:bg-primary/8 flex items-center gap-1"
            >
              <span class="material-icons text-[18px]">add</span>
              Add Line Item
            </button>
          </div>
        </div>

        <!-- Totals -->
        <div class="flex justify-end px-6">
          <div class="w-full md:w-64 space-y-3">
            <div class="flex justify-between text-sm">
              <span class="text-muted">Subtotal</span>
              <span class="font-bold text-on-surface">{{
                formatMoney(totals.subtotal, bill.currency)
              }}</span>
            </div>
            <template v-if="Object.keys(totals.taxBreakdown).length > 1">
              <div
                v-for="(amount, name) in totals.taxBreakdown"
                :key="name"
                class="flex justify-between text-sm"
              >
                <span class="text-muted">{{ name }}</span>
                <span class="font-bold text-on-surface">{{
                  formatMoney(amount, bill.currency)
                }}</span>
              </div>
            </template>
            <div v-else class="flex justify-between text-sm">
              <span class="text-muted">Tax</span>
              <span class="font-bold text-on-surface">{{
                formatMoney(totals.tax, bill.currency)
              }}</span>
            </div>
            <div
              class="flex justify-between text-lg font-bold border-t border-divider pt-3 text-on-surface"
            >
              <span>Total</span>
              <span>{{ formatMoney(totals.total, bill.currency) }}</span>
            </div>
            <!-- A foreign bill is posted in the ledger's currency, so show what
               will actually be debited next to what the vendor asked for. -->
            <template v-if="isForeign">
              <div
                class="flex justify-between text-sm border-t border-divider pt-3"
              >
                <span class="text-muted">In {{ baseCurrency }}</span>
                <span class="font-bold text-on-surface">{{
                  formatMoney(convertedTotal, baseCurrency)
                }}</span>
              </div>
              <p v-if="!hasExchangeRate" class="text-xs text-error text-right">
                Enter an exchange rate to see the posted amount.
              </p>
            </template>
          </div>
        </div>
      </fieldset>
    </form>

    <!-- Outside the form: a posted bill turns the fieldset off, and filing the
         vendor's paperwork against one is exactly what still has to be possible. -->
    <AttachmentPanel kind="bill" :document-id="bill.id" />

    <VendorPaymentModal
      :is-open="isPaymentModalOpen"
      :bill="bill"
      @close="isPaymentModalOpen = false"
      @saved="handlePaymentSaved"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import billService from "../../services/billService";
import VendorPaymentModal from "../../components/VendorPaymentModal.vue";
import AttachmentPanel from "../../components/AttachmentPanel.vue";
import CreditLimitNotice from "../../components/CreditLimitNotice.vue";
import DateInput from "../../components/DateInput.vue";
import CurrencyFields from "../../components/CurrencyFields.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import StatusPill from "../../components/StatusPill.vue";
import FormAlert from "../../components/FormAlert.vue";
import itemService from "../../services/itemService";
import vendorService from "../../services/vendorService";
import accountService from "../../services/accountService";
import taxService from "../../services/taxService";
import settingsService from "../../services/settingsService";
import { DEFAULT_CURRENCY, formatMoney } from "../../utils/currencies";
import { creditLimitCheck, creditLimitRefusal } from "../../utils/creditLimit";
import { roundMoney } from "../../utils/money";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { billStatusClasses } from "../../utils/statusStyles";
import { apiErrorMessage } from "../../utils/apiErrors";
import { printAction, saveCancelActions } from "../../utils/navActions";
import { useAuthStore } from "../../stores/auth";
import {
  canVoid,
  isEditable,
  voidConfirmation,
} from "../../utils/documentWorkflow";

const route = useRoute();
const router = useRouter();
const authStore = useAuthStore();

const isEdit = computed(() => !!route.params.id);
const isPaymentModalOpen = ref(false);
const isSubmitting = ref(false);
//: Why the last save or lifecycle step was refused, shown in the banner at the
//: top of the form.
const saveError = ref("");
const vendors = ref([]);
const expenseAccounts = ref([]);
const availableTaxes = ref([]);
const availableItems = ref([]);
//: The currency the ledger is kept in; a bill in any other currency needs a rate.
const baseCurrency = ref(DEFAULT_CURRENCY);

const bill = reactive({
  vendor_id: "",
  bill_number: "",
  issue_date: new Date().toISOString().split("T")[0],
  due_date: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000)
    .toISOString()
    .split("T")[0],
  status: "draft",
  currency: DEFAULT_CURRENCY,
  exchange_rate: null,
  rate_source: "manual",
  rate_date: "",
  lines: [
    {
      item_id: null,
      description: "",
      account_id: "",
      quantity: 1,
      unit_cost: 0,
      tax_ids: [],
    },
  ],
});

const isForeign = computed(
  () => !!bill.currency && bill.currency !== baseCurrency.value,
);

// A posted bill is frozen: its amounts are already in the ledger, so the API
// refuses a rewrite and the form turns read-only (see utils/documentWorkflow).
const isBillEditable = computed(() => isEditable(bill));

// Voiding is the way out of a posted bill: it keeps the bill and reverses its
// entry, and the API refuses it while payments are still recorded against it.
const isVoidable = computed(() => canVoid(bill));

const hasExchangeRate = computed(() => Number(bill.exchange_rate) > 0);

const totals = computed(() => {
  let subtotal = 0;
  let totalTax = 0;
  let taxBreakdown = {};

  bill.lines.forEach((line) => {
    // Rounded per line in the bill's own currency, then summed — the same order
    // the API rounds in, so the total on screen is the total it posts (Q-08).
    const lineSubtotal = roundMoney(
      (Number(line.quantity) || 0) * (Number(line.unit_cost) || 0),
      bill.currency,
    );
    subtotal += lineSubtotal;

    if (line.tax_ids && line.tax_ids.length > 0) {
      line.tax_ids.forEach((taxId) => {
        const tax = availableTaxes.value.find((t) => t.id === taxId);
        if (tax) {
          const taxAmount = roundMoney(
            lineSubtotal * Number(tax.rate),
            bill.currency,
          );
          totalTax += taxAmount;

          if (taxBreakdown[tax.name]) {
            taxBreakdown[tax.name] += taxAmount;
          } else {
            taxBreakdown[tax.name] = taxAmount;
          }
        }
      });
    }
  });

  return {
    subtotal,
    tax: totalTax,
    taxBreakdown,
    total: subtotal + totalTax,
  };
});

// What the ledger will actually be debited: the bill's own total converted at
// the rate it carries.
const convertedTotal = computed(
  () =>
    totals.value.total *
    (hasExchangeRate.value ? Number(bill.exchange_rate) : 1),
);

// The vendor this bill is being entered for, from the list the picker was filled
// from — the API does not nest the vendor in a bill the way it nests a customer
// in an invoice.
const selectedVendor = computed(
  () => vendors.value.find((vendor) => vendor.id === bill.vendor_id) || null,
);

// Whether approving this bill would take what we owe the vendor past their credit
// limit (M-16). Compared in the ledger's currency, which is what the limit and
// the vendor's balance are stated in.
const creditLimit = computed(() =>
  creditLimitCheck(
    selectedVendor.value,
    convertedTotal.value,
    baseCurrency.value,
  ),
);

const fetchSettings = async () => {
  try {
    const response = await settingsService.getSettingsList();
    const settings = response.data.settings?.[0];
    if (settings?.default_currency) {
      baseCurrency.value = settings.default_currency;
      if (!isEdit.value) bill.currency = settings.default_currency;
    }
  } catch (error) {
    console.error("Failed to fetch settings:", error);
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

// A bill is normally in the currency its vendor bills in, so picking a vendor
// fills the currency in. Changing it afterwards is still allowed — a vendor can
// quote in another currency.
const onVendorChange = () => {
  const vendor = vendors.value.find((v) => v.id === bill.vendor_id);
  if (vendor?.currency) bill.currency = vendor.currency;
};

// The rate only applies to a foreign bill, and the ledger always converts a bill
// in its own currency at one. Moving to a foreign currency clears any rate that
// came from the ledger's own, which would otherwise be a wrong guess of one.
watch(
  () => bill.currency,
  (currency, previous) => {
    if (currency === baseCurrency.value) {
      bill.exchange_rate = 1;
    } else if (previous === baseCurrency.value) {
      bill.exchange_rate = null;
    }
  },
);

const fetchAccounts = async () => {
  try {
    // Usually expense or asset accounts are used for bills
    const response = await accountService.getAccounts({
      per_page: PICKER_PAGE_SIZE,
    });
    // For simplicity, we filter in the frontend if the API doesn't support it well,
    // or just show all accounts if appropriate.
    // Based on the invoice example, it uses 'revenue'. For bills, 'expense' is better.
    expenseAccounts.value = response.data.accounts.filter((a) =>
      ["expense", "expenses", "cost of goods sold", "asset"].includes(
        a.type.toLowerCase(),
      ),
    );
    // If no filtered accounts, just use all
    if (expenseAccounts.value.length === 0) {
      expenseAccounts.value = response.data.accounts;
    }
  } catch (error) {
    console.error("Failed to fetch accounts:", error);
  }
};

const fetchTaxes = async () => {
  try {
    const response = await taxService.getTaxes({
      per_page: PICKER_PAGE_SIZE,
      is_active: true,
    });
    availableTaxes.value = response.data.taxes;
  } catch (error) {
    console.error("Failed to fetch taxes:", error);
  }
};

const fetchItems = async () => {
  try {
    const response = await itemService.getItems({
      per_page: PICKER_PAGE_SIZE,
      purchaseable: true,
    });
    availableItems.value = response.data.items;
  } catch (error) {
    console.error("Failed to fetch items:", error);
  }
};

const handlePaymentSaved = () => {
  fetchBill();
  isPaymentModalOpen.value = false;
};

//: A foreign bill cannot be posted until its rate is known.
const canApprove = computed(() => !isForeign.value || hasExchangeRate.value);

// The rate box holds whatever was typed; a bill in the ledger's own currency has
// no rate of its own, and an empty box means "not known yet" rather than zero.
// `rate_date` follows the same rule: blank is `null`, which lets the API date the
// rate on the bill's issue date.
const billPayload = () => ({
  ...bill,
  exchange_rate:
    isForeign.value && hasExchangeRate.value ? bill.exchange_rate : null,
  rate_date: bill.rate_date || null,
});

const approveBill = async () => {
  // The navbar action is disabled while approving; this also covers a second
  // tap landing before the first request settles.
  if (!bill.id || isSubmitting.value) return;
  if (!canApprove.value) {
    saveError.value = `Enter the exchange rate from ${bill.currency} to ${baseCurrency.value} before approving this bill.`;
    return;
  }
  saveError.value = "";
  try {
    isSubmitting.value = true;
    await billService.updateBill(bill.id, billPayload());
    await billService.approveBill(bill.id);
    await fetchBill();
  } catch (error) {
    console.error("Failed to approve bill:", error);
    // The vendor's credit limit is the one refusal an administrator can decide to
    // exceed (M-16), so it is offered as a second, explicit step rather than
    // reported as a failure.
    if (!(await approvePastCreditLimit(error))) {
      saveError.value = apiErrorMessage(error, "Failed to approve bill.");
    }
  } finally {
    isSubmitting.value = false;
  }
};

/**
 * Ask an administrator whether to approve the bill past the vendor's credit
 * limit, and do it if they say yes.
 *
 * Returns whether the approval was retried, so the caller does not report the
 * original refusal as well.
 */
const approvePastCreditLimit = async (error) => {
  const refusal = creditLimitRefusal(error);
  if (!refusal || !authStore.isAdmin) return false;

  const proceed = confirm(
    `${refusal.message}\n\nApprove it anyway? This exceeds the credit limit the business set for this vendor.`,
  );
  // Declining is still an answer: the refusal has been read in the dialog, so it
  // is not repeated as a banner on top.
  if (!proceed) return true;

  try {
    await billService.approveBill(bill.id, { overrideCreditLimit: true });
    await fetchBill();
  } catch (retryError) {
    console.error("Failed to override the credit limit:", retryError);
    saveError.value = apiErrorMessage(retryError, "Failed to approve bill.");
  }
  return true;
};

const voidBillAction = async () => {
  if (!bill.id || isSubmitting.value) return;
  if (!confirm(voidConfirmation("bill", bill.bill_number))) return;

  try {
    isSubmitting.value = true;
    saveError.value = "";
    await billService.voidBill(bill.id);
    await fetchBill();
  } catch (error) {
    // The API refuses a bill that still has payments recorded against it, and
    // its message says so — repeat that instead of a generic failure.
    console.error("Failed to void bill:", error);
    saveError.value = apiErrorMessage(error, "Failed to void bill.");
  } finally {
    isSubmitting.value = false;
  }
};

const fetchBill = async () => {
  if (!isEdit.value) return;
  try {
    const response = await billService.getBill(route.params.id);
    // Map taxes to tax_ids
    if (response.data.lines) {
      response.data.lines.forEach((line) => {
        line.tax_ids = line.taxes ? line.taxes.map((t) => t.id) : [];
      });
    }
    Object.assign(bill, response.data);
  } catch (error) {
    console.error("Failed to fetch bill:", error);
    alert("Failed to load bill.");
    router.push("/bills");
  }
};

const onItemChange = (line) => {
  if (!line.item_id) return;
  const item = availableItems.value.find((i) => i.id === line.item_id);
  if (item) {
    line.description = item.description || item.name;
    // The item's price is copied into the line's amount field, not computed from
    // it: the field holds a number for the input to edit, and the line's total is
    // rounded in the bill's currency when it is worked out (Q-08).
    // eslint-disable-next-line no-restricted-syntax
    line.unit_cost = Number(item.price);
    if (item.expense_account_id) {
      line.account_id = item.expense_account_id;
    }
  }
};

const addLine = () => {
  bill.lines.push({
    item_id: null,
    description: "",
    account_id:
      expenseAccounts.value.length > 0 ? expenseAccounts.value[0].id : "",
    quantity: 1,
    unit_cost: 0,
    tax_ids: [],
  });
};

const removeLine = (index) => {
  bill.lines.splice(index, 1);
};

const saveBill = async () => {
  // A posted bill is fixed: the API refuses the update, so do not even send it
  // (the form is read-only, this only guards a stray submit).
  if (!isBillEditable.value) return;

  saveError.value = "";

  // 10.1.4 Frontend form validation
  if (bill.due_date < bill.issue_date) {
    saveError.value = "The due date cannot be before the issue date.";
    return;
  }

  if (bill.lines.some((line) => line.quantity <= 0)) {
    saveError.value =
      "Every line needs a quantity greater than zero. Correct it or remove the line.";
    return;
  }

  if (bill.lines.some((line) => line.unit_cost < 0)) {
    saveError.value =
      "A unit cost cannot be negative. Correct it or remove the line.";
    return;
  }

  isSubmitting.value = true;
  try {
    if (isEdit.value) {
      await billService.updateBill(route.params.id, billPayload());
    } else {
      await billService.createBill(billPayload());
    }
    router.push("/bills");
  } catch (error) {
    console.error("Failed to save bill:", error);
    saveError.value = apiErrorMessage(
      error,
      "Failed to save bill. Please check all fields.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

// The bar while the bill is a draft: Save leads and Cancel leaves, both with their
// word. Approving is a real choice from a draft, but not the one this screen is for
// while it is being edited, so it waits behind the menu with the print.
//
// A posted bill is read-only: paying what is left on it leads, and voiding waits
// behind the menu. A bill that is still a draft is deleted from the list instead of
// voided, since nothing was posted for it.
const navActions = computed(() => {
  if (!bill.id) return [];

  const actions = [];

  if (isBillEditable.value) {
    actions.push(
      ...saveCancelActions({
        onSave: saveBill,
        onCancel: () => router.push("/bills"),
        busy: isSubmitting.value,
      }),
    );

    actions.push(printAction(`/bills/${bill.id}/print`));

    actions.push({
      key: "approve",
      label: "Approve",
      icon: "check_circle",
      menuOnly: true,
      disabled: isSubmitting.value || !canApprove.value,
      onClick: approveBill,
    });

    return actions;
  }

  const canPay =
    (bill.status === "approved" || bill.status === "overdue") &&
    Number(bill.balance) > 0;

  if (canPay) {
    actions.push({
      key: "pay",
      label: "Pay",
      icon: "payments",
      tone: "success",
      primary: true,
      onClick: () => (isPaymentModalOpen.value = true),
    });
  }

  actions.push(printAction(`/bills/${bill.id}/print`));

  if (isVoidable.value) {
    actions.push({
      key: "void",
      label: "Void Bill",
      icon: "block",
      tone: "error",
      menuOnly: true,
      onClick: voidBillAction,
    });
  }

  return actions;
});

onMounted(async () => {
  await Promise.all([
    fetchSettings(),
    fetchVendors(),
    fetchAccounts(),
    fetchTaxes(),
    fetchItems(),
  ]);

  if (isEdit.value) {
    await fetchBill();
  } else if (expenseAccounts.value.length > 0) {
    bill.lines[0].account_id = expenseAccounts.value[0].id;
  }
});
</script>
