<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <BulkImportModal
      :is-open="showImportModal"
      title="Bulk Import Chart of Accounts"
      upload-url="/accounts/bulk-import"
      :template-fields="[
        'name',
        'code',
        'type',
        'subtype',
        'parent_code',
        'is_active',
      ]"
      @close="showImportModal = false"
      @success="fetchAccounts"
    />

    <!-- Hierarchy View -->
    <TableCard>
      <table class="standard-table">
        <thead>
          <tr>
            <th>Code</th>
            <th>Name</th>
            <th>Type</th>
            <th>Subtype</th>
            <th>Status</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <template v-for="account in rootAccounts" :key="account.id">
            <AccountRow
              :account="account"
              :level="0"
              @refresh="fetchAccounts"
            />
          </template>
          <tr v-if="accounts.length === 0">
            <td colspan="6" class="px-6 py-10 text-center text-muted">
              No accounts found.
            </td>
          </tr>
        </tbody>
      </table>
    </TableCard>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from "vue";
import accountService from "../../services/accountService";
import AccountRow from "./AccountRow.vue";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import BulkImportModal from "../../components/BulkImportModal.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

// The export is an entry in the bar's "more" menu. The chart has no filters, so
// there is nothing to read at press time: the file is the whole chart.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: accountService.getAccounts,
  filename: "accounts.csv",
});

const navActions = computed(() => [
  {
    key: "new-account",
    label: "New Account",
    icon: "add",
    to: "/settings/accounts/new",
  },
  {
    key: "bulk-import",
    label: "Bulk Import",
    icon: "upload_file",
    menuOnly: true,
    onClick: () => {
      showImportModal.value = true;
    },
  },
  exportCsvAction({ onClick: exportCsv, disabled: exportBusy.value }),
]);

const accounts = ref([]);
const showImportModal = ref(false);

const fetchAccounts = async () => {
  try {
    // The hierarchy is built from the whole chart, so this asks for the largest
    // page the API answers with rather than for "everything", which it no longer
    // gives (Q-01). A chart past that size is what the export is for.
    const response = await accountService.getAccounts({
      per_page: PICKER_PAGE_SIZE,
    });
    accounts.value = response.data.accounts;
  } catch (error) {
    console.error("Failed to fetch accounts:", error);
  }
};

const rootAccounts = computed(() => {
  const accountMap = {};
  accounts.value.forEach((acc) => {
    accountMap[acc.id] = { ...acc, children: [] };
  });

  const roots = [];
  accounts.value.forEach((acc) => {
    if (acc.parent_id && accountMap[acc.parent_id]) {
      accountMap[acc.parent_id].children.push(accountMap[acc.id]);
    } else {
      roots.push(accountMap[acc.id]);
    }
  });

  // Sort by code
  const sortAccounts = (list) => {
    list.sort((a, b) => a.code.localeCompare(b.code));
    list.forEach((acc) => {
      if (acc.children.length > 0) {
        sortAccounts(acc.children);
      }
    });
  };

  sortAccounts(roots);
  return roots;
});

onMounted(() => {
  fetchAccounts();
});
</script>
