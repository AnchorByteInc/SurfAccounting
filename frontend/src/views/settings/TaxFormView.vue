<template>
  <div class="max-w-2xl mx-auto space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <div class="card">
      <!--
        Why the last save was refused. The banner sits at the top rather than under
        the form — Save is in the action bar, so a message appended after the last
        field is one nobody sees — and it scrolls itself into view.
      -->
      <FormAlert
        class="mb-4"
        :message="errorMessage"
        @dismiss="errorMessage = ''"
      />

      <form ref="formRef" @submit.prevent="saveTax" class="space-y-4">
        <div>
          <label class="form-label" for="tax_name">Tax Name</label>
          <input
            id="tax_name"
            v-model="tax.name"
            type="text"
            required
            placeholder="e.g. GST, VAT"
            class="form-input"
          />
          <FormFieldError :errors="errors.name" />
        </div>

        <div>
          <label class="form-label" for="tax_rate">Rate (%)</label>
          <input
            id="tax_rate"
            v-model="ratePercent"
            type="number"
            step="0.000001"
            min="0"
            required
            placeholder="e.g. 8.875"
            class="form-input"
          />
          <p class="text-xs text-muted mt-1">
            Enter the percentage value. 8.875% should be entered as 8.875; the
            rate is stored to six decimals, so a rate like 8.875% is kept
            exactly.
          </p>
          <FormFieldError :errors="errors.rate" />
        </div>

        <div>
          <label class="form-label" for="tax_effective_date">
            Effective date
          </label>
          <DateInput
            id="tax_effective_date"
            v-model="tax.effective_date"
            placeholder="No effective date"
          />
          <p class="text-xs text-muted mt-1">
            The day this rate started to apply. A rate change is recorded as a
            <strong>new</strong> tax with a later effective date — an existing
            tax's rate is fixed once a posted document uses it, so the documents
            already reported keep the rate they were posted at.
          </p>
          <FormFieldError :errors="errors.effective_date" />
        </div>

        <div>
          <label class="form-label" for="tax_description">Description</label>
          <textarea
            id="tax_description"
            v-model="tax.description"
            rows="3"
            placeholder="Optional description"
            class="form-input"
          ></textarea>
          <FormFieldError :errors="errors.description" />
        </div>

        <div class="flex items-center gap-2">
          <input
            v-model="tax.is_active"
            type="checkbox"
            id="is_active"
            class="w-4 h-4 text-primary rounded border-divider focus:ring-primary"
          />
          <label for="is_active" class="form-label mb-0">Active</label>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label class="form-label">Asset Account (for billing)</label>
            <select v-model="tax.asset_account_id" class="form-select">
              <option :value="null">None (Use Default)</option>
              <option
                v-for="acc in assetAccounts"
                :key="acc.id"
                :value="acc.id"
              >
                {{ acc.code }} - {{ acc.name }}
              </option>
            </select>
            <p class="text-xs text-muted mt-1">
              GL account for recoverable tax from vendor bills.
            </p>
            <FormFieldError :errors="errors.asset_account_id" />
          </div>

          <div>
            <label class="form-label">Liability Account (for invoicing)</label>
            <select v-model="tax.liability_account_id" class="form-select">
              <option :value="null">None (Use Default)</option>
              <option
                v-for="acc in liabilityAccounts"
                :key="acc.id"
                :value="acc.id"
              >
                {{ acc.code }} - {{ acc.name }}
              </option>
            </select>
            <p class="text-xs text-muted mt-1">
              GL account for tax payable from customer invoices.
            </p>
            <FormFieldError :errors="errors.liability_account_id" />
          </div>
        </div>
      </form>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import taxService from "../../services/taxService";
import accountService from "../../services/accountService";
import DateInput from "../../components/DateInput.vue";
import FormAlert from "../../components/FormAlert.vue";
import FormFieldError from "../../components/FormFieldError.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { apiErrorMessage, fieldErrors } from "../../utils/apiErrors";
import { submitForm } from "../../utils/forms";
import { saveCancelActions } from "../../utils/navActions";
import { percentToRate, rateToPercent } from "../../utils/money";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";

const route = useRoute();
const router = useRouter();

const isEdit = computed(() => !!route.params.id);
const submitting = ref(false);
//: The form element, so Save in the action bar submits it — and the browser's own
//: `required` checks still run.
const formRef = ref(null);
const accounts = ref([]);
const errors = ref({});
const errorMessage = ref("");

const assetAccounts = computed(() =>
  accounts.value.filter((a) => a.type === "Asset"),
);
const liabilityAccounts = computed(() =>
  accounts.value.filter((a) => a.type === "Liability"),
);

const tax = ref({
  name: "",
  description: "",
  is_active: true,
  // A new rate starts applying today; an existing one keeps the day it was given.
  effective_date: new Date().toISOString().split("T")[0],
  asset_account_id: null,
  liability_account_id: null,
});

// The rate as the user sees it: a percentage. It is kept as text and converted
// only on save, so 8.875% round-trips as 8.875 and 0.08875 — never through a
// float, which is what used to turn it into 8.87.
const ratePercent = ref("0");

const fetchTax = async () => {
  if (!isEdit.value) return;
  try {
    const response = await taxService.getTax(route.params.id);
    tax.value = {
      name: response.data.name ?? "",
      description: response.data.description ?? "",
      is_active: response.data.is_active ?? true,
      effective_date: response.data.effective_date ?? "",
      asset_account_id: response.data.asset_account_id ?? null,
      liability_account_id: response.data.liability_account_id ?? null,
    };
    ratePercent.value = rateToPercent(response.data.rate);
  } catch (error) {
    console.error("Failed to fetch tax:", error);
    errorMessage.value = apiErrorMessage(error, "Failed to load tax data.");
  }
};

const taxPayload = () => ({
  name: tax.value.name,
  rate: percentToRate(ratePercent.value),
  description: tax.value.description || null,
  is_active: tax.value.is_active,
  effective_date: tax.value.effective_date || null,
  asset_account_id: tax.value.asset_account_id,
  liability_account_id: tax.value.liability_account_id,
});

const saveTax = async () => {
  errors.value = {};
  errorMessage.value = "";

  const payload = taxPayload();
  if (payload.rate === null) {
    errors.value = { rate: ["Enter the rate as a percentage, e.g. 8.875."] };
    return;
  }

  submitting.value = true;
  try {
    if (isEdit.value) {
      await taxService.updateTax(route.params.id, payload);
    } else {
      await taxService.createTax(payload);
    }
    router.push("/settings/taxes");
  } catch (error) {
    console.error("Failed to save tax:", error);
    // A rate change on a tax a posted document already carries comes back as
    // `{"rate": ["..."]}`; it belongs under the rate field, not in an alert.
    errors.value = fieldErrors(error);
    if (Object.keys(errors.value).length === 0) {
      errorMessage.value = apiErrorMessage(error, "Failed to save tax.");
    }
  } finally {
    submitting.value = false;
  }
};

const fetchAccounts = async () => {
  try {
    const response = await accountService.getAccounts({
      per_page: PICKER_PAGE_SIZE,
    });
    accounts.value = response.data.accounts;
  } catch (error) {
    console.error("Failed to fetch accounts:", error);
  }
};

onMounted(() => {
  fetchTax();
  fetchAccounts();
});

// Save leads the bar and Cancel leaves, both with their word — the same pair every
// other form offers.
const navActions = computed(() =>
  saveCancelActions({
    onSave: submitForm(formRef),
    onCancel: () => router.push("/settings/taxes"),
    busy: submitting.value,
  }),
);
</script>
