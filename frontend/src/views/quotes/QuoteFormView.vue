<template>
  <div class="space-y-6">
    <Teleport to="#navbar-title">
      <StatusPill :status="quote.status" :status-classes="quoteStatusClasses" />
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

    <p v-if="loading" class="card text-sm text-muted">Loading the quote…</p>

    <template v-else>
      <!--
        A quote that has left draft is frozen: it is the record of what the
        customer was offered, and the API refuses a rewrite. Saying so up front —
        in the API's own words — is kinder than letting the form be filled in and
        refused on save. What the quote can still do is in the action bar, so the
        card explains the state and leaves the steps there.
      -->
      <div v-if="!isQuoteEditable" class="card text-sm text-muted">
        {{ readOnlyReason }}
      </div>

      <form @submit.prevent="saveQuote">
        <!-- `fieldset[disabled]` switches off every control below it at once, so
             the lines cannot be edited either. -->
        <fieldset
          :disabled="!isQuoteEditable"
          class="space-y-6 m-0 min-w-0 border-0 p-0"
        >
          <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
            <div class="space-y-4">
              <div class="form-group">
                <label class="form-label">Customer *</label>
                <select
                  v-model="quote.customer_id"
                  required
                  class="form-select"
                  @change="onCustomerChange"
                >
                  <option value="" disabled>Select a customer</option>
                  <option
                    v-for="customer in customers"
                    :key="customer.id"
                    :value="customer.id"
                  >
                    {{ customer.name }}
                  </option>
                </select>
                <FormFieldError :errors="errors.customer_id" />
              </div>
              <div class="form-group">
                <label class="form-label">Quote Number</label>
                <input
                  :value="quote.quote_number"
                  type="text"
                  class="form-input"
                  placeholder="Assigned when the quote is saved"
                  disabled
                />
                <p class="mt-2 text-xs text-muted">
                  The API numbers the quote from the installation's quote
                  series; a number is never rewritten.
                </p>
              </div>
              <CurrencyFields
                v-model:currency="quote.currency"
                v-model:exchange-rate="quote.exchange_rate"
                v-model:rate-source="quote.rate_source"
                v-model:rate-date="quote.rate_date"
                :base-currency="baseCurrency"
                hint="The currency the offer is made in. Amounts below are entered in it."
              />
            </div>
            <div class="space-y-4">
              <div class="form-group">
                <label class="form-label">Issue Date *</label>
                <DateInput v-model="quote.issue_date" required />
                <FormFieldError :errors="errors.issue_date" />
              </div>
              <div class="form-group">
                <label class="form-label">Expires On</label>
                <DateInput
                  v-model="quote.expiry_date"
                  :min="quote.issue_date"
                  placeholder="Defaults to 30 days after the issue date"
                />
                <p class="mt-2 text-xs text-muted">
                  The day the offer stops standing. Left empty, the API gives
                  the quote its default validity, counted from the issue date.
                </p>
                <FormFieldError :errors="errors.expiry_date" />
              </div>
            </div>
          </div>

          <DocumentLinesEditor
            :lines="quote.lines"
            :accounts="revenueAccounts"
            :taxes="availableTaxes"
            :items="availableItems"
            :currency="quote.currency"
            heading="Quote Lines"
            @add="addLine"
            @remove="removeLine"
          />

          <DocumentTotals
            :totals="totals"
            :currency="quote.currency"
            :base-currency="baseCurrency"
            document-label="The quote"
          />

          <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
            <div class="form-group mb-0">
              <label class="form-label">Notes</label>
              <textarea
                v-model="quote.notes"
                rows="4"
                class="form-input"
                placeholder="Optional notes printed on the quote (e.g. what is included, delivery)"
              ></textarea>
            </div>
            <div class="form-group mb-0">
              <label class="form-label">Terms</label>
              <textarea
                v-model="quote.terms"
                rows="4"
                class="form-input"
                placeholder="Optional terms printed under the offer (e.g. validity, payment terms)"
              ></textarea>
            </div>
          </div>
        </fieldset>
      </form>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import quoteService from "../../services/quoteService";
