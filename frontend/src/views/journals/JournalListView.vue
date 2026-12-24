<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <BulkImportModal
      :is-open="showImportModal"
      title="Bulk Import Journal Entries"
      upload-url="/journal_entries/bulk-import"
      allow-dry-run
      :template-fields="[
        'date',
        'transaction_type',
        'reference',
        'memo',
        'account_code',
        'debit',
        'credit',
        'description',
        'source_module',
        'source_id',
        'vendor_id',
        'customer_id',
      ]"
      @close="showImportModal = false"
      @success="fetchEntries"
    />

    <!-- Filters -->
    <div class="card flex flex-wrap gap-6">
      <div class="mb-0">
        <label class="form-label">Reference</label>
        <input
          v-model="filters.reference"
          type="text"
          class="form-input"
          placeholder="Search reference..."
        />
      </div>
      <div class="mb-0">
        <label class="form-label">Memo</label>
        <input
          v-model="filters.memo"
          type="text"
          class="form-input"
          placeholder="Search memo..."
        />
      </div>
      <div class="mb-0">
        <label class="form-label">Start Date</label>
        <DateInput v-model="filters.start_date" placeholder="Any date" />
      </div>
      <div class="mb-0">
        <label class="form-label">End Date</label>
        <DateInput v-model="filters.end_date" placeholder="Any date" />
      </div>
      <div class="flex items-end">
        <button @click="fetchEntries" class="btn-secondary">Filter</button>
      </div>
    </div>

    <TableCard>
      <table class="standard-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Type</th>
            <th>Reference</th>
            <th>Memo</th>
            <th class="text-right">Total Amount</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="entry in entries"
            :key="entry.id"
            @click="editEntry(entry.id)"
            class="cursor-pointer hover:bg-primary/8"
          >
            <td class="whitespace-nowrap text-muted">{{ entry.date }}</td>
            <td class="whitespace-nowrap text-muted">
              <span
                class="px-2 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider bg-primary/5 text-primary"
              >
                {{ entry.transaction_type || "Journal Entry" }}
              </span>
            </td>
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ entry.reference }}
            </td>
            <td class="whitespace-nowrap text-muted truncate max-w-xs">
              {{ entry.memo }}
            </td>
            <td class="whitespace-nowrap font-bold text-on-surface text-right">
              {{ formatMoney(calculateTotal(entry), currency) }}
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <RowActionsMenu :items="rowActions(entry)" />
              </div>
            </td>
          </tr>
          <tr v-if="entries.length === 0">
            <td colspan="6" class="px-6 py-10 text-center text-muted">
              No journal entries found.
            </td>
          </tr>
        </tbody>
      </table>

      <template #footer>
        <TablePagination
          :current-page="pagination.current_page"
          :total-pages="pagination.pages"
          @change="changePage"
        />
      </template>
    </TableCard>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from "vue";
import { useRouter } from "vue-router";
import journalService from "../../services/journalService";
import BulkImportModal from "../../components/BulkImportModal.vue";
import DateInput from "../../components/DateInput.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import { formatMoney } from "../../utils/currencies";
import { sumMoney } from "../../utils/money";
import { apiErrorMessage } from "../../utils/apiErrors";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";
import { useLedgerCurrency } from "../../composables/useLedgerCurrency";

const router = useRouter();

const entries = ref([]);
const showImportModal = ref(false);
//: The journal carries no currency of its own: every posting in it is in the
//: ledger's, which is what the settings row records.
const { currency, load: loadCurrency } = useLedgerCurrency();
const filters = ref({
  reference: "",
  memo: "",
  start_date: "",
  end_date: "",
});
const pagination = ref({
  total: 0,
  pages: 0,
  current_page: 1,
  per_page: 10,
});

// The export is an entry in the bar's "more" menu, and it asks for the same
// filters the list is showing, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: journalService.getJournalEntries,
  params: filters,
  filename: "journal_entries.csv",
});

const navActions = computed(() => [
  {
    key: "new-journal-entry",
    label: "New Journal Entry",
    icon: "add",
    to: "/journals/new",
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

const editEntry = (id) => {
  router.push(`/journals/${id}/edit`);
};

const fetchEntries = async () => {
  try {
    const params = {
      ...filters.value,
      page: pagination.value.current_page,
      per_page: pagination.value.per_page,
    };
    const response = await journalService.getJournalEntries(params);
    entries.value = response.data.journal_entries;
    pagination.value.total = response.data.total;
    pagination.value.pages = response.data.pages;
    pagination.value.current_page = response.data.current_page;
  } catch (error) {
    console.error("Failed to fetch journal entries:", error);
  }
};

// The entry's total is its debits added up in the ledger's currency. Summed with
// `roundMoney` rather than plain floats, so the figure in the row is the figure
// the API posts rather than one a cent away from it (Q-08).
const calculateTotal = (entry) =>
  sumMoney(
    (entry.lines || []).map((line) => line.debit),
    currency.value,
  );

// A row opens the entry, so the menu holds only what the row itself cannot do.
// Correcting a posting that has already been reported on is a reversal, not an
// edit: the original stays where it is and a mirror image is posted, which keeps
// both what was reported and what changed visible.
const rowActions = (entry) => [
  {
    label: "Reverse",
    icon: "undo",
    onClick: () => reverseEntry(entry),
  },
  {
    label: "Delete",
    icon: "delete",
    tone: "error",
    onClick: () => confirmDelete(entry.id),
  },
];

const reverseEntry = async (entry) => {
  const confirmed = confirm(
    `Reverse journal entry ${entry.reference || entry.id}? The original entry ` +
      "stays exactly as it is, and a reversing entry that swaps every debit for " +
      "a credit is posted today.",
  );
  if (!confirmed) return;

  try {
    await journalService.reverseJournalEntry(entry.id);
    fetchEntries();
  } catch (error) {
    // Already reversed, dated in a closed period, or posted by the ledger from a
    // document: the API's message says which, so repeat it.
    console.error("Reverse error:", error);
    alert(apiErrorMessage(error, "Failed to reverse journal entry."));
  }
};

const confirmDelete = async (id) => {
  if (confirm("Are you sure you want to delete this journal entry?")) {
    try {
      await journalService.deleteJournalEntry(id);
      fetchEntries();
    } catch (error) {
      // The API refuses a delete it cannot stand behind — an entry the ledger
      // posted from a document or a payment, or one in a closed period — and its
      // message names the reason.
      console.error("Delete error:", error);
      alert(
        apiErrorMessage(
          error,
          "Failed to delete journal entry. It might be linked to other transactions or in a closed period.",
        ),
      );
    }
  }
};

const changePage = (page) => {
  pagination.value.current_page = page;
  fetchEntries();
};

onMounted(() => {
  loadCurrency();
  fetchEntries();
});
</script>
