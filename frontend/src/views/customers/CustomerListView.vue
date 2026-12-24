<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <BulkImportModal
      :is-open="showImportModal"
      title="Bulk Import Customers"
      upload-url="/customers/bulk-import"
      :template-fields="[
        'name',
        'primary_contact_name',
        'email',
        'phone',
        'website',
        'billing_address',
        'shipping_address',
      ]"
      @close="showImportModal = false"
      @success="fetchCustomers"
    />

    <!-- Filters -->
    <div class="card grid grid-cols-1 sm:grid-cols-2 gap-6">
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
      <div class="mb-0">
        <label class="form-label">Search by Email</label>
        <input
          v-model="filters.email"
          @input="handleFilter"
          type="text"
          placeholder="Filter by email..."
          class="form-input"
        />
      </div>
    </div>

    <!-- Table -->
    <TableCard>
      <table class="standard-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Primary Contact</th>
            <th>Email</th>
            <th>Phone</th>
            <th class="text-right">Balance</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="customer in customers"
            :key="customer.id"
            @click="editCustomer(customer.id)"
            class="cursor-pointer hover:bg-primary/8"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ customer.name }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ customer.primary_contact_name || "-" }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ customer.email || "-" }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ customer.phone || "-" }}
            </td>
            <td class="whitespace-nowrap font-bold text-right">
              {{ formatMoney(customer.balance, currency) }}
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <button
                  @click.stop="confirmDelete(customer)"
                  class="p-2 hover:bg-primary/8 rounded-full text-error"
                  title="Delete"
                >
                  <span class="material-icons text-[20px]">delete</span>
                </button>
              </div>
            </td>
          </tr>
          <tr v-if="customers.length === 0">
            <td colspan="6" class="px-6 py-10 text-center text-muted">
              No customers found.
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
import customerService from "../../services/customerService";
import BulkImportModal from "../../components/BulkImportModal.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import { formatMoney } from "../../utils/currencies";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";
import { useLedgerCurrency } from "../../composables/useLedgerCurrency";

const router = useRouter();

//: A customer's balance is kept in the ledger's currency, which is the one the
//: settings row records — not a dollar sign the SPA assumes (Q-09).
const { currency, load: loadCurrency } = useLedgerCurrency();

const customers = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const showImportModal = ref(false);

const filters = reactive({
  name: "",
  email: "",
});

// The export is an entry in the bar's "more" menu, and it asks for the same
// filters the list is showing, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: customerService.getCustomers,
  params: filters,
  filename: "customers.csv",
});

const navActions = computed(() => [
  {
    key: "new-customer",
    label: "New Customer",
    icon: "add",
    to: "/customers/new",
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

const editCustomer = (id) => {
  router.push(`/customers/${id}/edit`);
};

const fetchCustomers = async () => {
  try {
    const response = await customerService.getCustomers({
      page: currentPage.value,
      per_page: 10,
      name: filters.name,
      email: filters.email,
    });
    customers.value = response.data.customers;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
  } catch (error) {
    console.error("Failed to fetch customers:", error);
  }
};

const handleFilter = () => {
  currentPage.value = 1;
  fetchCustomers();
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchCustomers();
};

const confirmDelete = async (customer) => {
  if (confirm(`Are you sure you want to delete customer "${customer.name}"?`)) {
    try {
      await customerService.deleteCustomer(customer.id);
      fetchCustomers();
    } catch (error) {
      console.error("Failed to delete customer:", error);
      const message =
        error.response?.data?.message ||
        error.response?.data?.msg ||
        "Failed to delete customer.";
      alert(message);
    }
  }
};

onMounted(() => {
  loadCurrency();
  fetchCustomers();
});
</script>