import customerService from "../../services/customerService";
import accountService from "../../services/accountService";
import taxService from "../../services/taxService";
import itemService from "../../services/itemService";
import settingsService from "../../services/settingsService";
import DateInput from "../../components/DateInput.vue";
import CurrencyFields from "../../components/CurrencyFields.vue";
import StatusPill from "../../components/StatusPill.vue";
import FormFieldError from "../../components/FormFieldError.vue";
import FormAlert from "../../components/FormAlert.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import DocumentLinesEditor from "../../components/DocumentLinesEditor.vue";
import DocumentTotals from "../../components/DocumentTotals.vue";
import { quoteStatusClasses } from "../../utils/statusStyles";
import { apiErrorMessage, fieldErrors } from "../../utils/apiErrors";
import { DEFAULT_CURRENCY } from "../../utils/currencies";
import { documentTotals } from "../../utils/documentTotals";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { printAction, saveCancelActions } from "../../utils/navActions";
import {
  QUOTE,
  availableActions,
  availableConversion,
  frozenReason,
  isEditable,
  leadingAction,
} from "../../utils/documentLifecycle";

const route = useRoute();
const router = useRouter();

const isEdit = computed(() => !!route.params.id);
const loading = ref(true);
const isSubmitting = ref(false);
const customers = ref([]);
const revenueAccounts = ref([]);
const availableTaxes = ref([]);
const availableItems = ref([]);
//: The currency the ledger is kept in; a quote in any other needs a rate.
const baseCurrency = ref(DEFAULT_CURRENCY);
const errors = ref({});
const saveError = ref("");
const statusMessage = ref("");

