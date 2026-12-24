<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <p v-if="errorMessage" class="card text-error text-sm" role="alert">
      {{ errorMessage }}
    </p>

    <div class="card space-y-6">
      <!--
        One register for both sides of the cash book: a receipt settles what a
        customer owes, a vendor payment settles what a vendor is owed, and they
        are the same screen with a different party.
      -->
      <div
        class="inline-flex self-start rounded-full bg-primary/8 p-1"
        role="tablist"
        aria-label="Payments register"
      >
        <button
          v-for="option in sideOptions"
          :key="option.value"
          type="button"
          role="tab"
          :aria-selected="side === option.value"
          class="h-[36px] rounded-full px-4 text-sm font-bold transition-colors"
          :class="
            side === option.value
              ? 'bg-primary text-white'
              : 'text-muted hover:bg-primary/8'
          "
          @click="changeSide(option.value)"
        >
          {{ option.label }}
        </button>
      </div>

      <!-- Filters -->
      <div class="grid grid-cols-1 md:grid-cols-4 gap-6">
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
        <div class="mb-0">
          <label class="form-label">{{ partyLabel }}</label>
          <select
            v-model="filters.party_id"
            @change="handleFilter"
            class="form-select"
          >
            <option :value="null">All {{ partyPlural }}</option>
            <option v-for="party in parties" :key="party.id" :value="party.id">
              {{ party.name }}
            </option>
          </select>
        </div>
        <div class="mb-0 flex items-center gap-3">
          <label class="switch">
            <input
              type="checkbox"
              v-model="filters.unapplied"
              @change="handleFilter"
            />
            <span class="slider"></span>
          </label>
          <span class="form-label mb-0">Unapplied only</span>
        </div>
      </div>
    </div>

    <!-- Table -->
    <TableCard v-if="payments.length">
      <table class="standard-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>{{ partyLabel }}</th>
            <th>Document</th>
            <th>Method</th>
            <th>Account</th>
            <th class="text-right">Amount</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="payment in payments" :key="payment.id">
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ payment.date }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ partyName(payment) }}
            </td>
            <td class="whitespace-nowrap text-muted">
              <!-- Money that settles nothing yet: a deposit, or a prepayment to a
                   vendor, waiting to be applied to a document. -->
              <span v-if="payment.is_unapplied" class="chip">Unapplied</span>
              <template v-else>{{ documentNumber(payment) }}</template>
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ payment.method || "—" }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ accountLabel(payment.account_id) }}
            </td>
            <td class="whitespace-nowrap font-bold text-right text-on-surface">
              {{ formatMoney(payment.amount, baseCurrency) }}
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <RowActionsMenu :items="rowActions(payment)" />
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

    <div v-else-if="!loading" class="card max-w-2xl space-y-4">
      <h2>
        No {{ side === "customer" ? "receipts" : "vendor payments" }} found
      </h2>
      <p class="text-sm text-muted">
        A receipt records money a customer has paid you and settles the invoice
        it was for; recorded without an invoice it stays an unapplied credit
        until you apply it. A vendor payment is the same on the other side of
        the books.
      </p>
      <button
        type="button"
        class="btn-primary self-start"
        @click="openRecordModal"
      >
        {{
          side === "customer" ? "Record a receipt" : "Record a vendor payment"
        }}
      </button>
    </div>

    <!--
      Applying an unapplied payment: the money is already in the ledger, so the
      only thing left to choose is the document of that party it settles.
    -->
    <div v-if="applyTarget" class="modal-backdrop" @click="closeApply">
      <div class="modal-container" @click.stop>
        <h2 class="mb-2">Apply this payment</h2>
        <p class="text-sm text-muted">
          {{ formatMoney(applyTarget.amount, baseCurrency) }} recorded on
          {{ applyTarget.date }} settles no document yet. Pick the
          {{ side === "customer" ? "invoice" : "bill" }} of this
          {{ partyLabel.toLowerCase() }} it was for.
        </p>

        <p v-if="applyLoading" class="mt-6 text-sm text-muted">
          Loading {{ side === "customer" ? "invoices" : "bills" }}…
        </p>
        <ul v-else-if="applyDocuments.length" class="mt-6 space-y-3">
          <li
            v-for="document in applyDocuments"
            :key="document.id"
            class="flex flex-wrap items-center justify-between gap-3 rounded-[10px] bg-background p-4"
          >
            <div>
              <p class="font-bold text-on-surface">
                {{ documentLabel(document) }}
              </p>
              <p class="text-xs text-muted">
                {{ document.issue_date }} · balance
                {{ formatMoney(document.balance, baseCurrency) }}
              </p>
            </div>
            <button
              type="button"
              class="btn-primary py-1 px-4"
              :disabled="isApplying"
              @click="applyToDocument(document)"
            >
              Apply
            </button>
          </li>
        </ul>
        <p v-else class="mt-6 text-sm text-muted">
          This {{ partyLabel.toLowerCase() }} has no posted
          {{ side === "customer" ? "invoice" : "bill" }} with anything left on
          it, so there is nothing to apply the money to yet.
        </p>

        <p
          v-if="applyError"
          class="mt-4 rounded-lg bg-error/10 p-4 text-sm font-bold text-error"
          role="alert"
        >
          {{ applyError }}
        </p>

        <div class="mt-6 flex justify-end">
          <button type="button" class="btn-secondary" @click="closeApply">
            Cancel
          </button>
        </div>
      </div>
    </div>

    <!--
      Only the fields that describe how a payment was made can be corrected: the
      amount, the date, the account and the document it settles are already in
      the ledger. Anything else is a delete and a fresh payment.
    -->
    <div v-if="editTarget" class="modal-backdrop" @click="closeEdit">
      <div class="modal-container" @click.stop>
        <form @submit.prevent="saveEdit">
          <h2 class="mb-2">Edit payment</h2>
          <p class="text-sm text-muted">
            The amount, the date, the account and the document are fixed once
            the payment is posted. To change one of those, delete the payment
            and record it again.
          </p>

          <div class="mt-6 space-y-4">
            <div class="form-group">
              <label class="form-label">Payment Method</label>
              <select v-model="editForm.method" required class="form-select">
                <option value="Cash">Cash</option>
                <option value="Check">Check</option>
                <option value="Credit Card">Credit Card</option>
                <option value="Bank Transfer">Bank Transfer</option>
              </select>
            </div>
            <!-- Only a vendor payment carries a reference: the bank or card
                 transaction it settles. -->
            <div v-if="side === 'vendor'" class="form-group">
              <label class="form-label">Reference / Memo</label>
              <input
                v-model="editForm.reference"
                type="text"
                class="form-input"
                placeholder="Check #, statement line, etc."
              />
            </div>
          </div>

          <p
            v-if="editError"
            class="mt-4 rounded-lg bg-error/10 p-4 text-sm font-bold text-error"
            role="alert"
          >
            {{ editError }}
          </p>

          <div class="mt-6 flex flex-col gap-4 sm:flex-row-reverse">
            <button
              type="submit"
              :disabled="isSavingEdit"
              class="btn-primary w-full sm:w-auto"
            >
              {{ isSavingEdit ? "Saving..." : "Save Payment" }}
            </button>
            <button
              type="button"
              class="btn-secondary w-full sm:w-auto"
              @click="closeEdit"
            >
              Cancel
            </button>
          </div>
        </form>
      </div>
    </div>

    <!-- Both modals are opened without a document, which is what puts them in
         their unapplied mode: a deposit or a prepayment that settles nothing yet. -->
    <PaymentModal
      :is-open="isReceiptModalOpen"
      @close="isReceiptModalOpen = false"
      @saved="handleRecorded"
    />
    <VendorPaymentModal
      :is-open="isVendorPaymentModalOpen"
      @close="isVendorPaymentModalOpen = false"
      @saved="handleRecorded"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from "vue";
