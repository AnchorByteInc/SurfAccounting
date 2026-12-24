<template>
  <div class="space-y-6">
    <Teleport to="#navbar-title">
      <StatusPill
        :status="invoice.status"
        :status-classes="invoiceStatusClasses"
      />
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

    <!-- A posted invoice is frozen: its amounts are already in the ledger, so the
         API refuses a rewrite. Saying so up front is kinder than letting the
         user fill the form in and be refused on save. -->
    <div v-if="!isInvoiceEditable" class="card text-sm text-muted">
      This invoice is {{ invoice.status }} and can no longer be edited.
      <template v-if="isVoidable">
        Void it and enter a corrected invoice instead.
      </template>
    </div>

    <!-- The customer's ceiling, said before the posting is attempted rather than
         after it is refused (M-16). Only while the document is still a draft: once
         it is posted the limit has either been applied or knowingly exceeded. -->
    <CreditLimitNotice
      v-if="isInvoiceEditable"
      :check="creditLimit"
      kind="invoice"
      :currency="baseCurrency"
    />

    <form @submit.prevent="saveInvoice">
      <!-- `fieldset[disabled]` switches off every control below it at once, so
           the lines cannot be edited either. -->
      <fieldset
        :disabled="!isInvoiceEditable"
        class="space-y-6 m-0 min-w-0 border-0 p-0"
      >
        <!-- Main Invoice Details -->
        <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
          <div class="space-y-4">
            <div class="form-group">
              <label class="form-label">Customer *</label>
              <select
                v-model="invoice.customer_id"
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
              <label class="form-label"
                >Invoice Number (Auto-generated if empty)</label
              >
              <input
                v-model="invoice.invoice_number"
                type="text"
                class="form-input"
                placeholder="e.g. INV-0001"
              />
            </div>
            <CurrencyFields
              v-model:currency="invoice.currency"
              v-model:exchange-rate="invoice.exchange_rate"
              v-model:rate-source="invoice.rate_source"
              v-model:rate-date="invoice.rate_date"
              :base-currency="baseCurrency"
              hint="The currency the customer is invoiced in. Amounts below are entered in it."
            />
          </div>
          <div class="space-y-4">
            <div class="form-group">
              <label class="form-label">Issue Date *</label>
              <DateInput v-model="invoice.issue_date" required />
            </div>
            <div class="form-group">
              <label class="form-label">Due Date *</label>
              <DateInput
                v-model="invoice.due_date"
                required
                :min="invoice.issue_date"
              />
            </div>
          </div>
          <div class="form-group md:col-span-2">
            <label class="form-label">Notes</label>
            <textarea
              v-model="invoice.notes"
              rows="3"
              class="form-input"
              placeholder="Optional notes to print on the invoice (e.g. payment terms, thank-you message)"
            ></textarea>
          </div>
        </div>

        <!-- Invoice Lines -->
        <div class="card p-0 overflow-hidden">
          <div class="px-6 py-4 border-b border-divider">
            <h3 class="text-lg font-bold text-on-surface">Invoice Lines</h3>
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
                  <th class="w-32">Price</th>
                  <th class="w-48">Taxes</th>
                  <th class="text-right w-32">Total</th>
                  <th class="w-16"></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(line, index) in invoice.lines" :key="index">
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
                        v-for="a in revenueAccounts"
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
                      v-model.number="line.unit_price"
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
                    {{ formatMoney(lineTotal(line), invoice.currency) }}
                  </td>
                  <td class="p-2 text-center">
                    <button
                      type="button"
                      @click="removeLine(index)"
                      class="p-2 hover:bg-primary/8 rounded-full text-error"
                      :disabled="invoice.lines.length === 1"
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
                formatMoney(totals.subtotal, invoice.currency)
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
                  formatMoney(amount, invoice.currency)
                }}</span>
              </div>
            </template>
            <div v-else class="flex justify-between text-sm">
              <span class="text-muted">Tax</span>
              <span class="font-bold text-on-surface">{{
                formatMoney(totals.tax, invoice.currency)
              }}</span>
            </div>
            <div
              class="flex justify-between text-lg font-bold border-t border-divider pt-3 text-on-surface"
            >
              <span>Total</span>
              <span>{{ formatMoney(totals.total, invoice.currency) }}</span>
            </div>
            <!-- A foreign invoice is posted in the ledger's currency, so show what
                 the ledger will carry next to what the customer was invoiced.
                 Each line and each tax on it is converted and rounded in the
                 ledger's currency before being summed — the same order the API
                 uses — so the two figures reconcile to the cent. -->
            <template v-if="isForeign">
              <div
                class="flex justify-between text-sm border-t border-divider pt-3"
              >
                <span class="text-muted">In {{ baseCurrency }}</span>
                <span class="font-bold text-on-surface">{{
                  hasExchangeRate
                    ? formatMoney(totals.posted, baseCurrency)
                    : "—"
                }}</span>
              </div>
              <p v-if="!hasExchangeRate" class="text-xs text-error text-right">
                Enter an exchange rate to see the posted amount. The invoice can
                still be saved as a draft; the API refuses to post it until a
                rate is entered.
              </p>
            </template>
            <p v-if="isZeroValue" class="text-xs text-muted">
              Nothing to bill: approve it for documentation only (no General
              Ledger entry), then send it and mark it as paid to complete it.
            </p>
          </div>
        </div>
      </fieldset>
    </form>

    <!-- Outside the form: a posted invoice turns the fieldset off, and filing a
         receipt against one is exactly what still has to be possible. -->
    <AttachmentPanel kind="invoice" :document-id="invoice.id" />

    <PaymentModal
      :is-open="isPaymentModalOpen"
      :invoice="invoice"
      @close="isPaymentModalOpen = false"
      @saved="fetchInvoice"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import invoiceService from "../../services/invoiceService";
