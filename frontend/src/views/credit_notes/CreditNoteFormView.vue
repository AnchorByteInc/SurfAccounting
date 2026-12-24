<template>
  <div class="space-y-6">
    <Teleport to="#navbar-title">
      <StatusPill
        :status="creditNote.status"
        :status-classes="creditNoteStatusClasses"
      />
    </Teleport>

    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- A posted note is frozen: its amounts are already in the ledger, so the API
         refuses a rewrite. Saying so up front is kinder than letting the user fill
         the form in and be refused on save. -->
    <div v-if="isEdit && !isEditableNote" class="card text-sm text-muted">
      {{ frozenExplanation }}
    </div>

    <!--
      An open credit is a note nobody has spent yet. Applying it is not an edit —
      the note keeps its amounts — so it gets its own card rather than a control
      inside the frozen form.
    -->
    <div v-if="isEdit && canApplyNote" class="card space-y-4">
      <div>
        <h3 class="mb-1">Apply this credit</h3>
        <p class="text-sm text-muted">
          This note is an open credit of
          {{ formatMoney(creditNote.balance, creditNote.base_currency) }}: the
          customer holds it until an invoice uses it. Applying it settles part
          of that invoice's receivable and takes the credit out of what the
          customer owes in total.
        </p>
      </div>
      <div class="flex flex-col gap-4 sm:flex-row sm:items-end">
        <div class="form-group mb-0 flex-1">
          <label class="form-label" for="credit_note_apply_invoice">
            Invoice *
          </label>
          <select
            id="credit_note_apply_invoice"
            v-model="applyInvoiceId"
            class="form-select"
          >
            <option :value="null" disabled>Select an invoice</option>
            <option
              v-for="invoice in applyInvoiceOptions"
              :key="invoice.id"
              :value="invoice.id"
            >
              {{ invoiceOptionLabel(invoice) }}
            </option>
          </select>
        </div>
        <button
          type="button"
          class="btn-primary"
          :disabled="!applyInvoiceId || isApplying"
          @click="applyToInvoice"
        >
          {{ isApplying ? "Applying..." : "Apply Credit" }}
        </button>
      </div>
      <p v-if="applyInvoiceOptions.length === 0" class="text-sm text-muted">
        This customer has no invoice with anything left on it, so there is
        nothing to apply the credit to yet. It stays available until there is.
      </p>
      <p
        v-if="applyError"
        class="rounded-lg bg-error/10 p-4 text-sm font-bold text-error"
        role="alert"
      >
        {{ applyError }}
      </p>
    </div>

    <form @submit.prevent="saveCreditNote">
      <!-- `fieldset[disabled]` switches off every control below it at once, so the
           lines cannot be edited either. -->
      <fieldset
        :disabled="!isEditableNote"
        class="space-y-6 m-0 min-w-0 border-0 p-0"
      >
        <!-- Main Credit Note Details -->
        <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
          <div class="space-y-4">
            <div class="form-group">
              <label class="form-label">Customer *</label>
              <select
                v-model="creditNote.customer_id"
                required
                class="form-select"
                @change="onCustomerChange"
              >
                <option value="" disabled>Select a customer</option>
                <option v-for="c in customers" :key="c.id" :value="c.id">
                  {{ c.name }}
                </option>
              </select>
              <FormFieldError :errors="errors.customer_id" />
            </div>
            <div class="form-group">
              <label class="form-label">Invoice this note corrects</label>
              <select v-model="creditNote.invoice_id" class="form-select">
                <!-- Naming no invoice is a real choice: the note is then an open
                     credit the customer holds until an invoice uses it. -->
                <option :value="null">Open credit (no invoice)</option>
                <option
                  v-for="invoice in invoiceOptions"
                  :key="invoice.id"
                  :value="invoice.id"
                >
                  {{ invoiceOptionLabel(invoice) }}
                </option>
              </select>
              <p class="mt-2 text-xs text-muted">
                Leave it as an open credit if the correction is not for one
                invoice; it can be applied to an invoice later. Naming one makes
                the note settle part of that invoice the moment it is posted.
              </p>
              <FormFieldError :errors="errors.invoice_id" />
            </div>
            <CurrencyFields
              v-model:currency="creditNote.currency"
              v-model:exchange-rate="creditNote.exchange_rate"
              v-model:rate-source="creditNote.rate_source"
              v-model:rate-date="creditNote.rate_date"
              :base-currency="baseCurrency"
              hint="The currency the customer is credited in. Amounts below are entered in it."
            />
          </div>
          <div class="space-y-4">
            <div class="form-group">
              <label class="form-label">Issue Date *</label>
              <DateInput v-model="creditNote.issue_date" required />
              <FormFieldError :errors="errors.issue_date" />
            </div>
            <div class="form-group">
              <label class="form-label">Reason</label>
              <textarea
                v-model="creditNote.reason"
                rows="4"
                class="form-input"
                placeholder="Why the credit was given (e.g. returned goods, price correction)"
              ></textarea>
              <p class="mt-2 text-xs text-muted">
                Printed on the note, so the customer can see what is being
                credited and why.
              </p>
              <FormFieldError :errors="errors.reason" />
            </div>
          </div>
        </div>

        <!-- Credit Note Lines -->
        <div class="card p-0 overflow-hidden">
          <div class="px-6 py-4 border-b border-divider">
            <h3 class="text-lg font-bold text-on-surface">Credit Note Lines</h3>
          </div>
          <!-- The lines table is wider than a phone; it scrolls on its own so the
               card's rounded corners do not clip the last column. -->
          <div class="table-scroll">
            <table class="standard-table">
              <thead>
                <tr>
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
                <tr v-for="(line, index) in creditNote.lines" :key="index">
                  <td class="p-2">
                    <input
                      v-model="line.description"
                      type="text"
                      required
                      class="form-input rounded-[10px]"
                      @change="persistLine(line)"
                    />
                  </td>
                  <td class="p-2">
                    <select
                      v-model="line.account_id"
                      required
                      class="form-select rounded-[10px]"
                      @change="persistLine(line)"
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
                      @change="persistLine(line)"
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
                      @change="persistLine(line)"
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
                          @change="persistLine(line)"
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
                    {{ formatMoney(lineTotal(line), creditNote.currency) }}
                  </td>
                  <td class="p-2 text-center">
                    <button
                      type="button"
                      @click="removeLine(index)"
                      class="p-2 hover:bg-primary/8 rounded-full text-error"
                      :disabled="creditNote.lines.length === 1"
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
                formatMoney(totals.subtotal, creditNote.currency)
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
                  formatMoney(amount, creditNote.currency)
                }}</span>
              </div>
            </template>
            <div v-else class="flex justify-between text-sm">
              <span class="text-muted">Tax</span>
              <span class="font-bold text-on-surface">{{
                formatMoney(totals.tax, creditNote.currency)
              }}</span>
            </div>
            <div
              class="flex justify-between text-lg font-bold border-t border-divider pt-3 text-on-surface"
            >
              <span>Total</span>
              <span>{{ formatMoney(totals.total, creditNote.currency) }}</span>
            </div>
            <!-- A foreign note is posted in the ledger's currency, so show what
                 will be taken out of the ledger next to what the customer is
                 credited. Each line and each tax is converted and rounded in the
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
                Enter an exchange rate to see the posted amount. The note can
                still be saved as a draft; the API refuses to post it until a
                rate is entered.
              </p>
            </template>
          </div>
        </div>
      </fieldset>
    </form>

    <!-- The API refuses a note it cannot accept (a foreign note with no rate, a
         date in a closed period, a line it will not price), and the reason is
         what the user needs in order to correct it. -->
    <p v-if="saveError" class="card text-sm font-bold text-error" role="alert">
      {{ saveError }}
    </p>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import creditNoteService from "../../services/creditNoteService";