import paymentService from "../../services/paymentService";
import customerService from "../../services/customerService";
import vendorService from "../../services/vendorService";
import accountService from "../../services/accountService";
import settingsService from "../../services/settingsService";
import PaymentModal from "../../components/PaymentModal.vue";
import VendorPaymentModal from "../../components/VendorPaymentModal.vue";
import DateInput from "../../components/DateInput.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import { apiErrorMessage } from "../../utils/apiErrors";
import { DEFAULT_CURRENCY, formatMoney } from "../../utils/currencies";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";
import { usePartyDocuments } from "../../composables/usePartyDocuments";

//: The two sides of the register. A receipt settles a customer's invoice; a
//: vendor payment settles a bill.
const sideOptions = [
  { value: "customer", label: "Customer receipts" },
  { value: "vendor", label: "Vendor payments" },
];

const side = ref("customer");
const payments = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const loading = ref(true);
const errorMessage = ref("");
const baseCurrency = ref(DEFAULT_CURRENCY);
const customers = ref([]);
const vendors = ref([]);
const accounts = ref([]);

const filters = reactive({
  start_date: "",
  end_date: "",
  party_id: null,
  unapplied: false,
});

const isReceiptModalOpen = ref(false);
const isVendorPaymentModalOpen = ref(false);

//: Each party's documents, fetched once and kept: the register shows the number
//: of the document a payment settles, and the apply dialog needs the same list
//: with the balances on it. The payments API carries the document's id only.
const {
  documentsOf,
  openDocuments,
  forget: forgetCachedDocuments,
} = usePartyDocuments();

