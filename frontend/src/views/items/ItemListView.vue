<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <BulkImportModal
      :is-open="showImportModal"
      title="Bulk Import Products & Services"
      upload-url="/items/bulk-import"
      :template-fields="[
        'name',
        'description',
        'price',
        'sellable',
        'income_account_code',
        'purchaseable',
        'expense_account_code',
      ]"
      @close="showImportModal = false"
      @success="fetchItems"
    />

    <!-- Filters -->
    <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
      <div class="mb-0">
        <label class="form-label">Search by Name</label>
        <input
          v-model="filters.name"
          @input="handleFilter"
          type="text"
          placeholder="Filter by name..."
          class="form-input"
        />
      </div>
      <div class="flex items-end flex-wrap pb-1 gap-4">
        <label class="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            v-model="filters.sellable"
            @change="handleFilter"
            class="form-checkbox"
          />
          <span class="text-sm font-medium">Sellable</span>
        </label>
        <label class="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            v-model="filters.purchaseable"
            @change="handleFilter"
            class="form-checkbox"
          />
          <span class="text-sm font-medium">Purchaseable</span>
        </label>
      </div>
    </div>

    <!-- Table -->
    <TableCard>
      <table class="standard-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Description</th>
            <th class="text-right">Price</th>
            <th>Status</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in items"
            :key="item.id"
            @click="editItem(item.id)"
            class="cursor-pointer hover:bg-primary/8"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ item.name }}
            </td>
            <td class="truncate max-w-xs text-muted">
              {{ item.description || "-" }}
            </td>
            <td class="whitespace-nowrap text-right">
              {{ formatMoney(item.price, currency) }}
            </td>
            <td class="whitespace-nowrap">
              <span v-if="item.sellable" class="badge-success mr-1"
                >Sellable</span
              >
              <span v-if="item.purchaseable" class="badge-info"
                >Purchaseable</span
              >
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <button
                  @click.stop="confirmDelete(item)"
                  class="p-2 hover:bg-primary/8 rounded-full text-error"
                  title="Delete"
                >
                  <span class="material-icons text-[20px]">delete</span>
                </button>
              </div>
            </td>
          </tr>
          <tr v-if="items.length === 0">
            <td colspan="5" class="px-6 py-10 text-center text-muted">
              No products or services found.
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
import { ref, reactive, computed, onMounted } from "vue";
import { useRouter } from "vue-router";
import itemService from "../../services/itemService";
import BulkImportModal from "../../components/BulkImportModal.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import { formatMoney } from "../../utils/currencies";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";
import { useLedgerCurrency } from "../../composables/useLedgerCurrency";

const router = useRouter();

//: An item's price is in the ledger's currency — the one the settings row
//: records — so it is formatted with it rather than with a dollar sign (Q-09).
const { currency, load: loadCurrency } = useLedgerCurrency();

const items = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const showImportModal = ref(false);
const filters = reactive({
  name: "",
  sellable: false,
  purchaseable: false,
});

const editItem = (id) => {
  router.push(`/items/${id}/edit`);
};

//: What the list and its export both ask for: the filters on screen, and only
//: the flags that are actually set.
const queryParams = () => {
  const params = { name: filters.name };
  if (filters.sellable) params.sellable = true;
  if (filters.purchaseable) params.purchaseable = true;
  return params;
};

// The export is an entry in the bar's "more" menu, and it asks for the same
// filters the list is showing, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: itemService.getItems,
  params: queryParams,
  filename: "items.csv",
});

const navActions = computed(() => [
  {
    key: "new-item",
    label: "New Item",
    icon: "add",
    to: "/items/new",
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

const fetchItems = async () => {
  try {
    const response = await itemService.getItems({
      page: currentPage.value,
      per_page: 10,
      ...queryParams(),
    });
    items.value = response.data.items;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
  } catch (error) {
    console.error("Failed to fetch items:", error);
  }
};

const handleFilter = () => {
  currentPage.value = 1;
  fetchItems();
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchItems();
};

const confirmDelete = async (item) => {
  if (confirm(`Are you sure you want to delete item "${item.name}"?`)) {
    try {
      await itemService.deleteItem(item.id);
      fetchItems();
    } catch (error) {
      console.error("Failed to delete item:", error);
      const message =
        error.response?.data?.message ||
        error.response?.data?.msg ||
        "Failed to delete item.";
      alert(message);
    }
  }
};

onMounted(() => {
  loadCurrency();
  fetchItems();
});
</script>
