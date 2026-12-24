<template>
  <div class="max-w-2xl mx-auto space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!--
      Why the last save was refused. The banner sits at the top rather than under
      the form — Save is in the action bar, so a message appended after the last
      field is one nobody sees — and it scrolls itself into view.
    -->
    <FormAlert :message="errorMessage" @dismiss="errorMessage = ''" />

    <form ref="formRef" @submit.prevent="handleSubmit" class="card space-y-6">
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-6">
        <div class="form-group">
          <label class="form-label" for="account_code">Code *</label>
          <input
            id="account_code"
            v-model="form.code"
            type="text"
            required
            class="form-input"
            placeholder="e.g. 1000"
          />
          <FormFieldError :errors="errors.code" />
        </div>
        <div class="form-group">
          <label class="form-label" for="account_name">Name *</label>
          <input
            id="account_name"
            v-model="form.name"
            type="text"
            required
            class="form-input"
            placeholder="Account name"
          />
          <FormFieldError :errors="errors.name" />
        </div>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-6">
        <div class="form-group">
          <label class="form-label" for="account_type">Type *</label>
          <select
            id="account_type"
            v-model="form.type"
            required
            class="form-select"
          >
            <option value="" disabled>Select Type</option>
            <option v-for="type in accountTypes" :key="type" :value="type">
              {{ type }}
            </option>
          </select>
          <p class="text-xs text-muted mt-1">
            An account's type decides which statement its balance lands on, so
            it can only be changed while the account has no postings.
          </p>
          <FormFieldError :errors="errors.type" />
        </div>
        <div class="form-group">
          <label class="form-label" for="account_subtype">Subtype</label>
          <input
            id="account_subtype"
            v-model="form.subtype"
            type="text"
            class="form-input"
            placeholder="e.g. Bank, Accounts Receivable"
          />
          <FormFieldError :errors="errors.subtype" />
        </div>
      </div>

      <div class="form-group">
        <label class="form-label" for="account_cash_flow_category">
          Cash Flow Category
        </label>
        <select
          id="account_cash_flow_category"
          v-model="form.cash_flow_category"
          class="form-select"
          :disabled="cashFlowIsFixed"
        >
          <option
            v-for="option in cashFlowOptions"
            :key="option.label"
            :value="option.value"
          >
            {{ option.label }}
          </option>
        </select>
        <p v-if="cashFlowIsFixed" class="text-xs text-muted mt-1">
          A {{ form.type.toLowerCase() }} account is always operating: revenue
          and expenses are net income, which the statement of cash flows reports
          in its operating section. The choice is not offered for this type.
        </p>
        <p v-else class="text-xs text-muted mt-1">
          Which section of the statement of cash flows this account's movements
          belong in. Left to derive, the type and subtype decide it — a bank
          account is cash, a loan is financing, and most others are operating.
        </p>
        <FormFieldError :errors="errors.cash_flow_category" />
      </div>

      <div class="form-group">
        <label class="form-label" for="account_parent">Parent Account</label>
        <select
          id="account_parent"
          v-model="form.parent_id"
          class="form-select"
        >
          <option :value="null">None (Root)</option>
          <option v-for="acc in availableParents" :key="acc.id" :value="acc.id">
            {{ acc.code }} - {{ acc.name }}
          </option>
        </select>
        <FormFieldError :errors="errors.parent_id" />
      </div>

      <!-- The system flag protects the accounts the application itself posts to
           (A/R, A/P, the FX accounts). The API sets it and ignores it on write,
           so it is reported here rather than offered as a switch. -->
      <div class="flex flex-wrap items-center gap-x-8 gap-y-3">
        <div class="flex items-center space-x-3">
          <label class="switch">
            <input type="checkbox" v-model="form.is_active" />
            <span class="slider"></span>
          </label>
          <span class="form-label mb-0">Active</span>
        </div>
        <p v-if="isSystem" class="text-xs text-muted">
          <span class="badge badge-primary">System account</span>
          This account is used by the ledger itself and cannot be deleted.
        </p>
      </div>
    </form>
  </div>