//: The documents of the parties on the current page, keyed `kind:partyId`. The
//: composable's cache is not reactive, so the rows read the lists from here.
const documentsOnThePage = reactive({});

// A payment, an apply or a delete moves a document's balance, so both the cache
// and the lists the table is showing are dropped rather than shown out of date.
const forgetPartyDocuments = () => {
  forgetCachedDocuments();
  Object.keys(documentsOnThePage).forEach(
    (key) => delete documentsOnThePage[key],
  );
};

const partyLabel = computed(() =>
  side.value === "customer" ? "Customer" : "Vendor",
);
const partyPlural = computed(() =>
  side.value === "customer" ? "customers" : "vendors",
);
const parties = computed(() =>
  side.value === "customer" ? customers.value : vendors.value,
);

// ---- Lookups -------------------------------------------------------------

const partyId = (payment) =>
  side.value === "customer" ? payment.customer_id : payment.vendor_id;

const partyName = (payment) => {
  const id = partyId(payment);
  const party = parties.value.find((candidate) => candidate.id === id);
  return party ? party.name : `#${id}`;
};

const accountLabel = (accountId) => {
  const account = accounts.value.find((entry) => entry.id === accountId);
  return account ? `${account.code} - ${account.name}` : "—";
};

const documentLabel = (document) =>
  side.value === "customer" ? document.invoice_number : document.bill_number;

const documentNumber = (payment) => {
  const documents =
    documentsOnThePage[`${side.value}:${partyId(payment)}`] || [];
  const documentId =
    side.value === "customer" ? payment.invoice_id : payment.bill_id;
  const document = documents.find((entry) => entry.id === documentId);
  return document ? documentLabel(document) : "—";
};

// ---- Register ------------------------------------------------------------

/**
 * The register's filters as the API takes them, without the page.
 *
 * The list and its export share this, so a downloaded register is the rows the
 * screen is filtered to; `page`/`per_page` are added by the list alone, because
 * the API ignores them for a file.
 */
const queryParams = () => {
  const params = {};
  if (filters.start_date) params.start_date = filters.start_date;
  if (filters.end_date) params.end_date = filters.end_date;
  if (filters.unapplied) params.unapplied = true;
  if (side.value === "customer") params.customer_id = filters.party_id;
  else params.vendor_id = filters.party_id;
  return params;
};