import itemService from "../../services/itemService";
import customerService from "../../services/customerService";
import accountService from "../../services/accountService";
import taxService from "../../services/taxService";
import settingsService from "../../services/settingsService";
import PaymentModal from "../../components/PaymentModal.vue";
import AttachmentPanel from "../../components/AttachmentPanel.vue";
import CreditLimitNotice from "../../components/CreditLimitNotice.vue";
import DateInput from "../../components/DateInput.vue";
import CurrencyFields from "../../components/CurrencyFields.vue";
import StatusPill from "../../components/StatusPill.vue";
import FormAlert from "../../components/FormAlert.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { useInvoiceNextAction } from "../../composables/useInvoiceNextAction";
import { invoiceStatusClasses } from "../../utils/statusStyles";
import { apiErrorMessage } from "../../utils/apiErrors";
import { DEFAULT_CURRENCY, formatMoney } from "../../utils/currencies";
import { creditLimitCheck } from "../../utils/creditLimit";
import { roundMoney } from "../../utils/money";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { printAction, saveCancelActions } from "../../utils/navActions";
import {
  canDelete,
  canVoid,
  isEditable,
  voidConfirmation,
} from "../../utils/documentWorkflow";

const route = useRoute();
const router = useRouter();

const isEdit = computed(() => !!route.params.id);
const isSubmitting = ref(false);
const customers = ref([]);
const revenueAccounts = ref([]);
const availableTaxes = ref([]);
const availableItems = ref([]);
const isPaymentModalOpen = ref(false);
//: Why the last save or lifecycle step was refused, shown in the banner at the
//: top of the form.
const saveError = ref("");
//: The currency the ledger is kept in; an invoice in any other needs a rate.
const baseCurrency = ref(DEFAULT_CURRENCY);

const invoice = reactive({
  customer_id: "",
  invoice_number: "",
  issue_date: new Date().toISOString().split("T")[0],
  due_date: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000)
    .toISOString()
    .split("T")[0],
  status: "draft",
  notes: "",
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
      unit_price: 0,
      tax_ids: [],
    },
  ],
});

// A rate only means anything on a foreign invoice: the API converts one in the
// ledger's currency at a factor of one.
const isForeign = computed(
  () => !!invoice.currency && invoice.currency !== baseCurrency.value,
);