</template>

<script setup>
import { ref, onMounted, computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import accountService from "../../services/accountService";
import FormAlert from "../../components/FormAlert.vue";
import FormFieldError from "../../components/FormFieldError.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { apiErrorMessage, fieldErrors } from "../../utils/apiErrors";
import { submitForm } from "../../utils/forms";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { saveCancelActions } from "../../utils/navActions";

const route = useRoute();
const router = useRouter();

const isEdit = computed(() => !!route.params.id);
const submitting = ref(false);
//: The form element, so Save in the action bar submits it — and the browser's own
//: `required` checks still run.
const formRef = ref(null);
const errors = ref({});
const errorMessage = ref("");
const accounts = ref([]);
//: `is_system` is the API's to set; the form only reports it.
const isSystem = ref(false);

const accountTypes = ["Asset", "Liability", "Equity", "Revenue", "Expense"];

//: The statement-of-cash-flows sections an account may be pinned to. `null` is
//: the first choice on purpose: the statement derives the section from the
//: account's type and subtype, which is right for all but a handful of accounts.
const cashFlowOptions = [
  { value: null, label: "Derive from type and subtype" },
  { value: "cash", label: "Cash and cash equivalents" },
  { value: "operating", label: "Operating" },
  { value: "investing", label: "Investing" },
  { value: "financing", label: "Financing" },
];

const form = ref({
  code: "",
  name: "",
  type: "",
  subtype: "",
  cash_flow_category: null,
  parent_id: null,
  is_active: true,
});

//: Revenue and expense accounts *are* net income, which the statement reports in
//: its operating section; the API always answers `operating` for them whatever
//: the column holds, so pinning one elsewhere is not offered here either.
const cashFlowIsFixed = computed(() =>
  ["Revenue", "Expense"].includes(form.value.type),
);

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

const availableParents = computed(() => {
  if (!isEdit.value) return accounts.value;
  // Prevent selecting itself or its children as parent (simplified: just prevent itself)
  return accounts.value.filter((acc) => acc.id !== parseInt(route.params.id));
});

const fetchAccount = async () => {
  if (!isEdit.value) return;
  try {
    const response = await accountService.getAccount(route.params.id);
    const {
      code,
      name,
      type,
      subtype,
      cash_flow_category,
      parent_id,
      is_active,
      is_system,
    } = response.data;
    form.value = {
      code,
      name,
      type,
      subtype: subtype || "",
      cash_flow_category: cash_flow_category || null,
      parent_id: parent_id || null,
      is_active,
    };
    isSystem.value = is_system || false;
  } catch (error) {
    console.error("Failed to fetch account:", error);
    errorMessage.value = apiErrorMessage(error, "Failed to load account data.");
  }
};

const handleSubmit = async () => {
  submitting.value = true;
  errors.value = {};
  errorMessage.value = "";

  // Create a copy of form to send
  const payload = { ...form.value };

  try {
    if (isEdit.value) {
      await accountService.updateAccount(route.params.id, payload);
    } else {
      await accountService.createAccount(payload);
    }
    router.push("/settings/accounts");
  } catch (error) {
    console.error("Failed to save account:", error);
    // Field messages are shown next to their input — a `type` change on an
    // account that already has postings comes back as `{"type": ["..."]}` — and
    // a failure that names no field has to be told instead of silently dropped.
    errors.value = fieldErrors(error);
    if (Object.keys(errors.value).length === 0) {
      errorMessage.value = apiErrorMessage(
        error,
        "An error occurred while saving.",
      );
    }
  } finally {
    submitting.value = false;
  }
};

onMounted(() => {
  fetchAccounts();
  fetchAccount();
});

// Save leads the bar and Cancel leaves, both with their word — the same pair every
// other form offers.
const navActions = computed(() =>
  saveCancelActions({
    onSave: submitForm(formRef),
    onCancel: () => router.push("/settings/accounts"),
    busy: submitting.value,
  }),
);
</script>