import customerService from "../../services/customerService";
import accountService from "../../services/accountService";
import taxService from "../../services/taxService";
import settingsService from "../../services/settingsService";
import DateInput from "../../components/DateInput.vue";
import CurrencyFields from "../../components/CurrencyFields.vue";
import StatusPill from "../../components/StatusPill.vue";
import FormFieldError from "../../components/FormFieldError.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { creditNoteStatusClasses } from "../../utils/statusStyles";
import {
  apiErrorMessage,
  blobErrorMessage,
  fieldErrors,
} from "../../utils/apiErrors";
import { DEFAULT_CURRENCY, formatMoney } from "../../utils/currencies";
import { roundMoney } from "../../utils/money";
import { filenameFromDisposition, saveBlob } from "../../utils/download";
import {
  PAYABLE_STATUSES,
  usePartyDocuments,
} from "../../composables/usePartyDocuments";
import { voidConfirmation } from "../../utils/documentWorkflow";

const route = useRoute();
const router = useRouter();

const isEdit = computed(() => !!route.params.id);
const isSubmitting = ref(false);
const isApplying = ref(false);
const customers = ref([]);
const { documentsOf, openDocuments } = usePartyDocuments();

const customerInvoices = ref([]);
const revenueAccounts = ref([]);
const availableTaxes = ref([]);
//: The currency the ledger is kept in; a note in any other needs a rate.
const baseCurrency = ref(DEFAULT_CURRENCY);
const errors = ref({});
const saveError = ref("");
const applyError = ref("");
const applyInvoiceId = ref(null);

