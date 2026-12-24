<template>
  <div class="space-y-6">
    <Teleport to="#navbar-title">
      <StatusPill
        :status="purchaseOrder.status"
        :status-classes="purchaseOrderStatusClasses"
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
      Loading the purchase order…
    </p>

    <template v-else>
      <!--
        An order that has left draft is frozen: it is the record of what the vendor
        was asked to supply, and the API refuses a rewrite. Saying so up front — in
        the API's own words — is kinder than letting the form be filled in and
        refused on save. What the order can still do is in the action bar, so the
        card explains the state and leaves the steps there.
      -->
      <div v-if="!isOrderEditable" class="card text-sm text-muted">
        {{ readOnlyReason }}
      </div>

      <form @submit.prevent="saveOrder">
        <!-- `fieldset[disabled]` switches off every control below it at once, so
             the lines cannot be edited either. -->
        <fieldset
          :disabled="!isOrderEditable"
          class="space-y-6 m-0 min-w-0 border-0 p-0"
        >
          <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
            <div class="space-y-4">
              <div class="form-group">
                <label class="form-label">Vendor *</label>
                <select
                  v-model="purchaseOrder.vendor_id"
                  required
                  class="form-select"
                  @change="onVendorChange"
                >
                  <option value="" disabled>Select a vendor</option>
                  <option
                    v-for="vendor in vendors"
                    :key="vendor.id"
                    :value="vendor.id"
                  >
                    {{ vendor.name }}
                  </option>
                </select>
                <FormFieldError :errors="errors.vendor_id" />
              </div>
              <div class="form-group">
                <label class="form-label">Order Number</label>
                <input
                  :value="purchaseOrder.order_number"
                  type="text"
                  class="form-input"
                  placeholder="Assigned when the order is saved"
                  disabled
                />
                <p class="mt-2 text-xs text-muted">
                  The API numbers the order from the installation's purchase
                  order series; a number is never rewritten.
                </p>
              </div>
              <CurrencyFields
                v-model:currency="purchaseOrder.currency"
                v-model:exchange-rate="purchaseOrder.exchange_rate"
                v-model:rate-source="purchaseOrder.rate_source"
                v-model:rate-date="purchaseOrder.rate_date"
                :base-currency="baseCurrency"
                hint="The currency the order is placed in. Amounts below are entered in it."
              />
            </div>
            <div class="space-y-4">
              <div class="form-group">
                <label class="form-label">Order Date *</label>
                <DateInput v-model="purchaseOrder.order_date" required />
                <FormFieldError :errors="errors.order_date" />
              </div>
              <div class="form-group">
                <label class="form-label">Expected On</label>
                <DateInput
                  v-model="purchaseOrder.expected_date"
                  :min="purchaseOrder.order_date"
                  placeholder="When the goods are expected"
                />
                <p class="mt-2 text-xs text-muted">
                  Optional: not every order has a promised delivery date, and an
                  empty one is a real answer rather than a date to invent.
                </p>
                <FormFieldError :errors="errors.expected_date" />
              </div>
            </div>
          </div>

          <DocumentLinesEditor
            :lines="purchaseOrder.lines"
            :accounts="expenseAccounts"
            :taxes="availableTaxes"
            :items="availableItems"
            :currency="purchaseOrder.currency"
            unit-amount-field="unit_cost"
            unit-label="Unit Cost"
            heading="Purchase Order Lines"
            item-account-field="expense_account_id"
            @add="addLine"
            @remove="removeLine"
          />

          <DocumentTotals
            :totals="totals"
            :currency="purchaseOrder.currency"
            :base-currency="baseCurrency"
            document-label="The order"
          />

          <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
            <div class="form-group mb-0">
              <label class="form-label">Notes</label>
              <textarea
                v-model="purchaseOrder.notes"
                rows="4"
                class="form-input"
                placeholder="Optional notes printed on the order (e.g. delivery instructions)"
              ></textarea>
            </div>
            <div class="form-group mb-0">
              <label class="form-label">Terms</label>
              <textarea
                v-model="purchaseOrder.terms"
                rows="4"
                class="form-input"
                placeholder="Optional terms printed under the order"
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
import purchaseOrderService from "../../services/purchaseOrderService";
import vendorService from "../../services/vendorService";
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
import { purchaseOrderStatusClasses } from "../../utils/statusStyles";
import { apiErrorMessage, fieldErrors } from "../../utils/apiErrors";
import { DEFAULT_CURRENCY } from "../../utils/currencies";
import { documentTotals } from "../../utils/documentTotals";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { printAction, saveCancelActions } from "../../utils/navActions";
import {
  PURCHASE_ORDER,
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
const vendors = ref([]);
const expenseAccounts = ref([]);
const availableTaxes = ref([]);
const availableItems = ref([]);
//: The currency the ledger is kept in; an order in any other needs a rate.
const baseCurrency = ref(DEFAULT_CURRENCY);
const errors = ref({});
const saveError = ref("");
const statusMessage = ref("");

const purchaseOrder = reactive({
  vendor_id: "",
  order_number: "",
  order_date: new Date().toISOString().split("T")[0],
  //: An order without a promised delivery date is normal, so it starts empty.
  expected_date: "",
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
      unit_cost: 0,
      tax_ids: [],
    },
  ],
});

