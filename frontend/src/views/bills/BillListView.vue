<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- Filters -->
    <div class="card grid grid-cols-1 md:grid-cols-4 gap-6">
      <div class="mb-0">
        <label class="form-label">Bill Number</label>
        <input
          v-model="filters.bill_number"
          @input="handleFilter"
          type="text"
          placeholder="BILL-..."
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
            <th>Vendor</th>
            <th>Date</th>
            <th>Due Date</th>
            <th class="text-right">Total</th>
            <th class="text-right">Balance</th>
            <th>Status</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="bill in bills"
            :key="bill.id"
            @click="editBill(bill.id)"
            class="cursor-pointer hover:bg-primary/8"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ bill.bill_number }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ bill.vendor ? bill.vendor.name : "N/A" }}
            </td>
            <td class="whitespace-nowrap text-muted">{{ bill.issue_date }}</td>
            <td class="whitespace-nowrap text-muted">{{ bill.due_date }}</td>
            <td class="whitespace-nowrap font-bold text-right text-on-surface">
              {{ formatMoney(bill.total, bill.base_currency) }}
              <!-- A foreign bill is listed at what it will post, with the amount
                   the vendor asked for underneath. -->
              <div
                v-if="bill.currency && bill.currency !== bill.base_currency"
                class="text-xs font-normal text-muted"
              >
                {{ formatMoney(bill.currency_total, bill.currency) }}
              </div>
            </td>
            <td class="whitespace-nowrap font-bold text-right text-on-surface">
              {{ formatMoney(bill.balance, bill.base_currency) }}
            </td>
            <td class="whitespace-nowrap">
              <StatusPill
                :status="bill.status"
                :status-classes="billStatusClasses"
              />
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <button
                  v-if="bill.status !== 'draft' && Number(bill.balance) > 0"
                  @click.stop="openPaymentModal(bill)"
                  class="p-2 hover:bg-primary/8 rounded-full text-green-600"
                  title="Pay"
                >
                  <span class="material-icons text-[20px]">payments</span>
                </button>
                <RowActionsMenu :items="rowActions(bill)" />
              </div>
            </td>
          </tr>
          <tr v-if="bills.length === 0">
            <td colspan="8" class="px-6 py-10 text-center text-muted">
              No bills found.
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
    <VendorPaymentModal
      :is-open="isPaymentModalOpen"
      :bill="selectedBill"
      @close="isPaymentModalOpen = false"
      @saved="fetchBills"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from "vue";
import { useRouter } from "vue-router";
import billService from "../../services/billService";
import VendorPaymentModal from "../../components/VendorPaymentModal.vue";
import DateInput from "../../components/DateInput.vue";
import StatusPill from "../../components/StatusPill.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import { billStatusClasses } from "../../utils/statusStyles";
import { formatMoney } from "../../utils/currencies";
import { apiErrorMessage, blobErrorMessage } from "../../utils/apiErrors";
import { filenameFromDisposition, saveBlob } from "../../utils/download";
import {
  canDelete,
  canVoid,
  voidConfirmation,
} from "../../utils/documentWorkflow";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import {
  ACTIVE_STATUS_FILTER,
  billStatuses,
  resolveStatusFilter,
  statusFilterOptions,
} from "../../utils/statusFilters";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

const bills = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const statusOptions = statusFilterOptions(billStatuses);
const filters = reactive({
  bill_number: "",
  // Paid and cancelled bills are finished business, so the list opens on the
  // ones that still need attention.
  status: ACTIVE_STATUS_FILTER,
  start_date: "",
  end_date: "",
});

const router = useRouter();

const isPaymentModalOpen = ref(false);
const selectedBill = ref(null);

const openPaymentModal = (bill) => {
  selectedBill.value = bill;
  isPaymentModalOpen.value = true;
};

//: What the list and its export both ask for: the filters on screen, with the
//: status group resolved into the statuses the API matches.
const queryParams = () => ({
  ...filters,
  status: resolveStatusFilter(filters.status, billStatuses),
});

// The export is an entry in the bar's "more" menu, and it asks for the same
// filters the list is showing, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: billService.getBills,
  params: queryParams,
  filename: "bills.csv",
});

const navActions = computed(() => [
  {
    key: "new-bill",
    label: "New Bill",
    icon: "add",
    to: "/bills/new",
  },
  exportCsvAction({ onClick: exportCsv, disabled: exportBusy.value }),
]);

const fetchBills = async () => {
  try {
    const response = await billService.getBills({
      page: currentPage.value,
      per_page: 10,
      ...queryParams(),
    });
    bills.value = response.data.bills;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
  } catch (error) {
    console.error("Failed to fetch bills:", error);
  }
};

// Row actions live behind the row's "more" menu; the row itself already opens
// the bill, so no separate edit affordance is needed. Only a draft can be
// deleted — a posted bill has to be voided, which keeps it and reverses its
// ledger entry.
const rowActions = (bill) => {
  // The API's own rendering of the bill is always available, whatever state the
  // document is in: a voided bill is still the paper the vendor sent.
  const actions = [
    {
      label: "Download PDF",
      icon: "picture_as_pdf",
      onClick: () => downloadPdf(bill),
    },
    { label: "Print", icon: "print", to: `/bills/${bill.id}/print` },
  ];

  if (canVoid(bill)) {
    actions.push({
      label: "Void",
      icon: "block",
      tone: "error",
      onClick: () => voidBill(bill),
    });
  }

  if (canDelete(bill)) {
    actions.push({
      label: "Delete",
      icon: "delete",
      tone: "error",
      onClick: () => confirmDelete(bill),
    });
  }

  return actions;
};

const editBill = (id) => {
  router.push(`/bills/${id}/edit`);
};

// The API's own rendering of the bill, saved through the blob helper. A refused
// download reports the API's sentence rather than failing silently.
const downloadPdf = async (bill) => {
  try {
    const response = await billService.getBillPdf(bill.id);
    saveBlob(
      response.data,
      filenameFromDisposition(response.headers?.["content-disposition"]) ||
        `${bill.bill_number}.pdf`,
    );
  } catch (error) {
    console.error("Failed to download bill:", error);
    alert(await blobErrorMessage(error, "The bill could not be downloaded."));
  }
};

const handleFilter = () => {
  currentPage.value = 1;
  fetchBills();
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchBills();
};

const confirmDelete = async (bill) => {
  if (confirm(`Are you sure you want to delete bill "${bill.bill_number}"?`)) {
    try {
      await billService.deleteBill(bill.id);
      fetchBills();
    } catch (error) {
      console.error("Failed to delete bill:", error);
      alert(apiErrorMessage(error, "Failed to delete bill."));
    }
  }
};

const voidBill = async (bill) => {
  if (!confirm(voidConfirmation("bill", bill.bill_number))) return;

  try {
    await billService.voidBill(bill.id);
    fetchBills();
  } catch (error) {
    // The API refuses a bill that still has payments recorded against it, and
    // its message says so — repeat that instead of a generic failure.
    console.error("Failed to void bill:", error);
    alert(apiErrorMessage(error, "Failed to void bill."));
  }
};

onMounted(() => {
  fetchBills();
});
</script>
