<template>
  <div class="space-y-6">
    <Teleport to="#navbar-title">
      <StatusPill
        v-if="isEdit"
        :status="template.status"
        :status-classes="recurringStatusClasses"
      />
    </Teleport>

    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!--
      What the last save or lifecycle step said, and why one was refused. The
      banner sits at the top rather than under the form — the Save button is in
      the action bar, so a message appended after the last field is one nobody
      sees — and it scrolls itself into view when it appears.
    -->
    <FormAlert
      tone="success"
      :message="statusMessage"
      @dismiss="statusMessage = ''"
    />
    <FormAlert :message="saveError" @dismiss="saveError = ''" />

    <p v-if="loading" class="card text-sm text-muted">
      Loading the recurring document…
    </p>

    <template v-else>
      <!-- What the template has done so far, and whether it will do it again. -->
      <div v-if="isEdit" class="card text-sm text-muted">
        <p v-if="template.status === 'paused'">
          This template is paused: it generates nothing until it is resumed.
        </p>
        <p v-else-if="template.status === 'finished'">
          This template has reached its end date and generates nothing more.
        </p>
        <p v-else>
          Running since {{ template.start_date }}; it has generated
          {{ template.generated_count }}
          document{{ template.generated_count === 1 ? "" : "s" }} so far, and
          the next one is due on {{ template.next_date }}.
        </p>
      </div>

      <form @submit.prevent="saveTemplate">
        <div class="space-y-6">
          <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
            <div class="space-y-4">
              <div class="form-group">
                <label class="form-label" for="recurring_name">Name *</label>
                <input
                  id="recurring_name"
                  v-model="template.name"
                  type="text"
                  required
                  class="form-input"
                  placeholder="e.g. Office rent, Monthly retainer"
                />
                <FormFieldError :errors="errors.name" />
              </div>
              <div class="form-group">
                <label class="form-label" for="recurring_kind">Raises *</label>
                <select
                  id="recurring_kind"
                  v-model="template.kind"
                  class="form-select"
                  @change="onKindChange"
                >
                  <option
                    v-for="kind in RECURRING_KINDS"
                    :key="kind.value"
                    :value="kind.value"
                  >
                    {{ kind.label }}
                  </option>
                </select>
                <p class="mt-2 text-xs text-muted">
                  An invoice template bills a customer; a bill template records
                  what a vendor charges you.
                </p>
                <FormFieldError :errors="errors.kind" />
              </div>
              <div class="form-group">
                <label class="form-label" for="recurring_counterparty">
                  {{ counterpartyLabel(template.kind) }} *
                </label>
                <select
                  id="recurring_counterparty"
                  v-model="counterpartyId"
                  required
                  class="form-select"
                >
                  <option value="" disabled>
                    Select a
                    {{ counterpartyLabel(template.kind).toLowerCase() }}
                  </option>
                  <option
                    v-for="party in counterparties"
                    :key="party.id"
                    :value="party.id"
                  >
                    {{ party.name }}
                  </option>
                </select>
                <FormFieldError
                  :errors="
                    template.kind === 'bill'
                      ? errors.vendor_id
                      : errors.customer_id
                  "
                />
              </div>
              <CurrencySelect
                v-model="template.currency"
                label="Currency"
                allow-empty
                hint="Leave it as the ledger's currency and each generated document follows the counterparty's own; a run converts nothing."
              />
            </div>

            <div class="space-y-4">
              <div class="form-group">
                <label class="form-label" for="recurring_frequency">
                  Frequency *
                </label>
                <select
                  id="recurring_frequency"
                  v-model="template.frequency"
                  class="form-select"
                >
                  <option
                    v-for="frequency in RECURRING_FREQUENCIES"
                    :key="frequency.value"
                    :value="frequency.value"
                  >
                    {{ frequency.label }}
                  </option>
                </select>
                <FormFieldError :errors="errors.frequency" />
              </div>
              <div class="form-group">
                <label class="form-label">First Document On *</label>
                <DateInput v-model="template.start_date" required />
                <p class="mt-2 text-xs text-muted">
                  The series starts here: a run generates a document for every
                  period owed from this date, so a template set up in arrears
                  catches up.
                </p>
                <FormFieldError :errors="errors.start_date" />
              </div>
              <div class="form-group">
                <label class="form-label">Next Document Due</label>
                <DateInput
                  v-model="template.next_date"
                  :min="template.start_date"
                  placeholder="Defaults to the first document's date"
                />
                <p class="mt-2 text-xs text-muted">
                  Left empty, it starts on the date above. After that only a run
                  moves it; change it only to correct the series.
                </p>
                <FormFieldError :errors="errors.next_date" />
              </div>
              <div class="form-group">
                <label class="form-label">Ends On</label>
                <DateInput
                  v-model="template.end_date"
                  :min="template.start_date"
                  placeholder="No end date"
                />
                <p class="mt-2 text-xs text-muted">
                  Optional: a template with no end date runs until it is paused
                  or deleted.
                </p>
                <FormFieldError :errors="errors.end_date" />
              </div>
              <div class="form-group">
                <label class="form-label" for="recurring_payment_terms">
                  Payment Terms (days)
                </label>
                <input
                  id="recurring_payment_terms"
                  v-model="template.payment_terms_days"
                  type="number"
                  min="0"
                  step="1"
                  class="form-input"
                  placeholder="The customer's or the settings' own"
                />
                <p class="mt-2 text-xs text-muted">
                  How many days each generated document has to be paid. Left
                  empty, the counterparty's terms apply, then the
                  installation's.
                </p>
                <FormFieldError :errors="errors.payment_terms_days" />
              </div>
            </div>
          </div>

          <DocumentLinesEditor
            :lines="template.lines"
            :accounts="lineAccounts"
            :taxes="availableTaxes"
            :items="availableItems"
            :currency="template.currency || baseCurrency"
            heading="Lines on Every Document"
            @add="addLine"
            @remove="removeLine"
          />

          <DocumentTotals
            :totals="totals"
            :currency="template.currency || baseCurrency"
            :base-currency="baseCurrency"
            document-label="The template"
          />

          <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
            <div class="form-group mb-0">
              <label class="form-label">Notes</label>
              <textarea
                v-model="template.notes"
                rows="4"
                class="form-input"
                placeholder="Optional notes printed on every generated document"
              ></textarea>
            </div>
            <div class="form-group mb-0">
              <label class="form-label">Terms</label>
              <textarea
                v-model="template.terms"
                rows="4"
                class="form-input"
                placeholder="Optional terms printed on every generated document"
              ></textarea>
            </div>
          </div>
        </div>
      </form>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import recurringService from "../../services/recurringService";
