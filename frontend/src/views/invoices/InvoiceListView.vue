<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- Filters -->
    <div class="card grid grid-cols-1 md:grid-cols-4 gap-6">
      <div class="mb-0">
        <label class="form-label">Invoice Number</label>
        <input
          v-model="filters.invoice_number"
          @input="handleFilter"
          type="text"
          placeholder="INV-..."
          class="form-input"
        />
      </div>
      <div class="mb-0">
        <label class="form-label">Status</label>
        <select
          v-model="filters.status"
          @change="handleFilter"
          class="form-select"
        >
          <option
            v-for="option in statusOptions"
            :key="option.value"
            :value="option.value"
          >
            {{ option.label }}
          </option>
        </select>
      </div>
      <div class="mb-0">
        <label class="form-label">From Date</label>
        <DateInput
          v-model="filters.start_date"
          placeholder="Any date"
          @input="handleFilter"
        />
      </div>
      <div class="mb-0">
        <label class="form-label">To Date</label>
        <DateInput
          v-model="filters.end_date"
          placeholder="Any date"
          @input="handleFilter"
        />
      </div>
    </div>

    <!-- Table -->
    <TableCard>
      <table class="standard-table">
        <thead>
          <tr>
            <th>Number</th>
            <th>Customer</th>
            <th>Date</th>
            <th>Due Date</th>
            <th class="text-right">Total</th>
            <th>Status</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="invoice in invoices"
            :key="invoice.id"
            @click="editInvoice(invoice.id)"
            class="cursor-pointer hover:bg-primary/8"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ invoice.invoice_number }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ invoice.customer ? invoice.customer.name : "N/A" }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ invoice.issue_date }}
            </td>
            <td class="whitespace-nowrap text-muted">{{ invoice.due_date }}</td>
            <td class="whitespace-nowrap font-bold text-right text-on-surface">
              {{ formatMoney(invoice.total, invoice.base_currency) }}
              <!-- A foreign invoice is listed at what it posts, with the amount
                   the customer was billed underneath. -->
              <div
                v-if="
                  invoice.currency && invoice.currency !== invoice.base_currency
                "
                class="text-xs font-normal text-muted"
              >
                {{ formatMoney(invoice.currency_total, invoice.currency) }}
              </div>
            </td>
            <td class="whitespace-nowrap">
              <StatusPill
                :status="invoice.status"
                :status-classes="invoiceStatusClasses"
              />
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <InvoiceActionButton
                  :invoice="invoice"
                  compact
                  @pay="openPaymentModal(invoice)"
                  @updated="fetchInvoices"
                />
                <RowActionsMenu :items="rowActions(invoice)" />
              </div>
            </td>
          </tr>
          <tr v-if="invoices.length === 0">
            <td colspan="7" class="px-6 py-10 text-center text-muted">
              No invoices found.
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

    <PaymentModal
      :is-open="isPaymentModalOpen"
      :invoice="selectedInvoice"
      @close="isPaymentModalOpen = false"
      @saved="fetchInvoices"
    />
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from "vue";
import { useRouter } from "vue-router";
import invoiceService from "../../services/invoiceService";
import PaymentModal from "../../components/PaymentModal.vue";
import DateInput from "../../components/DateInput.vue";
import StatusPill from "../../components/StatusPill.vue";
import InvoiceActionButton from "../../components/InvoiceActionButton.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import { invoiceStatusClasses } from "../../utils/statusStyles";
import { apiErrorMessage } from "../../utils/apiErrors";
import { formatMoney } from "../../utils/currencies";
import {
  canDelete,
  canVoid,
  voidConfirmation,
} from "../../utils/documentWorkflow";
import {
  ACTIVE_STATUS_FILTER,
  invoiceStatuses,
  resolveStatusFilter,
  statusFilterOptions,
} from "../../utils/statusFilters";

const invoices = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const statusOptions = statusFilterOptions(invoiceStatuses);
const filters = reactive({
  invoice_number: "",
  // Paid and cancelled invoices are finished business, so the list opens on the
  // ones that still need attention.
  status: ACTIVE_STATUS_FILTER,
  start_date: "",
  end_date: "",
});

const isPaymentModalOpen = ref(false);
const selectedInvoice = ref(null);

const navActions = [
  {
    key: "new-invoice",
    label: "New Invoice",
    icon: "add",
    to: "/invoices/new",
  },
];

const router = useRouter();

const openPaymentModal = (invoice) => {
  selectedInvoice.value = invoice;
  isPaymentModalOpen.value = true;
};

const fetchInvoices = async () => {
  try {
    const response = await invoiceService.getInvoices({
      page: currentPage.value,
      per_page: 10,
      ...filters,
      status: resolveStatusFilter(filters.status, invoiceStatuses),
    });
    invoices.value = response.data.invoices;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
  } catch (error) {
    console.error("Failed to fetch invoices:", error);
  }
};

// Row actions live behind the row's "more" menu; the row itself already opens
// the invoice, so no separate edit affordance is needed. Only a draft can be
// deleted — a posted invoice has to be voided, which keeps it and reverses its
// ledger entry.
const rowActions = (invoice) => {
  const actions = [
    { label: "Print", icon: "print", to: `/invoices/${invoice.id}/print` },
  ];

  if (canVoid(invoice)) {
    actions.push({
      label: "Void",
      icon: "block",
      tone: "error",
      onClick: () => voidInvoice(invoice),
    });
  }

  if (canDelete(invoice)) {
    actions.push({
      label: "Delete",
      icon: "delete",
      tone: "error",
      onClick: () => confirmDelete(invoice),
    });
  }

  return actions;
};

const editInvoice = (id) => {
  router.push(`/invoices/${id}/edit`);
};

const handleFilter = () => {
  currentPage.value = 1;
  fetchInvoices();
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchInvoices();
};

const confirmDelete = async (invoice) => {
  if (
    confirm(
      `Are you sure you want to delete invoice "${invoice.invoice_number}"?`,
    )
  ) {
    try {
      await invoiceService.deleteInvoice(invoice.id);
      fetchInvoices();
    } catch (error) {
      console.error("Failed to delete invoice:", error);
      alert(apiErrorMessage(error, "Failed to delete invoice."));
    }
  }
};

const voidInvoice = async (invoice) => {
  if (!confirm(voidConfirmation("invoice", invoice.invoice_number))) return;

  try {
    await invoiceService.voidInvoice(invoice.id);
    fetchInvoices();
  } catch (error) {
    console.error("Failed to void invoice:", error);
    alert(apiErrorMessage(error, "Failed to void invoice."));
  }
};

onMounted(() => {
  fetchInvoices();
});
</script>