const quote = reactive({
  customer_id: "",
  quote_number: "",
  issue_date: new Date().toISOString().split("T")[0],
  // An offer that does not say when it expires is given the API's default
  // validity; the form leaves it empty rather than inventing a date of its own.
  expiry_date: "",
  status: "draft",
  notes: "",
  terms: "",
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

//: Set while the API's payload is being assigned, so loading a quote does not look
//: like the user changing the currency — which would clear the rate it carries.
const isLoadingQuote = ref(false);

// A quote is editable while it is a draft; the API refuses a rewrite of anything
// that has been sent (see utils/documentLifecycle).
const isQuoteEditable = computed(
  () => !isEdit.value || isEditable(QUOTE, quote),
);

// Why the form is read-only, in the words the API refuses a rewrite with.
const readOnlyReason = computed(() => frozenReason(QUOTE, quote));

const totals = computed(() =>
  documentTotals({
    lines: quote.lines,
    taxes: availableTaxes.value,
    currency: quote.currency,
    baseCurrency: baseCurrency.value,
    exchangeRate: quote.exchange_rate,
  }),
);

// ---- Data ----------------------------------------------------------------

const fetchSettings = async () => {
  try {
    const response = await settingsService.getSettingsList();
    const settings = response.data.settings?.[0];
    if (settings?.default_currency) {
      baseCurrency.value = settings.default_currency;
      if (!isEdit.value) quote.currency = settings.default_currency;
    }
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

const fetchQuote = async () => {
  if (!isEdit.value) return;

  isLoadingQuote.value = true;
  try {
    const response = await quoteService.getQuote(route.params.id);
    // The API sends the taxes as objects; the form edits them as ids, the way the
    // create payload sends them.
    (response.data.lines || []).forEach((line) => {
      line.tax_ids = line.taxes ? line.taxes.map((tax) => tax.id) : [];
    });
    Object.assign(quote, response.data);
    // The API reports the ledger's currency next to the quote's own; trust it over
    // the settings row, which may have been changed since.
    if (response.data.base_currency) {
      baseCurrency.value = response.data.base_currency;
    }
  } catch (error) {
    console.error("Failed to fetch quote:", error);
    alert(apiErrorMessage(error, "Failed to load the quote."));
    router.push("/quotes");
  } finally {
    isLoadingQuote.value = false;
    loading.value = false;
  }
};

// ---- Editing -------------------------------------------------------------

// A quote is normally made in the currency its customer is invoiced in, so
// picking a customer fills it in. Changing it afterwards is still allowed.
const onCustomerChange = () => {
  const customer = customers.value.find((c) => c.id === quote.customer_id);
  quote.currency = customer?.currency || baseCurrency.value;
};

// Moving to the ledger's own currency fixes the rate at one, and moving away from
// it clears the one that came from there, which would otherwise be a wrong guess.
watch(
  () => quote.currency,
  (currency, previous) => {
    if (isLoadingQuote.value) return;
    if (currency === baseCurrency.value) {
      quote.exchange_rate = 1;
    } else if (previous === baseCurrency.value) {
      quote.exchange_rate = null;
    }
  },
);

const addLine = () => {
  quote.lines.push({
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
  quote.lines.splice(index, 1);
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

// The API owns the status, the number and every total, and refuses an update that
// carries them, so the payload is built field by field rather than spread from the
// quote it was loaded from.
const quotePayload = () => ({
  customer_id: quote.customer_id,
  issue_date: quote.issue_date,
  expiry_date: quote.expiry_date || null,
  notes: quote.notes || "",
  terms: quote.terms || "",
  currency: quote.currency,
  exchange_rate: totals.value.hasRate ? quote.exchange_rate : null,
  rate_source: quote.rate_source,
  rate_date: quote.rate_date || null,
  lines: quote.lines.map(linePayload),
});

const saveQuote = async () => {
  if (isSubmitting.value) return;
  // A frozen quote is fixed: the API refuses the update, so do not even send it
  // (the form is read-only, this only guards a stray submit).
  if (!isQuoteEditable.value) return;

  errors.value = {};
  saveError.value = "";
  statusMessage.value = "";

  if (!quote.customer_id) {
    saveError.value = "Choose the customer this quote is for.";
    return;
  }

  if (quote.expiry_date && quote.expiry_date < quote.issue_date) {
    saveError.value = "The expiry date cannot be before the issue date.";
    return;
  }

  // A half-filled row is not a line: the API would refuse it, and saying which
  // part is missing is more use than its field message on the wrong row.
  if (quote.lines.some((line) => !lineIsComplete(line))) {
    saveError.value =
      "Every line needs a description, an account, a quantity above zero and a price. Fill in the incomplete line or remove it.";
    return;
  }

  isSubmitting.value = true;
  try {
    if (isEdit.value) {
      await quoteService.updateQuote(route.params.id, quotePayload());
      // The quote is saved and stays open: the person is working on this
      // document, not filing it away, so reload it rather than dropping them back
      // on a list they would have to find it in again.
      await fetchQuote();
      statusMessage.value = `Quote ${quote.quote_number} was saved.`;
    } else {
      const response = await quoteService.createQuote(quotePayload());
      const created = response.data;
      // A new quote becomes the stored one it just became, at its own address, so
      // a reload or a bookmark opens it rather than an empty form. `replace` keeps
      // the browser's back button pointing at the list, not at the form that no
      // longer has anything to fill in.
      quote.id = created.id;
      quote.quote_number = created.quote_number;
      statusMessage.value = `Quote ${created.quote_number} was created.`;
      await router.replace(`/quotes/${created.id}/edit`);
    }
  } catch (error) {
    console.error("Failed to save quote:", error);
    // Field messages go next to their input; the banner carries the API's own
    // sentence for the refusals that name no field.
    errors.value = fieldErrors(error);
    saveError.value = apiErrorMessage(
      error,
      "Failed to save the quote. Please check all fields.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

// ---- Lifecycle -----------------------------------------------------------

const transitions = {
  send: quoteService.sendQuote,
  accept: quoteService.acceptQuote,
  decline: quoteService.declineQuote,
  cancel: quoteService.cancelQuote,
};

const runAction = async (key) => {
  if (key === "convert") {
    await convert();
    return;
  }

  const action = availableActions(QUOTE, quote).find(
    (entry) => entry.key === key,
  );
  if (!action) return;
  if (!confirm(action.confirm(quote))) return;

  isSubmitting.value = true;
  statusMessage.value = "";
  saveError.value = "";
  try {
    await transitions[key](route.params.id);
    await fetchQuote();
  } catch (error) {
    console.error(`Failed to ${key} quote:`, error);
    saveError.value = apiErrorMessage(error, `Failed to ${key} the quote.`);
  } finally {
    isSubmitting.value = false;
  }
};

const convert = async () => {
  const conversion = availableConversion(QUOTE, quote);
  if (!conversion) return;
  if (!confirm(conversion.confirm(quote))) return;

  isSubmitting.value = true;
  saveError.value = "";
  try {
    const response = await quoteService.convertQuote(route.params.id);
    const invoice = response.data[conversion.documentKey];
    statusMessage.value = `Quote ${quote.quote_number} was converted into invoice ${invoice.invoice_number}.`;
    router.push(conversion.editPath(invoice));
  } catch (error) {
    console.error("Failed to convert quote:", error);
    saveError.value = apiErrorMessage(error, "Failed to convert the quote.");
  } finally {
    isSubmitting.value = false;
  }
};

const deleteQuote = async () => {
  if (
    !confirm(
      `Are you sure you want to delete quote "${quote.quote_number}"? Only a draft can be deleted; a quote that was sent is cancelled instead.`,
    )
  )
    return;

  isSubmitting.value = true;
  saveError.value = "";
  try {
    await quoteService.deleteQuote(route.params.id);
    router.push("/quotes");
  } catch (error) {
    console.error("Failed to delete quote:", error);
    saveError.value = apiErrorMessage(error, "Failed to delete the quote.");
  } finally {
    isSubmitting.value = false;
  }
};

// The bar while the quote is still a draft: Save leads and Cancel leaves, both
// with their word. Printing, the lifecycle steps and the delete are real choices
// but not the one this screen is for, so they fold into the overflow menu.
//
// Once the quote has left draft the form is read-only, so the step it can still
// take leads instead, and the rest wait behind the menu.
const navActions = computed(() => {
  const actions = [];

  if (isQuoteEditable.value) {
    actions.push(
      ...saveCancelActions({
        onSave: saveQuote,
        onCancel: () => router.push("/quotes"),
        busy: isSubmitting.value,
      }),
    );

    if (isEdit.value) {
      actions.push(printAction(`/quotes/${quote.id}/print`));
    }

    availableActions(QUOTE, quote).forEach((action) => {
      actions.push({
        // Prefixed because the form's own "Cancel" (leave without saving) is a
        // different action from withdrawing the quote.
        key: `lifecycle-${action.key}`,
        label: action.label,
        icon: action.icon,
        tone: action.tone,
        menuOnly: true,
        disabled: isSubmitting.value,
        onClick: () => runAction(action.key),
      });
    });

    if (isEdit.value) {
      actions.push({
        key: "delete",
        label: "Delete Quote",
        icon: "delete",
        tone: "error",
        menuOnly: true,
        onClick: deleteQuote,
      });
    }

    return actions;
  }

  const leading = leadingAction(QUOTE, quote);
  if (leading) {
    actions.push({
      key: leading.key,
      label: leading.label,
      icon: leading.icon,
      tone: leading.tone,
      primary: true,
      disabled: isSubmitting.value,
      onClick: () => runAction(leading.key),
    });
  }

  actions.push(printAction(`/quotes/${quote.id}/print`));

  availableActions(QUOTE, quote)
    .filter((action) => action.key !== leading?.key)
    .forEach((action) => {
      actions.push({
        key: `lifecycle-${action.key}`,
        label: action.label,
        icon: action.icon,
        tone: action.tone,
        menuOnly: true,
        disabled: isSubmitting.value,
        onClick: () => runAction(action.key),
      });
    });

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
    await fetchQuote();
  } else {
    if (revenueAccounts.value.length > 0) {
      quote.lines[0].account_id = revenueAccounts.value[0].id;
    }
    loading.value = false;
  }
});
</script>