const creditNote = reactive({
  customer_id: "",
  // An empty invoice is an open credit: the note names no document and stays
  // available until it is applied to one.
  invoice_id: null,
  credit_note_number: "",
  issue_date: new Date().toISOString().split("T")[0],
  status: "draft",
  reason: "",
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

//: Set while the API's payload is being assigned, so loading a note does not look
//: like the user changing the currency — which would clear the rate it carries.
const isLoadingNote = ref(false);

// A credit note has a lifecycle of its own, which is why these rules are not the
// invoice ones in `utils/documentWorkflow`: `applied` is a posted state there are
// no invoices in, and only an `approved` note is still an open credit.
const canPostNote = computed(() => creditNote.status === "draft");
const canApplyNote = computed(
  () => creditNote.status === "approved" && Number(creditNote.balance) > 0,
);
const canVoidNote = computed(
  () => creditNote.status === "approved" || creditNote.status === "applied",
);
const canDeleteNote = computed(() => creditNote.status === "draft");

// A posted note is frozen: its amounts are in the ledger and the API refuses a
// rewrite, so the form turns read-only.
const isEditableNote = computed(() => creditNote.status === "draft");

// Why the form is read-only, in the words of the state the note reached.
const frozenExplanation = computed(() => {
  switch (creditNote.status) {
    case "approved":
      return "This credit note is posted as an open credit and can no longer be edited: its amounts are in the ledger. Apply it to an invoice, or void it and issue a corrected note.";
    case "applied":
      return `This credit note is posted and applied${
        creditNote.invoice_number
          ? ` to invoice ${creditNote.invoice_number}`
          : ""
      }, so it can no longer be edited. Void it and issue a corrected note instead.`;
    case "cancelled":
      return "This credit note has been voided. It is kept with the reversing entry that took it back out of the ledger, and can no longer be edited.";
    default:
      return "";
  }
});

// A rate only means anything on a foreign note: the API converts one in the
// ledger's currency at a factor of one.
const isForeign = computed(
  () => !!creditNote.currency && creditNote.currency !== baseCurrency.value,
);

// A foreign draft may be saved before the rate is known; posting it refuses
// until one is entered, so the totals section says which figure is provisional.
const hasExchangeRate = computed(() => Number(creditNote.exchange_rate) > 0);

// One line's total, rounded in the note's own currency before it is taxed or
// summed. The API rounds each line the same way, so the figure on screen is the
// figure that is posted instead of one that differs by a cent of rounding.
const lineTotal = (line) =>
  roundMoney(
    (Number(line.quantity) || 0) * (Number(line.unit_price) || 0),
    creditNote.currency,
  );

const totals = computed(() => {
  let subtotal = 0;
  let totalTax = 0;
  const taxBreakdown = {};
  //: What the ledger posts, in its own currency: each line and each tax on it
  //: converted and rounded before being summed.
  let posted = 0;
  const rate =
    isForeign.value && hasExchangeRate.value
      ? Number(creditNote.exchange_rate)
      : 1;

  creditNote.lines.forEach((line) => {
    const lineSubtotal = lineTotal(line);
    subtotal += lineSubtotal;
    posted += roundMoney(lineSubtotal * rate, baseCurrency.value);

    (line.tax_ids || []).forEach((taxId) => {
      const tax = availableTaxes.value.find((t) => t.id === taxId);
      if (!tax) return;

      const taxAmount = roundMoney(
        lineSubtotal * Number(tax.rate),
        creditNote.currency,
      );
      totalTax += taxAmount;
      posted += roundMoney(taxAmount * rate, baseCurrency.value);
      taxBreakdown[tax.name] = (taxBreakdown[tax.name] || 0) + taxAmount;
    });
  });

  return {
    subtotal,
    tax: totalTax,
    taxBreakdown,
    total: subtotal + totalTax,
    posted,
  };
});

// The customer's posted invoices are the ones a credit can correct, and the ones
// an open credit can be applied to once it is spent.
const invoiceOptions = computed(() => {
  const options = customerInvoices.value;
  const named = creditNote.invoice_id;
  if (named && !options.some((invoice) => invoice.id === named)) {
    // The invoice this note already names may have been settled since, and it
    // still has to be offered as the choice the note carries.
    return [
      ...options,
      {
        id: named,
        invoice_number: creditNote.invoice_number,
        balance: null,
      },
    ];
  }
  return options;
});

const applyInvoiceOptions = computed(() =>
  openDocuments(customerInvoices.value, "customer"),
);

const invoiceOptionLabel = (invoice) =>
  invoice.balance === null
    ? `${invoice.invoice_number} (the invoice this note corrects)`
    : `${invoice.invoice_number} · ${invoice.issue_date} · ${formatMoney(
        invoice.balance,
        baseCurrency.value,
      )} outstanding`;

// ---- Data ----------------------------------------------------------------

const fetchSettings = async () => {
  try {
    const response = await settingsService.getSettingsList();
    const settings = response.data.settings?.[0];
    if (settings?.default_currency) {
      baseCurrency.value = settings.default_currency;
      if (!isEdit.value) creditNote.currency = settings.default_currency;
    }
  } catch (error) {
    console.error("Failed to fetch settings:", error);
  }
};

const fetchCustomers = async () => {
  try {
    const response = await customerService.getCustomers({ per_page: 100 });
    customers.value = response.data.customers;
  } catch (error) {
    console.error("Failed to fetch customers:", error);
  }
};

const fetchAccounts = async () => {
  try {
    const response = await accountService.getAccounts({
      per_page: 100,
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
      per_page: 0,
      is_active: true,
    });
    availableTaxes.value = response.data.taxes;
  } catch (error) {
    console.error("Failed to fetch taxes:", error);
  }
};

const fetchCustomerInvoices = async () => {
  customerInvoices.value = [];
  if (!creditNote.customer_id) return;

  try {
    // Every posted invoice of the customer: the one a draft corrects may already
    // be settled, while only the ones that still owe something can absorb an
    // open credit (`applyInvoiceOptions` narrows that).
    const invoices = await documentsOf("customer", creditNote.customer_id);
    customerInvoices.value = invoices.filter((invoice) =>
      PAYABLE_STATUSES.customer.includes(invoice.status),
    );
  } catch (error) {
    console.error("Failed to fetch the customer's invoices:", error);
  }
};

const fetchCreditNote = async () => {
  if (!isEdit.value) return;

  isLoadingNote.value = true;
  try {
    const response = await creditNoteService.getCreditNote(route.params.id);
    if (response.data.lines) {
      response.data.lines.forEach((line) => {
        line.tax_ids = line.taxes ? line.taxes.map((t) => t.id) : [];
      });
    }
    Object.assign(creditNote, response.data);
    // The API reports the ledger's currency next to the note's own; trust it over
    // the settings row, which may have been changed since.
    if (response.data.base_currency) {
      baseCurrency.value = response.data.base_currency;
    }
  } catch (error) {
    console.error("Failed to fetch credit note:", error);
    alert("Failed to load the credit note.");
    router.push("/credit-notes");
  } finally {
    isLoadingNote.value = false;
  }

  await fetchCustomerInvoices();
};

// ---- Editing -------------------------------------------------------------

// An invoice is picked from the customer's own documents, so choosing another
// customer reloads the list and drops the invoice picked for the previous one.
const onCustomerChange = async () => {
  const customer = customers.value.find((c) => c.id === creditNote.customer_id);
  creditNote.currency = customer?.currency || baseCurrency.value;
  creditNote.invoice_id = null;
  await fetchCustomerInvoices();
};

// Moving to the ledger's own currency fixes the rate at one, and moving away from
// it clears the one that came from there, which would otherwise be a wrong guess.
watch(
  () => creditNote.currency,
  (currency, previous) => {
    if (isLoadingNote.value) return;
    if (currency === baseCurrency.value) {
      creditNote.exchange_rate = 1;
    } else if (previous === baseCurrency.value) {
      creditNote.exchange_rate = null;
    }
  },
);

const linePayload = (line) => ({
  description: line.description,
  quantity: line.quantity,
  unit_price: line.unit_price,
  account_id: line.account_id,
  tax_ids: line.tax_ids || [],
});

// A line is only worth sending once it has the four things the API prices it
// with; a half-typed row stays local until then.
const lineIsComplete = (line) =>
  Boolean(line.description) &&
  Number(line.quantity) > 0 &&
  Number(line.unit_price) >= 0 &&
  Boolean(line.account_id);

/**
 * Write one line of a note that already exists.
 *
 * A note that has been created keeps its lines on the server, so a line is added
 * through `POST /credit_note_lines` and changed through
 * `PUT /credit_note_lines/<id>` — the routes the API exposes for a draft's lines.
 * A note that does not exist yet carries its lines in the create payload instead,
 * as the invoice form does.
 */
const persistLine = async (line) => {
  if (!isEdit.value || !lineIsComplete(line)) return;

  try {
    if (line.id) {
      await creditNoteService.updateCreditNoteLine(line.id, linePayload(line));
    } else {
      const response = await creditNoteService.createCreditNoteLine({
        credit_note_id: creditNote.id,
        ...linePayload(line),
      });
      // The id the next change to this line is addressed to.
      line.id = response.data.id;
    }
  } catch (error) {
    console.error("Failed to save the credit note line:", error);
    alert(apiErrorMessage(error, "Failed to save the line."));
  }
};

const addLine = () => {
  creditNote.lines.push({
    item_id: null,
    description: "",
    account_id:
      revenueAccounts.value.length > 0 ? revenueAccounts.value[0].id : "",
    quantity: 1,
    unit_price: 0,
    tax_ids: [],
  });
};

const removeLine = async (index) => {
  const line = creditNote.lines[index];

  // A line that was written to the server has to be taken back out of it too,
  // which the API only allows while the note is still a draft.
  if (isEdit.value && line.id) {
    try {
      await creditNoteService.deleteCreditNoteLine(line.id);
    } catch (error) {
      console.error("Failed to remove the credit note line:", error);
      alert(apiErrorMessage(error, "Failed to remove the line."));
      return;
    }
  }

  creditNote.lines.splice(index, 1);
};

// The API owns the status, the number and every total, and refuses an update that
// carries them, so the payload is built field by field rather than spread from
// the note it was loaded from.
const headerPayload = () => ({
  customer_id: creditNote.customer_id,
  invoice_id: creditNote.invoice_id || null,
  issue_date: creditNote.issue_date,
  reason: creditNote.reason || "",
  currency: creditNote.currency,
  exchange_rate:
    isForeign.value && hasExchangeRate.value ? creditNote.exchange_rate : null,
  rate_source: creditNote.rate_source,
  rate_date: creditNote.rate_date || null,
});

const saveCreditNote = async () => {
  if (isSubmitting.value) return;

  // A posted note is fixed: the API refuses the update, so do not even send it
  // (the form is read-only, this only guards a stray submit).
  if (!isEditableNote.value) return;

  if (!creditNote.customer_id) {
    saveError.value = "Choose the customer this credit note is for.";
    return;
  }

  if (creditNote.lines.some((line) => Number(line.quantity) <= 0)) {
    saveError.value = "All line items must have a quantity greater than zero.";
    return;
  }

  if (creditNote.lines.some((line) => Number(line.unit_price) < 0)) {
    saveError.value = "Unit price cannot be negative.";
    return;
  }

  isSubmitting.value = true;
  errors.value = {};
  saveError.value = "";

  try {
    if (isEdit.value) {
      // A line added since the note was loaded is written before the header, so
      // saving the note never drops what was typed into it.
      await Promise.all(
        creditNote.lines
          .filter((line) => !line.id && lineIsComplete(line))
          .map(persistLine),
      );
      await creditNoteService.updateCreditNote(
        route.params.id,
        headerPayload(),
      );
    } else {
      await creditNoteService.createCreditNote({
        ...headerPayload(),
        lines: creditNote.lines.map(linePayload),
      });
    }
    router.push("/credit-notes");
  } catch (error) {
    console.error("Failed to save credit note:", error);
    // Field messages go next to their input; the banner carries the API's own
    // sentence for the refusals that name no field.
    errors.value = fieldErrors(error);
    saveError.value = apiErrorMessage(
      error,
      "Failed to save the credit note. Please check all fields.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

// ---- Lifecycle -----------------------------------------------------------

const postNote = async () => {
  const message =
    `Post credit note "${creditNote.credit_note_number}"? This puts the ` +
    "credit in the ledger: it debits the revenue and the tax and credits " +
    "Accounts Receivable.";
  if (!confirm(message)) return;

  isSubmitting.value = true;
  saveError.value = "";
  try {
    await creditNoteService.postCreditNote(route.params.id);
    await fetchCreditNote();
  } catch (error) {
    console.error("Failed to post credit note:", error);
    saveError.value = apiErrorMessage(error, "Failed to post the credit note.");
  } finally {
    isSubmitting.value = false;
  }
};

const applyToInvoice = async () => {
  if (!applyInvoiceId.value) return;

  isApplying.value = true;
  applyError.value = "";
  try {
    await creditNoteService.applyCreditNote(
      route.params.id,
      applyInvoiceId.value,
    );
    applyInvoiceId.value = null;
    await fetchCreditNote();
  } catch (error) {
    // The API refuses a credit larger than what the invoice still owes, and its
    // sentence says which figures were compared.
    console.error("Failed to apply credit note:", error);
    applyError.value = apiErrorMessage(
      error,
      "Failed to apply the credit note.",
    );
  } finally {
    isApplying.value = false;
  }
};

const voidNote = async () => {
  if (!confirm(voidConfirmation("credit note", creditNote.credit_note_number)))
    return;

  isSubmitting.value = true;
  saveError.value = "";
  try {
    await creditNoteService.voidCreditNote(route.params.id);
    await fetchCreditNote();
  } catch (error) {
    console.error("Failed to void credit note:", error);
    saveError.value = apiErrorMessage(error, "Failed to void the credit note.");
  } finally {
    isSubmitting.value = false;
  }
};

const deleteNote = async () => {
  if (
    !confirm(
      `Are you sure you want to delete credit note "${creditNote.credit_note_number}"? Only a draft can be deleted; a posted note is voided instead.`,
    )
  )
    return;

  isSubmitting.value = true;
  saveError.value = "";
  try {
    await creditNoteService.deleteCreditNote(route.params.id);
    router.push("/credit-notes");
  } catch (error) {
    console.error("Failed to delete credit note:", error);
    saveError.value = apiErrorMessage(
      error,
      "Failed to delete the credit note.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

const downloadPdf = async () => {
  try {
    const response = await creditNoteService.getCreditNotePdf(route.params.id);
    const filename =
      filenameFromDisposition(response.headers?.["content-disposition"]) ||
      `${creditNote.credit_note_number}.pdf`;
    saveBlob(response.data, filename);
  } catch (error) {
    // A download's error body arrives as a Blob as well, so its message has to be
    // read back out of it.
    console.error("Failed to download credit note:", error);
    saveError.value = await blobErrorMessage(
      error,
      "The credit note could not be downloaded.",
    );
  }
};

// The save action leads the bar and stays inline on phones; print, post, void and
// delete collapse into the bar's overflow menu there.
const navActions = computed(() => {
  const actions = [];

  // A posted note has nothing to save: its amounts are in the ledger and the API
  // refuses a rewrite, so the bar offers its lifecycle instead.
  if (isEditableNote.value) {
    actions.push({
      key: "save",
      label: isEdit.value ? "Update Credit Note" : "Create Credit Note",
      icon: "save",
      iconOnly: true,
      primary: true,
      disabled: isSubmitting.value,
      onClick: saveCreditNote,
    });
  }

  if (!isEdit.value) return actions;

  actions.push({
    key: "pdf",
    label: "Download PDF",
    icon: "picture_as_pdf",
    iconOnly: true,
    onClick: downloadPdf,
  });

  if (canPostNote.value) {
    actions.push({
      key: "post",
      label: "Post Credit Note",
      icon: "check_circle",
      primary: true,
      disabled: isSubmitting.value,
      onClick: postNote,
    });
  }

  // Voiding keeps the note and reverses its entry; deleting is only possible
  // while it is still a draft, which never reached the ledger.
  if (canVoidNote.value) {
    actions.push({
      key: "void",
      label: "Void Credit Note",
      icon: "block",
      tone: "error",
      onClick: voidNote,
    });
  }

  if (canDeleteNote.value) {
    actions.push({
      key: "delete",
      label: "Delete Credit Note",
      icon: "delete",
      tone: "error",
      onClick: deleteNote,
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
  ]);

  if (isEdit.value) {
    await fetchCreditNote();
  } else if (revenueAccounts.value.length > 0) {
    creditNote.lines[0].account_id = revenueAccounts.value[0].id;
  }
});
</script>