//: The side the register is showing, so the list and the export ask the endpoint
//: the other one did not.
const registerRequest = computed(() =>
  side.value === "customer"
    ? paymentService.getPayments
    : paymentService.getVendorPayments,
);

//: What the API calls the file, matching the side being shown.
const exportFilename = computed(() =>
  side.value === "customer" ? "payments.csv" : "vendor_payments.csv",
);

// The export is an entry in the bar's "more" menu: it asks the register's own
// endpoint for the rows the filters and the side on screen select, read when it
// is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: registerRequest,
  params: queryParams,
  filename: exportFilename,
});

const navActions = computed(() => [
  {
    key: "record-receipt",
    label: "Record Receipt",
    icon: "payments",
    primary: true,
    onClick: () => (isReceiptModalOpen.value = true),
  },
  {
    key: "record-vendor-payment",
    label: "Record Vendor Payment",
    icon: "receipt_long",
    onClick: () => (isVendorPaymentModalOpen.value = true),
  },
  exportCsvAction({ onClick: exportCsv, disabled: exportBusy.value }),
]);

const fetchPayments = async () => {
  loading.value = true;
  const params = { page: currentPage.value, per_page: 10, ...queryParams() };

  try {
    const response = await registerRequest.value(params);

    const rows =
      side.value === "customer"
        ? response.data.payments
        : response.data.vendor_payments;

    payments.value = rows;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
    errorMessage.value = "";

    // The numbers of the documents the rows settle, one fetch per party.
    const partiesOnThePage = [...new Set(rows.map(partyId).filter(Boolean))];
    await Promise.all(
      partiesOnThePage.map(async (id) => {
        documentsOnThePage[`${side.value}:${id}`] = await documentsOf(
          side.value,
          id,
        );
      }),
    );
  } catch (error) {
    console.error("Failed to fetch payments:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to load the payments register.",
    );
  } finally {
    loading.value = false;
  }
};

const handleFilter = () => {
  currentPage.value = 1;
  fetchPayments();
};

const changeSide = (value) => {
  if (side.value === value) return;
  side.value = value;
  // The party filter and the page belong to the side that was showing.
  filters.party_id = null;
  currentPage.value = 1;
  fetchPayments();
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchPayments();
};

const openRecordModal = () => {
  if (side.value === "customer") isReceiptModalOpen.value = true;
  else isVendorPaymentModalOpen.value = true;
};

const handleRecorded = () => {
  forgetPartyDocuments();
  fetchPayments();
};

// ---- Row actions ---------------------------------------------------------

const rowActions = (payment) => {
  const actions = [];

  // Only money that settles nothing yet can be applied to a document.
  if (payment.is_unapplied) {
    actions.push({
      label: "Apply",
      icon: "link",
      onClick: () => openApply(payment),
    });
  }

  actions.push({
    label: "Edit",
    icon: "edit",
    onClick: () => openEdit(payment),
  });

  actions.push({
    label: "Delete",
    icon: "delete",
    tone: "error",
    onClick: () => confirmDelete(payment),
  });

  return actions;
};

const confirmDelete = async (payment) => {
  const document = payment.is_unapplied
    ? "an unapplied payment"
    : documentNumber(payment);

  if (
    !confirm(
      `Delete this ${formatMoney(payment.amount, baseCurrency.value)} payment of ${payment.date} against ${document}? The ledger entry it posted is removed with it.`,
    )
  )
    return;

  try {
    if (side.value === "customer") {
      await paymentService.deletePayment(payment.id);
    } else {
      await paymentService.deleteVendorPayment(payment.id);
    }
    forgetPartyDocuments();
    fetchPayments();
  } catch (error) {
    // The API refuses a payment in a closed accounting period, and its sentence
    // is what the user needs in order to know why.
    console.error("Failed to delete payment:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to delete the payment.",
    );
  }
};