import customerService from "../../services/customerService";
import vendorService from "../../services/vendorService";
import accountService from "../../services/accountService";
import taxService from "../../services/taxService";
import itemService from "../../services/itemService";
import settingsService from "../../services/settingsService";
import DateInput from "../../components/DateInput.vue";
import CurrencySelect from "../../components/CurrencySelect.vue";
import StatusPill from "../../components/StatusPill.vue";
import FormFieldError from "../../components/FormFieldError.vue";
import FormAlert from "../../components/FormAlert.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import DocumentLinesEditor from "../../components/DocumentLinesEditor.vue";
import DocumentTotals from "../../components/DocumentTotals.vue";
import { recurringStatusClasses } from "../../utils/statusStyles";
import { apiErrorMessage, fieldErrors } from "../../utils/apiErrors";
import { DEFAULT_CURRENCY } from "../../utils/currencies";
import { documentTotals } from "../../utils/documentTotals";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { saveCancelActions } from "../../utils/navActions";
import {
  RECURRING_FREQUENCIES,
  RECURRING_KINDS,
  canPause,
  canResume,
  counterpartyLabel,
} from "../../utils/recurring";

const route = useRoute();
const router = useRouter();

const isEdit = computed(() => !!route.params.id);
const loading = ref(true);
const isSubmitting = ref(false);
const customers = ref([]);
const vendors = ref([]);
const revenueAccounts = ref([]);
const expenseAccounts = ref([]);
const availableTaxes = ref([]);
const availableItems = ref([]);
//: The currency the ledger is kept in, which is what a template with no currency
//: of its own generates in.
const baseCurrency = ref(DEFAULT_CURRENCY);
const errors = ref({});
const saveError = ref("");
const statusMessage = ref("");

