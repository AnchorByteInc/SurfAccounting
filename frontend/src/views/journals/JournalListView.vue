<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <BulkImportModal
      :is-open="showImportModal"
      title="Bulk Import Journal Entries"
      upload-url="/journal_entries/bulk-import"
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
              {{ formatCurrency(calculateTotal(entry)) }}
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <button
                  @click.stop="confirmDelete(entry.id)"
                  class="p-2 hover:bg-primary/8 rounded-full text-error"
                  title="Delete"
                >
                  <span class="material-icons text-[20px]">delete</span>
                </button>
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
          :current-page="currentPage"
          :total-pages="totalPages"
          @change="changePage"
        />
      </template>
    </TableCard>
  </div>
</template>

<script setup>
import { ref, onMounted } from "vue";
import { useRouter } from "vue-router";
import journalService from "../../services/journalService";
import BulkImportModal from "../../components/BulkImportModal.vue";
import DateInput from "../../components/DateInput.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";

const router = useRouter();

const navActions = [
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
    onClick: () => {
      showImportModal.value = true;
    },
  },
];

const entries = ref([]);
const showImportModal = ref(false);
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

const calculateTotal = (entry) => {
  if (!entry.lines) return 0;
  return entry.lines.reduce(
    (sum, line) => sum + parseFloat(line.debit || 0),
    0,
  );
};

const formatCurrency = (amount) => {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
  }).format(amount);
};

const confirmDelete = async (id) => {
  if (confirm("Are you sure you want to delete this journal entry?")) {
    try {
      await journalService.deleteJournalEntry(id);
      fetchEntries();
    } catch (error) {
      const message =
        error.response?.data?.message ||
        error.response?.data?.msg ||
        "Failed to delete journal entry. It might be linked to other transactions or in a closed period.";
      alert(message);
      console.error("Delete error:", error);
    }
  }
};

const changePage = (page) => {
  pagination.value.current_page = page;
  fetchEntries();
};

const prevPage = () => {
  if (pagination.value.current_page > 1) {
    pagination.value.current_page--;
    fetchEntries();
  }
};

const nextPage = () => {
  if (pagination.value.current_page < pagination.value.pages) {
    pagination.value.current_page++;
    fetchEntries();
  }
};

onMounted(() => {
  fetchEntries();
});
</script>
