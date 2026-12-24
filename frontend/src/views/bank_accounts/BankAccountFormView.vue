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
          <label class="form-label" for="bank_account_name">Name *</label>
          <input
            id="bank_account_name"
            v-model="form.name"
            type="text"
            required
            class="form-input"
            placeholder="e.g. Business Checking"
          />
          <FormFieldError :errors="errors.name" />
        </div>
        <div class="form-group">
          <label class="form-label" for="bank_account_number">
            Account Number
          </label>
          <input
            id="bank_account_number"
            v-model="form.account_number"
            type="text"
            class="form-input"
            placeholder="e.g. 123-456"
          />
          <FormFieldError :errors="errors.account_number" />
        </div>
      </div>

      <div class="form-group">
        <label class="form-label" for="bank_account_ledger">
          Ledger Account *
        </label>
        <select
          id="bank_account_ledger"
          v-model="form.account_id"
          required
          class="form-select"
        >
          <option :value="null" disabled>Select an asset account</option>
          <option
            v-for="account in assetAccounts"
            :key="account.id"
            :value="account.id"
          >
            {{ account.code }} - {{ account.name
            }}{{ account.subtype ? ` (${account.subtype})` : "" }}
          </option>
        </select>
        <p class="text-xs text-muted mt-1">
          The asset account the money sits in. A reconciliation compares the
          bank's statement with that account's ledger balance, so only asset
          accounts are offered — and one account holds one bank account.
        </p>
        <FormFieldError :errors="errors.account_id" />
      </div>
    </form>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import bankAccountService from "../../services/bankAccountService";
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
const assetAccounts = ref([]);

const form = ref({
  name: "",
  account_number: "",
  account_id: null,
});

const fetchAssetAccounts = async () => {
  // Only an asset account can back a bank account: the reconciliation compares
  // the statement with that account's ledger balance, and a liability's balance
  // is not money in the bank.
  const response = await accountService.getAccounts({
    type: "asset",
    per_page: PICKER_PAGE_SIZE,
  });
  assetAccounts.value = response.data.accounts;
};

const fetchBankAccount = async () => {
  const response = await bankAccountService.getBankAccount(route.params.id);
  const { name, account_number, account_id } = response.data;
  form.value = {
    name,
    account_number: account_number || "",
    account_id,
  };
};

const load = async () => {
  try {
    await fetchAssetAccounts();
    if (isEdit.value) await fetchBankAccount();
  } catch (error) {
    console.error("Failed to load the bank account:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to load the bank account.",
    );
  }
};

const handleSubmit = async () => {
  submitting.value = true;
  errors.value = {};
  errorMessage.value = "";

  const payload = {
    name: form.value.name,
    account_number: form.value.account_number || null,
    account_id: form.value.account_id,
  };

  try {
    if (isEdit.value) {
      await bankAccountService.updateBankAccount(route.params.id, payload);
    } else {
      await bankAccountService.createBankAccount(payload);
    }
    router.push("/bank-accounts");
  } catch (error) {
    console.error("Failed to save bank account:", error);
    // A refused ledger account comes back as `{"account_id": ["..."]}`, so it is
    // shown next to the select; anything that names no field is told instead of
    // silently dropped.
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

onMounted(load);

// Save leads the bar and Cancel leaves, both with their word — the same pair every
// other form offers.
const navActions = computed(() =>
  saveCancelActions({
    onSave: submitForm(formRef),
    onCancel: () => router.push("/bank-accounts"),
    busy: submitting.value,
  }),
);
</script>