const template = reactive({
  name: "",
  kind: "invoice",
  //: The counterparty is one field on screen and two on the wire: `customer_id`
  //: for an invoice template, `vendor_id` for a bill one.
  customer_id: "",
  vendor_id: "",
  frequency: "monthly",
  start_date: new Date().toISOString().split("T")[0],
  next_date: "",
  end_date: "",
  payment_terms_days: "",
  currency: "",
  notes: "",
  terms: "",
  status: "active",
  generated_count: 0,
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

// The counterparty box shows whichever party the chosen kind asks for, and the
// select that fills it is the same one either way.
const counterpartyId = computed({
  get: () =>
    template.kind === "bill" ? template.vendor_id : template.customer_id,
  set: (value) => {
    if (template.kind === "bill") {
      template.vendor_id = value;
    } else {
      template.customer_id = value;
    }
  },
});

const counterparties = computed(() =>
  template.kind === "bill" ? vendors.value : customers.value,
);

// A template's lines are coded the way the document it generates is: revenue for
// an invoice, an expense or an asset for a bill.
const lineAccounts = computed(() =>
  template.kind === "bill" ? expenseAccounts.value : revenueAccounts.value,
);

const totals = computed(() =>
  documentTotals({
    lines: template.lines,
    taxes: availableTaxes.value,
    currency: template.currency || baseCurrency.value,
    baseCurrency: baseCurrency.value,
  }),
);

// ---- Data ----------------------------------------------------------------

const fetchSettings = async () => {
  try {
    const response = await settingsService.getSettingsList();
    const settings = response.data.settings?.[0];
    if (settings?.default_currency)
      baseCurrency.value = settings.default_currency;
  } catch (error) {
    console.error("Failed to fetch settings:", error);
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

const fetchAccounts = async () => {
  try {
    const response = await accountService.getAccounts({
      per_page: PICKER_PAGE_SIZE,
    });
    const accounts = response.data.accounts || [];
    revenueAccounts.value = accounts.filter(
      (account) => (account.type || "").toLowerCase() === "revenue",
    );
    const expenses = accounts.filter((account) =>
      ["expense", "expenses", "cost of goods sold", "asset"].includes(
        (account.type || "").toLowerCase(),
      ),
    );
    expenseAccounts.value = expenses.length ? expenses : accounts;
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
    const response = await itemService.getItems({ per_page: PICKER_PAGE_SIZE });
    availableItems.value = response.data.items;
  } catch (error) {
    console.error("Failed to fetch items:", error);
  }
};

const fetchTemplate = async () => {
  if (!isEdit.value) return;

  try {
    const response = await recurringService.getRecurringDocument(
      route.params.id,
    );
    (response.data.lines || []).forEach((line) => {
      line.tax_ids = line.taxes ? line.taxes.map((tax) => tax.id) : [];
    });
    Object.assign(template, response.data);
    // The API's dates are ISO strings; an empty end date is `null`, which the date
    // inputs render as an empty field.
    template.end_date = response.data.end_date || "";
    template.next_date = response.data.next_date || "";
    template.payment_terms_days = response.data.payment_terms_days ?? "";
    template.currency = response.data.currency || "";
  } catch (error) {
    console.error("Failed to fetch the recurring document:", error);
    alert(apiErrorMessage(error, "Failed to load the recurring document."));
    router.push("/recurring");
  } finally {
    loading.value = false;
  }
};

// ---- Editing -------------------------------------------------------------

// Switching between an invoice and a bill changes which party is asked for, so the
// party picked for the other kind is dropped rather than sent as the wrong one.
const onKindChange = () => {
  template.customer_id = "";
  template.vendor_id = "";
  errors.value = {};

  // The lines are coded to the other side of the ledger now, so a line that still
  // points at the previous kind's account is moved to the first one that fits.
  const accounts = lineAccounts.value;
  if (accounts.length > 0) {
    template.lines.forEach((line) => {
      line.account_id = accounts[0].id;
    });
  }
};

const addLine = () => {
  const accounts = lineAccounts.value;
  template.lines.push({
    item_id: null,
    description: "",
    account_id: accounts.length > 0 ? accounts[0].id : "",
    quantity: 1,
    unit_price: 0,
    tax_ids: [],
  });
};

const removeLine = (index) => {
  template.lines.splice(index, 1);
};

// A line is only worth sending once it has the four things the API prices it with.
const lineIsComplete = (line) =>
  Boolean(line.description) &&
  Boolean(line.account_id) &&
  Number(line.quantity) > 0 &&
  Number(line.unit_price) >= 0;

const linePayload = (line) => ({
  description: line.description,
  quantity: line.quantity,
  unit_price: line.unit_price,
  account_id: line.account_id,
  item_id: line.item_id || null,
  tax_ids: line.tax_ids || [],
});

// The status and the generated count belong to the run, not to the caller, so the
// payload carries only what a person sets.
const templatePayload = () => ({
  name: template.name,
  kind: template.kind,
  customer_id:
    template.kind === "invoice" ? template.customer_id || null : null,
  vendor_id: template.kind === "bill" ? template.vendor_id || null : null,
  frequency: template.frequency,
  start_date: template.start_date,
  next_date: template.next_date || null,
  end_date: template.end_date || null,
  payment_terms_days:
    template.payment_terms_days === ""
      ? null
      : Number(template.payment_terms_days),
  currency: template.currency || null,
  notes: template.notes || "",
  terms: template.terms || "",
  lines: template.lines.map(linePayload),
});

const saveTemplate = async () => {
  if (isSubmitting.value) return;

  errors.value = {};
  saveError.value = "";
  statusMessage.value = "";

  if (!template.name.trim()) {
    saveError.value =
      "Give the template a name, so it can be recognised in the list.";
    return;
  }

  if (!counterpartyId.value) {
    saveError.value = `Choose the ${counterpartyLabel(template.kind).toLowerCase()} this template is for.`;
    return;
  }

  if (!template.start_date) {
    saveError.value = "Choose the date the series starts on.";
    return;
  }

  if (template.end_date && template.end_date < template.start_date) {
    saveError.value =
      "The end date cannot be before the first document's date.";
    return;
  }

  if (template.lines.some((line) => !lineIsComplete(line))) {
    saveError.value =
      "Every line needs a description, an account, a quantity above zero and a price. Fill in the incomplete line or remove it.";
    return;
  }

  isSubmitting.value = true;
  try {
    if (isEdit.value) {
      await recurringService.updateRecurringDocument(
        route.params.id,
        templatePayload(),
      );
    } else {
      await recurringService.createRecurringDocument(templatePayload());
    }
    router.push("/recurring");
  } catch (error) {
    console.error("Failed to save the recurring document:", error);
    errors.value = fieldErrors(error);
    saveError.value = apiErrorMessage(
      error,
      "Failed to save the recurring document. Please check all fields.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

// ---- Lifecycle -----------------------------------------------------------

// One transition at a time, reported in the template's own words.
const runLifecycle = async (request, message) => {
  if (isSubmitting.value) return;

  isSubmitting.value = true;
  statusMessage.value = "";
  saveError.value = "";
  try {
    const response = await request(route.params.id);
    statusMessage.value = message(response?.data);
    await fetchTemplate();
  } catch (error) {
    console.error("Failed to change the recurring document:", error);
    saveError.value = apiErrorMessage(
      error,
      "The recurring document could not be changed.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

const pauseTemplate = () =>
  runLifecycle(
    recurringService.pauseRecurringDocument,
    () =>
      `"${template.name}" was paused: it generates nothing until it is resumed.`,
  );

const resumeTemplate = () =>
  runLifecycle(
    recurringService.resumeRecurringDocument,
    () => `"${template.name}" was resumed.`,
  );

// A run turns the template into the next document, which is a draft to review —
// so the message names the document it generated and the screen stays where it is.
const generateNow = () =>
  runLifecycle(
    (id) => recurringService.runRecurringDocument(id),
    (data) => {
      const generated = data?.generated;
      return generated?.document_number
        ? `Generated ${generated.document_type || "document"} ${generated.document_number}.`
        : `Generated the next document for "${template.name}".`;
    },
  );

const deleteTemplate = async () => {
  if (
    !confirm(
      `Delete recurring document "${template.name}"? The documents it has already generated are ordinary invoices and bills and stay where they are.`,
    )
  )
    return;

  isSubmitting.value = true;
  statusMessage.value = "";
  saveError.value = "";
  try {
    await recurringService.deleteRecurringDocument(route.params.id);
    router.push("/recurring");
  } catch (error) {
    console.error("Failed to delete the recurring document:", error);
    saveError.value = apiErrorMessage(
      error,
      "Failed to delete the recurring document.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

// Save leads the bar and Cancel leaves, both with their word. What the template can
// do to itself — pause it, resume it, generate the next document, delete it — is
// not the point of this screen, so it waits behind the overflow menu.
const navActions = computed(() => {
  const actions = saveCancelActions({
    onSave: saveTemplate,
    onCancel: () => router.push("/recurring"),
    busy: isSubmitting.value,
  });

  if (!isEdit.value) return actions;

  if (canPause(template)) {
    actions.push({
      key: "pause",
      label: "Pause",
      icon: "pause_circle",
      menuOnly: true,
      disabled: isSubmitting.value,
      onClick: pauseTemplate,
    });
  }

  if (canResume(template)) {
    actions.push({
      key: "resume",
      label: "Resume",
      icon: "play_circle",
      menuOnly: true,
      disabled: isSubmitting.value,
      onClick: resumeTemplate,
    });
  }

  actions.push({
    key: "generate",
    label: "Generate now",
    icon: "bolt",
    menuOnly: true,
    disabled: isSubmitting.value,
    onClick: generateNow,
  });

  actions.push({
    key: "delete",
    label: "Delete Recurring Document",
    icon: "delete",
    tone: "error",
    menuOnly: true,
    onClick: deleteTemplate,
  });

  return actions;
});

onMounted(async () => {
  await Promise.all([
    fetchSettings(),
    fetchCustomers(),
    fetchVendors(),
    fetchAccounts(),
    fetchTaxes(),
    fetchItems(),
  ]);

  if (isEdit.value) {
    await fetchTemplate();
  } else if (revenueAccounts.value.length > 0) {
    template.lines[0].account_id = revenueAccounts.value[0].id;
  }

  loading.value = false;
});
</script>