// A foreign draft may be saved before the rate is known; posting it refuses
// until one is entered, so the totals section says which figure is provisional.
const hasExchangeRate = computed(() => Number(invoice.exchange_rate) > 0);

// One line's total, rounded in the invoice's own currency before it is taxed or
// summed. The API rounds each line the same way (`DocumentLineMixin`), so the
// figure on screen is the figure that is posted instead of one that differs by a
// cent of rounding.
const lineTotal = (line) =>
  roundMoney(
    (Number(line.quantity) || 0) * (Number(line.unit_price) || 0),
    invoice.currency,
  );

const totals = computed(() => {
  let subtotal = 0;
  let totalTax = 0;
  let taxBreakdown = {};
  //: What the ledger posts, in its own currency: each line and each tax on it
  //: converted and rounded before being summed, as `base_totals` does.
  let posted = 0;
  const rate =
    isForeign.value && hasExchangeRate.value
      ? Number(invoice.exchange_rate)
      : 1;

  invoice.lines.forEach((line) => {
    // Rounded per line, then summed — never the other way round: taxing an
    // unrounded subtotal is what made the SPA and the ledger disagree.
    const lineSubtotal = lineTotal(line);
    subtotal += lineSubtotal;
    posted += roundMoney(lineSubtotal * rate, baseCurrency.value);

    if (line.tax_ids && line.tax_ids.length > 0) {
      line.tax_ids.forEach((taxId) => {
        const tax = availableTaxes.value.find((t) => t.id === taxId);
        if (tax) {
          const taxAmount = roundMoney(
            lineSubtotal * Number(tax.rate),
            invoice.currency,
          );
          totalTax += taxAmount;
          posted += roundMoney(taxAmount * rate, baseCurrency.value);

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
    posted,
  };
});

// A zero-value invoice is issued for documentation purposes only: it owes
// nothing, so approving it creates no general ledger entry.
const isZeroValue = computed(() => totals.value.total === 0);

// The customer the invoice is being written for, taken from the list the picker
// was filled from and falling back to the record the API nests in the invoice.
const selectedCustomer = computed(
  () =>
    customers.value.find((customer) => customer.id === invoice.customer_id) ||
    invoice.customer ||
    null,
);

// Whether posting this invoice would take the customer past their credit limit
// (M-16). Compared in the ledger's currency, because that is the currency the
// limit is stated in — a foreign invoice's `posted` total is what the customer
// will actually owe.
const creditLimit = computed(() =>
  creditLimitCheck(
    selectedCustomer.value,
    totals.value.posted,
    baseCurrency.value,
  ),
);

// A posted invoice is frozen: its amounts are already in the ledger, so the API
// refuses a rewrite and the form turns read-only (see utils/documentWorkflow).
const isInvoiceEditable = computed(() => isEditable(invoice));

// Voiding is the way out of a posted invoice; only a draft can still be deleted.
const isVoidable = computed(() => canVoid(invoice));
const isDeletable = computed(() => canDelete(invoice));

// The one step the invoice has left — approve it, send it, pay it, mark it paid —
// and the request that takes it. It leads the bar once the invoice is posted, and
// waits in the overflow menu while the draft is being edited.
const invoiceAction = useInvoiceNextAction(() => invoice, {
  onPay: () => (isPaymentModalOpen.value = true),
  onUpdated: () => fetchInvoice(),
  // A refusal the form can show in its banner is not thrown at the user as a
  // browser dialog.
  onError: (message) => (saveError.value = message),
});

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

// The ledger's own currency decides whether the invoice needs a rate at all, and
// is what a customer with no currency of its own is invoiced in.
const fetchSettings = async () => {
  try {
    const response = await settingsService.getSettingsList();
    const settings = response.data.settings?.[0];
    if (settings?.default_currency) {
      baseCurrency.value = settings.default_currency;
      if (!isEdit.value) invoice.currency = settings.default_currency;
    }
  } catch (error) {
    console.error("Failed to fetch settings:", error);
  }
};

// An invoice is normally in the currency its customer is invoiced in, so picking
// a customer fills it in. Changing it afterwards is still allowed — a customer
// can be quoted in another currency.
const onCustomerChange = () => {
  const customer = customers.value.find((c) => c.id === invoice.customer_id);
  invoice.currency = customer?.currency || baseCurrency.value;
};

// Moving to the ledger's own currency fixes the rate at one, and moving away from
// it clears the one that came from there, which would otherwise be a wrong guess.
watch(
  () => invoice.currency,
  (currency, previous) => {
    if (currency === baseCurrency.value) {
      invoice.exchange_rate = 1;
    } else if (previous === baseCurrency.value) {
      invoice.exchange_rate = null;
    }
  },
);

const fetchAccounts = async () => {
  try {
    const response = await accountService.getAccounts({
      per_page: PICKER_PAGE_SIZE,
      type: "revenue",
    });
    revenueAccounts.value = response.data.accounts;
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
      sellable: true,
    });
    availableItems.value = response.data.items;
  } catch (error) {
    console.error("Failed to fetch items:", error);
  }
};

const fetchInvoice = async () => {
  if (!isEdit.value) return;
  try {
    const response = await invoiceService.getInvoice(route.params.id);
    // Map taxes to tax_ids
    if (response.data.lines) {
      response.data.lines.forEach((line) => {
        line.tax_ids = line.taxes ? line.taxes.map((t) => t.id) : [];
      });
    }
    Object.assign(invoice, response.data);
    // The API reports the ledger's currency next to the invoice's own; trust it
    // over the settings row, which may have been changed since.
    if (response.data.base_currency) {
      baseCurrency.value = response.data.base_currency;
    }
  } catch (error) {
    console.error("Failed to fetch invoice:", error);
    alert("Failed to load invoice.");
    router.push("/invoices");
  }
};

const onItemChange = (line) => {
  if (!line.item_id) return;
  const item = availableItems.value.find((i) => i.id === line.item_id);
  if (item) {
    line.description = item.description || item.name;
    // The item's price is copied into the line's amount field, not computed from
    // it: the field holds a number for the input to edit, and the line's total is
    // rounded in the invoice's currency when it is worked out (Q-08).
    // eslint-disable-next-line no-restricted-syntax
    line.unit_price = Number(item.price);
    if (item.income_account_id) {
      line.account_id = item.income_account_id;
    }
    // Always resync taxes with the newly selected item, so taxes from a
    // previously selected item do not linger on the line.
    line.tax_ids = item.sales_taxes ? item.sales_taxes.map((t) => t.id) : [];
  }
};

const addLine = () => {
  invoice.lines.push({
    item_id: null,
    description: "",
    account_id:
      revenueAccounts.value.length > 0 ? revenueAccounts.value[0].id : "",
    quantity: 1,
    unit_price: 0,
    tax_ids: [],
  });
};

const removeLine = (index) => {
  invoice.lines.splice(index, 1);
};

const voidInvoiceAction = async () => {
  if (!isEdit.value) return;
  if (!confirm(voidConfirmation("invoice", invoice.invoice_number))) return;

  isSubmitting.value = true;
  saveError.value = "";
  try {
    await invoiceService.voidInvoice(route.params.id);
    await fetchInvoice();
  } catch (error) {
    console.error("Failed to void invoice:", error);
    saveError.value = apiErrorMessage(error, "Failed to void invoice.");
  } finally {
    isSubmitting.value = false;
  }
};

const confirmDelete = async () => {
  if (!isEdit.value) return;
  if (
    !confirm(
      `Are you sure you want to delete invoice "${invoice.invoice_number}"?`,
    )
  )
    return;

  isSubmitting.value = true;
  saveError.value = "";
  try {
    await invoiceService.deleteInvoice(route.params.id);
    router.push("/invoices");
  } catch (error) {
    console.error("Failed to delete invoice:", error);
    saveError.value = apiErrorMessage(error, "Failed to delete invoice.");
  } finally {
    isSubmitting.value = false;
  }
};

// The rate box holds whatever was typed; an invoice in the ledger's own currency
// has no rate of its own, and an empty box means "not known yet" rather than
// zero. A blank rate date is `null`, which lets the API date the rate on the
// invoice's issue date.
const invoicePayload = () => ({
  ...invoice,
  exchange_rate:
    isForeign.value && Number(invoice.exchange_rate) > 0
      ? invoice.exchange_rate
      : null,
  rate_date: invoice.rate_date || null,
});

const saveInvoice = async () => {
  // The navbar action is disabled while saving; the form's own submit button is
  // not, so guard against a double submit either way.
  if (isSubmitting.value) return;

  // A posted invoice is fixed: the API refuses the update, so do not even send
  // it (the form is read-only, this only guards a stray submit).
  if (!isInvoiceEditable.value) return;

  saveError.value = "";

  // 10.1.4 Frontend form validation
  if (invoice.due_date < invoice.issue_date) {
    saveError.value = "The due date cannot be before the issue date.";
    return;
  }

  if (invoice.lines.some((line) => line.quantity <= 0)) {
    saveError.value =
      "Every line needs a quantity greater than zero. Correct it or remove the line.";
    return;
  }

  if (invoice.lines.some((line) => line.unit_price < 0)) {
    saveError.value =
      "A unit price cannot be negative. Correct it or remove the line.";
    return;
  }

  isSubmitting.value = true;
  try {
    if (isEdit.value) {
      await invoiceService.updateInvoice(route.params.id, invoicePayload());
    } else {
      await invoiceService.createInvoice(invoicePayload());
    }
    router.push("/invoices");
  } catch (error) {
    console.error("Failed to save invoice:", error);
    saveError.value = apiErrorMessage(
      error,
      "Failed to save invoice. Please check all fields.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

// The bar while the invoice is a draft: Save leads and Cancel leaves, both with
// their word. The approval the draft is waiting for is a real choice, but not the
// one this screen is for while it is being edited, so it waits behind the menu
// with the print and the delete.
//
// A posted invoice is read-only: the step it can still take (send, pay, mark paid)
// leads instead, and voiding waits behind the menu.
const navActions = computed(() => {
  const actions = [];
  const next = invoiceAction.action.value;
  const nextConfig = invoiceAction.config.value;

  if (isInvoiceEditable.value) {
    actions.push(
      ...saveCancelActions({
        onSave: saveInvoice,
        onCancel: () => router.push("/invoices"),
        busy: isSubmitting.value,
      }),
    );

    if (isEdit.value) {
      actions.push(printAction(`/invoices/${invoice.id}/print`));
    }

    if (next) {
      actions.push({
        key: next,
        label: nextConfig.label,
        title: nextConfig.title,
        icon: nextConfig.icon,
        tone: nextConfig.tone,
        menuOnly: true,
        disabled: isSubmitting.value || invoiceAction.isSubmitting.value,
        onClick: invoiceAction.run,
      });
    }

    if (isDeletable.value) {
      actions.push({
        key: "delete",
        label: "Delete Invoice",
        icon: "delete",
        tone: "error",
        menuOnly: true,
        onClick: confirmDelete,
      });
    }

    return actions;
  }

  if (next) {
    actions.push({
      key: next,
      label: nextConfig.label,
      title: nextConfig.title,
      icon: nextConfig.icon,
      tone: nextConfig.tone,
      primary: true,
      disabled: invoiceAction.isSubmitting.value,
      onClick: invoiceAction.run,
    });
  }

  if (isEdit.value) {
    actions.push(printAction(`/invoices/${invoice.id}/print`));
  }

  // Voiding keeps the invoice and reverses its entry; deleting is only possible
  // while it is still a draft, which is the branch above.
  if (isVoidable.value) {
    actions.push({
      key: "void",
      label: "Void Invoice",
      icon: "block",
      tone: "error",
      menuOnly: true,
      onClick: voidInvoiceAction,
    });
  }

  return actions;
});

onMounted(async () => {
  await Promise.all([
    fetchSettings(),
    fetchCustomers(),
    fetchAccounts(),
    fetchTaxes(),
    fetchItems(),
  ]);

  if (isEdit.value) {
    await fetchInvoice();
  } else if (revenueAccounts.value.length > 0) {
    invoice.lines[0].account_id = revenueAccounts.value[0].id;
  }
});
</script>