//: Set while the API's payload is being assigned, so loading an order does not
//: look like the user changing the currency — which would clear the rate it has.
const isLoadingOrder = ref(false);

// An order is editable while it is a draft; the API refuses a rewrite of anything
// that has been sent (see utils/documentLifecycle).
const isOrderEditable = computed(
  () => !isEdit.value || isEditable(PURCHASE_ORDER, purchaseOrder),
);

const readOnlyReason = computed(() =>
  frozenReason(PURCHASE_ORDER, purchaseOrder),
);

const totals = computed(() =>
  documentTotals({
    lines: purchaseOrder.lines,
    taxes: availableTaxes.value,
    currency: purchaseOrder.currency,
    baseCurrency: baseCurrency.value,
    exchangeRate: purchaseOrder.exchange_rate,
    unitAmountField: "unit_cost",
  }),
);

// ---- Data ----------------------------------------------------------------

const fetchSettings = async () => {
  try {
    const response = await settingsService.getSettingsList();
    const settings = response.data.settings?.[0];
    if (settings?.default_currency) {
      baseCurrency.value = settings.default_currency;
      if (!isEdit.value) purchaseOrder.currency = settings.default_currency;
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

const fetchAccounts = async () => {
  try {
    // An order is a purchase, so its lines are normally coded to an expense or an
    // asset account. The whole chart is kept as the fallback, so a chart without
    // those types still offers something to choose.
    const response = await accountService.getAccounts({
      per_page: PICKER_PAGE_SIZE,
    });
    const accounts = response.data.accounts || [];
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
    const response = await itemService.getItems({
      per_page: PICKER_PAGE_SIZE,
      purchaseable: true,
    });
    availableItems.value = response.data.items;
  } catch (error) {
    console.error("Failed to fetch items:", error);
  }
};

const fetchPurchaseOrder = async () => {
  if (!isEdit.value) return;

  isLoadingOrder.value = true;
  try {
    const response = await purchaseOrderService.getPurchaseOrder(
      route.params.id,
    );
    (response.data.lines || []).forEach((line) => {
      line.tax_ids = line.taxes ? line.taxes.map((tax) => tax.id) : [];
    });
    Object.assign(purchaseOrder, response.data);
    if (response.data.base_currency) {
      baseCurrency.value = response.data.base_currency;
    }
  } catch (error) {
    console.error("Failed to fetch purchase order:", error);
    alert(apiErrorMessage(error, "Failed to load the purchase order."));
    router.push("/purchase-orders");
  } finally {
    isLoadingOrder.value = false;
    loading.value = false;
  }
};

// ---- Editing -------------------------------------------------------------

// An order is normally placed in the currency its vendor bills in, so picking a
// vendor fills it in. Changing it afterwards is still allowed.
const onVendorChange = () => {
  const vendor = vendors.value.find((v) => v.id === purchaseOrder.vendor_id);
  purchaseOrder.currency = vendor?.currency || baseCurrency.value;
};

watch(
  () => purchaseOrder.currency,
  (currency, previous) => {
    if (isLoadingOrder.value) return;
    if (currency === baseCurrency.value) {
      purchaseOrder.exchange_rate = 1;
    } else if (previous === baseCurrency.value) {
      purchaseOrder.exchange_rate = null;
    }
  },
);

const addLine = () => {
  purchaseOrder.lines.push({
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
  purchaseOrder.lines.splice(index, 1);
};

// A line is only worth sending once it has the four things the API prices it with.
const lineIsComplete = (line) =>
  Boolean(line.description) &&
  Boolean(line.account_id) &&
  Number(line.quantity) > 0 &&
  Number(line.unit_cost) >= 0;

const linePayload = (line) => ({
  description: line.description,
  quantity: line.quantity,
  unit_cost: line.unit_cost,
  account_id: line.account_id,
  item_id: line.item_id || null,
  tax_ids: line.tax_ids || [],
});

// The API owns the status, the number and every total, and refuses an update that
// carries them, so the payload is built field by field.
const orderPayload = () => ({
  vendor_id: purchaseOrder.vendor_id,
  order_date: purchaseOrder.order_date,
  expected_date: purchaseOrder.expected_date || null,
  notes: purchaseOrder.notes || "",
  terms: purchaseOrder.terms || "",
  currency: purchaseOrder.currency,
  exchange_rate: totals.value.hasRate ? purchaseOrder.exchange_rate : null,
  rate_source: purchaseOrder.rate_source,
  rate_date: purchaseOrder.rate_date || null,
  lines: purchaseOrder.lines.map(linePayload),
});

const saveOrder = async () => {
  if (isSubmitting.value) return;
  if (!isOrderEditable.value) return;

  errors.value = {};
  saveError.value = "";
  statusMessage.value = "";

  if (!purchaseOrder.vendor_id) {
    saveError.value = "Choose the vendor this order is placed with.";
    return;
  }

  if (
    purchaseOrder.expected_date &&
    purchaseOrder.expected_date < purchaseOrder.order_date
  ) {
    saveError.value = "The expected date cannot be before the order date.";
    return;
  }

  if (purchaseOrder.lines.some((line) => !lineIsComplete(line))) {
    saveError.value =
      "Every line needs a description, an account, a quantity above zero and a unit cost. Fill in the incomplete line or remove it.";
    return;
  }

  isSubmitting.value = true;
  try {
    if (isEdit.value) {
      await purchaseOrderService.updatePurchaseOrder(
        route.params.id,
        orderPayload(),
      );
    } else {
      await purchaseOrderService.createPurchaseOrder(orderPayload());
    }
    router.push("/purchase-orders");
  } catch (error) {
    console.error("Failed to save purchase order:", error);
    errors.value = fieldErrors(error);
    saveError.value = apiErrorMessage(
      error,
      "Failed to save the purchase order. Please check all fields.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

// ---- Lifecycle -----------------------------------------------------------

const transitions = {
  send: purchaseOrderService.sendPurchaseOrder,
  receive: purchaseOrderService.receivePurchaseOrder,
  cancel: purchaseOrderService.cancelPurchaseOrder,
};

const runAction = async (key) => {
  if (key === "convert") {
    await convert();
    return;
  }

  const action = availableActions(PURCHASE_ORDER, purchaseOrder).find(
    (entry) => entry.key === key,
  );
  if (!action) return;
  if (!confirm(action.confirm(purchaseOrder))) return;

  isSubmitting.value = true;
  statusMessage.value = "";
  saveError.value = "";
  try {
    await transitions[key](route.params.id);
    await fetchPurchaseOrder();
  } catch (error) {
    console.error(`Failed to ${key} purchase order:`, error);
    saveError.value = apiErrorMessage(
      error,
      `Failed to ${key} the purchase order.`,
    );
  } finally {
    isSubmitting.value = false;
  }
};

const convert = async () => {
  const conversion = availableConversion(PURCHASE_ORDER, purchaseOrder);
  if (!conversion) return;
  if (!confirm(conversion.confirm(purchaseOrder))) return;

  isSubmitting.value = true;
  saveError.value = "";
  try {
    const response = await purchaseOrderService.convertPurchaseOrder(
      route.params.id,
    );
    const bill = response.data[conversion.documentKey];
    statusMessage.value = `Purchase order ${purchaseOrder.order_number} was converted into bill ${bill.bill_number}.`;
    router.push(conversion.editPath(bill));
  } catch (error) {
    console.error("Failed to convert purchase order:", error);
    saveError.value = apiErrorMessage(
      error,
      "Failed to convert the purchase order.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

const deleteOrder = async () => {
  if (
    !confirm(
      `Are you sure you want to delete purchase order "${purchaseOrder.order_number}"? Only a draft can be deleted; an order that was sent is cancelled instead.`,
    )
  )
    return;

  isSubmitting.value = true;
  saveError.value = "";
  try {
    await purchaseOrderService.deletePurchaseOrder(route.params.id);
    router.push("/purchase-orders");
  } catch (error) {
    console.error("Failed to delete purchase order:", error);
    saveError.value = apiErrorMessage(
      error,
      "Failed to delete the purchase order.",
    );
  } finally {
    isSubmitting.value = false;
  }
};

// The bar while the order is a draft: Save leads and Cancel leaves, both with
// their word. Printing, the lifecycle steps and the delete are real choices but not
// the one this screen is for, so they fold into the overflow menu.
//
// Once the order has left draft the form is read-only, so the step it can still
// take leads instead, and the rest wait behind the menu.
const navActions = computed(() => {
  const actions = [];

  if (isOrderEditable.value) {
    actions.push(
      ...saveCancelActions({
        onSave: saveOrder,
        onCancel: () => router.push("/purchase-orders"),
        busy: isSubmitting.value,
      }),
    );

    if (isEdit.value) {
      actions.push(printAction(`/purchase-orders/${purchaseOrder.id}/print`));
    }

    availableActions(PURCHASE_ORDER, purchaseOrder).forEach((action) => {
      actions.push({
        // Prefixed because the form's own "Cancel" (leave without saving) is a
        // different action from cancelling the order.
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
        label: "Delete Purchase Order",
        icon: "delete",
        tone: "error",
        menuOnly: true,
        onClick: deleteOrder,
      });
    }

    return actions;
  }

  const leading = leadingAction(PURCHASE_ORDER, purchaseOrder);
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

  actions.push(printAction(`/purchase-orders/${purchaseOrder.id}/print`));

  availableActions(PURCHASE_ORDER, purchaseOrder)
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
    fetchVendors(),
    fetchAccounts(),
    fetchTaxes(),
    fetchItems(),
  ]);

  if (isEdit.value) {
    await fetchPurchaseOrder();
  } else {
    if (expenseAccounts.value.length > 0) {
      purchaseOrder.lines[0].account_id = expenseAccounts.value[0].id;
    }
    loading.value = false;
  }
});
</script>
