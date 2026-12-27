<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <p v-if="errorMessage" class="card text-error text-sm" role="alert">
      {{ errorMessage }}
    </p>

    <TableCard v-if="accounts.length">
      <table class="standard-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Account Number</th>
            <th>Ledger Account</th>
            <th class="text-right">Balance</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="account in accounts"
            :key="account.id"
            class="cursor-pointer hover:bg-primary/8"
            @click="openReconciliation(account.id)"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ account.name }}
              <!--
                A card is the one account here whose balance is what is owed
                rather than what is held, so the row says which it is (M-24).
              -->
              <span v-if="account.kind === 'credit_card'" class="chip ml-2">
                Credit card
              </span>
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ account.account_number || "—" }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ account.account_code }} - {{ account.account_name }}
            </td>
            <td class="whitespace-nowrap font-bold text-right text-on-surface">
              {{ money(account.balance) }}
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <RowActionsMenu :items="rowActions(account)" />
              </div>
            </td>
          </tr>
        </tbody>
      </table>

      <template #footer>
        <TablePagination
          :current-page="currentPage"
          :total-pages="totalPages"
          @change="changePage"
        />
      </template>
    </TableCard>

    <!--
      A first-run screen rather than an empty table: without an account here there
      is nothing to reconcile, so the card says what one is for and where to add
      it.
    -->
    <div v-else-if="!loading" class="card max-w-2xl space-y-4">
      <h2>No bank or card accounts yet</h2>
      <p class="text-sm text-muted">
        An account here points at one ledger account — a bank, cash or savings
        account the money sits in, or the credit card you spend from — and it is
        what a reconciliation compares the institution's statement against. Add
        one for every account you receive a statement for.
      </p>
      <RouterLink to="/bank-accounts/new" class="btn-primary">
        Add a bank or card account
      </RouterLink>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from "vue";
import { RouterLink, useRouter } from "vue-router";
import bankAccountService from "../../services/bankAccountService";
import NavbarActions from "../../components/NavbarActions.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import { apiErrorMessage } from "../../utils/apiErrors";
import { formatMoney } from "../../utils/currencies";
import { useLedgerCurrency } from "../../composables/useLedgerCurrency";

const router = useRouter();

const navActions = [
  {
    key: "new-bank-account",
    label: "New Account",
    icon: "add",
    to: "/bank-accounts/new",
  },
];

const accounts = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const loading = ref(true);
const errorMessage = ref("");

//: The bank account payload carries amounts already in the ledger's currency but
//: not the currency code itself, so they are formatted in the currency the
//: settings row records rather than in a hardcoded one (Q-09).
const { currency: ledgerCurrency, load: loadCurrency } = useLedgerCurrency();
const money = (amount) => formatMoney(amount, ledgerCurrency.value);

const fetchAccounts = async () => {
  loading.value = true;
  try {
    const response = await bankAccountService.getBankAccounts({
      page: currentPage.value,
      per_page: 10,
    });
    accounts.value = response.data.bank_accounts;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
    errorMessage.value = "";
  } catch (error) {
    console.error("Failed to fetch bank accounts:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to load the bank accounts.",
    );
  } finally {
    loading.value = false;
  }
};

// A row opens the reconciliation, which is what the screen is for; editing the
// configuration and deleting it are behind the row's menu.
const rowActions = (account) => [
  {
    label: account.reconciliation_id ? "Continue reconciling" : "Reconcile",
    icon: "balance",
    to: `/bank-accounts/${account.id}/reconcile`,
  },
  {
    label: "Edit",
    icon: "edit",
    to: `/bank-accounts/${account.id}/edit`,
  },
  {
    label: "Delete",
    icon: "delete",
    tone: "error",
    onClick: () => confirmDelete(account),
  },
];

const openReconciliation = (id) => {
  router.push(`/bank-accounts/${id}/reconcile`);
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchAccounts();
};

const confirmDelete = async (account) => {
  if (
    !confirm(`Are you sure you want to delete bank account "${account.name}"?`)
  ) {
    return;
  }

  try {
    await bankAccountService.deleteBankAccount(account.id);
    fetchAccounts();
  } catch (error) {
    // The API refuses while a reconciliation exists; that sentence is the whole
    // point of asking, so it is shown rather than reduced to "failed".
    console.error("Failed to delete bank account:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to delete the bank account.",
    );
  }
};

onMounted(() => {
  loadCurrency();
  fetchAccounts();
});
</script>