// ---- Apply ---------------------------------------------------------------

const applyTarget = ref(null);
const applyDocuments = ref([]);
const applyLoading = ref(false);
const applyError = ref("");
const isApplying = ref(false);

const openApply = async (payment) => {
  const whichSide = side.value;
  applyTarget.value = payment;
  applyDocuments.value = [];
  applyError.value = "";
  applyLoading.value = true;

  try {
    const documents = await documentsOf(whichSide, partyId(payment));
    applyDocuments.value = openDocuments(documents, whichSide);
  } catch (error) {
    console.error("Failed to fetch the party's documents:", error);
    applyError.value = apiErrorMessage(
      error,
      "Failed to load the documents this payment could settle.",
    );
  } finally {
    applyLoading.value = false;
  }
};

const closeApply = () => {
  applyTarget.value = null;
  applyDocuments.value = [];
  applyError.value = "";
};

const applyToDocument = async (document) => {
  if (!applyTarget.value) return;

  isApplying.value = true;
  applyError.value = "";
  try {
    if (side.value === "customer") {
      await paymentService.applyPayment(applyTarget.value.id, document.id);
    } else {
      await paymentService.applyVendorPayment(
        applyTarget.value.id,
        document.id,
      );
    }
    closeApply();
    forgetPartyDocuments();
    fetchPayments();
  } catch (error) {
    // The API refuses a payment larger than what the document still owes, and
    // its sentence says which figures were compared.
    console.error("Failed to apply the payment:", error);
    applyError.value = apiErrorMessage(error, "Failed to apply the payment.");
  } finally {
    isApplying.value = false;
  }
};

// ---- Edit ----------------------------------------------------------------

const editTarget = ref(null);
const editForm = reactive({ method: "Bank Transfer", reference: "" });
const editError = ref("");
const isSavingEdit = ref(false);

const openEdit = (payment) => {
  editTarget.value = payment;
  editForm.method = payment.method || "Bank Transfer";
  editForm.reference = payment.reference || "";
  editError.value = "";
};

const closeEdit = () => {
  editTarget.value = null;
  editError.value = "";
};

const saveEdit = async () => {
  if (!editTarget.value) return;

  isSavingEdit.value = true;
  editError.value = "";
  try {
    if (side.value === "customer") {
      await paymentService.updatePayment(editTarget.value.id, {
        method: editForm.method,
      });
    } else {
      await paymentService.updateVendorPayment(editTarget.value.id, {
        method: editForm.method,
        reference: editForm.reference,
      });
    }
    closeEdit();
    fetchPayments();
  } catch (error) {
    console.error("Failed to update payment:", error);
    editError.value = apiErrorMessage(error, "Failed to update the payment.");
  } finally {
    isSavingEdit.value = false;
  }
};

// ---- Mount ---------------------------------------------------------------

const fetchLookups = async () => {
  try {
    const [customerResponse, vendorResponse, accountResponse, settings] =
      await Promise.all([
        customerService.getCustomers({ per_page: PICKER_PAGE_SIZE }),
        vendorService.getVendors({ per_page: PICKER_PAGE_SIZE }),
        accountService.getAccounts({ per_page: PICKER_PAGE_SIZE }),
        settingsService.getSettingsList(),
      ]);

    customers.value = customerResponse.data.customers;
    vendors.value = vendorResponse.data.vendors;
    accounts.value = accountResponse.data.accounts;
    const defaultCurrency = settings.data.settings?.[0]?.default_currency;
    if (defaultCurrency) baseCurrency.value = defaultCurrency;
  } catch (error) {
    // The register itself still works without the names; only the columns that
    // resolve an id would read short.
    console.error("Failed to fetch the register's lookups:", error);
  }
};

onMounted(async () => {
  await fetchLookups();
  await fetchPayments();
});
</script>
