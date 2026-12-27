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
          <option :value="null" disabled>Select an account</option>
          <option
            v-for="account in statementAccounts"
            :key="account.id"
            :value="account.id"
          >
            {{ account.code }} - {{ account.name
            }}{{ account.subtype ? ` (${account.subtype})` : "" }}
          </option>
        </select>
        <p class="text-xs text-muted mt-1">
          The account the money moves through: a bank, cash or savings account,
          or the credit card whose statement you reconcile. One ledger account
          can only be linked once, so the statement and the balance cannot be
          confused.
        </p>
        <FormFieldError :errors="errors.account_id" />
      </div>

      <!--
        Only a card has one, and the API refuses it anywhere else (M-24). It is
        the ceiling a charge is measured against, so a card without one is simply
        not checked rather than treated as having none to spend.
      -->
      <div v-if="isCreditCard" class="form-group">
        <label class="form-label" for="bank_account_credit_limit">
          Credit Limit
        </label>
        <input
          id="bank_account_credit_limit"
          v-model="form.credit_limit"
          type="number"
          step="0.01"
          min="0"
          class="form-input"
          placeholder="e.g. 5000.00"
        />
        <p class="text-xs text-muted mt-1">
          What the issuer allows the card to owe. A payment that would take the
          balance past it is refused; leave it empty and no ceiling is applied.
        </p>
        <FormFieldError :errors="errors.credit_limit" />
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
import { isCreditCardAccount } from "../../utils/accounts";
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
//: The chart-of-accounts rows a statement can be reconciled against: the bank,
//: cash and savings accounts, and the credit cards (M-24). The API's own
//: `type=payment` filter answers exactly that set, which is also the set a payment
//: may move money through — the same question, asked once.
const statementAccounts = ref([]);

const form = ref({
  name: "",
  account_number: "",
  account_id: null,
  credit_limit: "",
});

//: The account chosen in the select, so the form knows whether this is a card
//: before anything has been saved.
const selectedAccount = computed(() =>
  statementAccounts.value.find(
    (account) => account.id === form.value.account_id,
  ),
);
const isCreditCard = computed(() => isCreditCardAccount(selectedAccount.value));

const fetchStatementAccounts = async () => {
  const response = await accountService.getAccounts({
    type: "payment",
    per_page: PICKER_PAGE_SIZE,
  });
  statementAccounts.value = response.data.accounts;
};

const fetchBankAccount = async () => {
  const response = await bankAccountService.getBankAccount(route.params.id);
  const { name, account_number, account_id, credit_limit } = response.data;
  form.value = {
    name,
    account_number: account_number || "",
    account_id,
    credit_limit: credit_limit ?? "",
  };
};

const load = async () => {
  try {
    await fetchStatementAccounts();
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
    // A bank account has no limit, and the API refuses one rather than storing
    // what nothing reads — so the field is only sent for a card, and sent empty
    // when the person clears it.
    credit_limit: isCreditCard.value
      ? String(form.value.credit_limit ?? "").trim() || null
      : null,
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
