<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <p v-if="errorMessage" class="card text-error text-sm" role="alert">
      {{ errorMessage }}
    </p>

    <!-- Filters -->
    <div class="card grid grid-cols-1 md:grid-cols-4 gap-6">
      <div class="mb-0">
        <label class="form-label">Credit Note Number</label>
        <input
          v-model="filters.credit_note_number"
          @input="handleFilter"
          type="text"
          placeholder="CN-..."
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
    <TableCard v-if="creditNotes.length">
      <table class="standard-table">
        <thead>
          <tr>
            <th>Number</th>
            <th>Customer</th>
            <th>Invoice</th>
            <th>Date</th>
            <th class="text-right">Total</th>
            <th>Status</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="note in creditNotes"
            :key="note.id"
            @click="editCreditNote(note.id)"
            class="cursor-pointer hover:bg-primary/8"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ note.credit_note_number }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ note.customer ? note.customer.name : "N/A" }}
            </td>
            <td class="whitespace-nowrap text-muted">
              <!-- A note that names no invoice is an open credit: it reduces what
                   the customer owes in total rather than one document. -->
              <template v-if="note.invoice_number">
                {{ note.invoice_number }}
              </template>
              <span v-else class="chip">Open credit</span>
            </td>
            <td class="whitespace-nowrap text-muted">{{ note.issue_date }}</td>
            <td class="whitespace-nowrap font-bold text-right text-on-surface">
              {{ formatMoney(note.total, note.base_currency) }}
              <!-- A foreign note is listed at what it posts, with the amount the
                   customer was credited underneath. -->
              <div
                v-if="note.currency && note.currency !== note.base_currency"
                class="text-xs font-normal text-muted"
              >
                {{ formatMoney(note.currency_total, note.currency) }}
              </div>
            </td>
            <td class="whitespace-nowrap">
              <StatusPill
                :status="note.status"
                :status-classes="creditNoteStatusClasses"
              />
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <RowActionsMenu :items="rowActions(note)" />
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
      A first-run screen rather than an empty table: with no credit note there is
      nothing to show, so the card says what one is for.
    -->
    <div v-else-if="!loading" class="card max-w-2xl space-y-4">
      <h2>No credit notes yet</h2>
      <p class="text-sm text-muted">
        A credit note is how a posted invoice is corrected. The invoice itself
        is frozen once it is in the ledger, so instead of rewriting it you issue
        a credit note: a numbered document that takes the credited amount off
        the invoice — or off what the customer owes in total, as an open credit
        — and posts the mirror image of the invoice's entry, so the correction
        sits in the books next to what it corrects.
      </p>
      <RouterLink to="/credit-notes/new" class="btn-primary">
        Issue a credit note
      </RouterLink>
    </div>

    <!--
      Applying an open credit: the note is posted and still unspent, so the only
      thing left to choose is the invoice of that customer it settles.
    -->
    <div v-if="applyTarget" class="modal-backdrop" @click="closeApply">
      <div class="modal-container" @click.stop>
        <h2 class="mb-2">Apply {{ applyTarget.credit_note_number }}</h2>
        <p class="text-sm text-muted">
          This note is an open credit of
          {{ formatMoney(applyTarget.balance, applyTarget.base_currency) }}.
          Pick the invoice of this customer it settles; the invoice's balance
          follows the credit.
        </p>

        <p v-if="applyLoading" class="mt-6 text-sm text-muted">
          Loading invoices…
        </p>
        <ul v-else-if="applyInvoices.length" class="mt-6 space-y-3">
          <li
            v-for="invoice in applyInvoices"
            :key="invoice.id"
            class="flex flex-wrap items-center justify-between gap-3 rounded-[10px] bg-background p-4"
          >
            <div>
              <p class="font-bold text-on-surface">
                {{ invoice.invoice_number }}
              </p>
              <p class="text-xs text-muted">
                {{ invoice.issue_date }} · balance
                {{ formatMoney(invoice.balance, invoice.base_currency) }}
              </p>
            </div>
            <button
              type="button"
              class="btn-primary py-1 px-4"
              :disabled="isApplying"
              @click="applyToInvoice(invoice)"
            >
              Apply
            </button>
          </li>
        </ul>
        <p v-else class="mt-6 text-sm text-muted">
          This customer has no invoice with anything left on it, so there is
          nothing to apply the credit to yet. It stays available until there is.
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
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from "vue";
import { RouterLink, useRouter } from "vue-router";
import creditNoteService from "../../services/creditNoteService";
import DateInput from "../../components/DateInput.vue";
import StatusPill from "../../components/StatusPill.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import { creditNoteStatusClasses } from "../../utils/statusStyles";
import { apiErrorMessage, blobErrorMessage } from "../../utils/apiErrors";
import { formatMoney } from "../../utils/currencies";
import { filenameFromDisposition, saveBlob } from "../../utils/download";
import { voidConfirmation } from "../../utils/documentWorkflow";
import { usePartyDocuments } from "../../composables/usePartyDocuments";
import {
  ACTIVE_STATUS_FILTER,
  ALL_STATUS_FILTER,
  resolveStatusFilter,
} from "../../utils/statusFilters";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

const router = useRouter();

const creditNotes = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const loading = ref(true);
const errorMessage = ref("");

//: The statuses a credit note can hold, in lifecycle order.
const creditNoteStatuses = Object.keys(creditNoteStatusClasses);

// The shared `statusFilterOptions` labels come from a map of an invoice's
// statuses, which has no `applied`; a credit note's own states are spelled out
// here instead, while the two sentinel values still come from the shared helper.
const statusOptions = [
  { value: ACTIVE_STATUS_FILTER, label: "Active" },
  { value: ALL_STATUS_FILTER, label: "All Statuses" },
  { value: "draft", label: "Draft" },
  { value: "approved", label: "Approved" },
  { value: "applied", label: "Applied" },
  { value: "cancelled", label: "Cancelled" },
];

const filters = reactive({
  credit_note_number: "",
  // A cancelled note is finished business, so the list opens on the ones that
  // still say something about the ledger.
  status: ACTIVE_STATUS_FILTER,
  start_date: "",
  end_date: "",
});

// A credit note has a lifecycle of its own, which is why these rules are not the
// invoice ones in `utils/documentWorkflow`: `applied` is a posted state there
// are no invoices in, and only an `approved` note is still an open credit.
const canPostNote = (note) => note?.status === "draft";
const canApplyNote = (note) =>
  note?.status === "approved" && Number(note?.balance) > 0;
const canVoidNote = (note) =>
  note?.status === "approved" || note?.status === "applied";
const canDeleteNote = (note) => note?.status === "draft";

//: What the list and its export both ask for: the filters on screen, with the
//: status group resolved into the statuses the API matches.
const queryParams = () => ({
  ...filters,
  status: resolveStatusFilter(filters.status, creditNoteStatuses),
});

// The export is an entry in the bar's "more" menu, and it asks for the same
// filters the list is showing, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: creditNoteService.getCreditNotes,
  params: queryParams,
  filename: "credit_notes.csv",
});

const navActions = computed(() => [
  {
    key: "new-credit-note",
    label: "New Credit Note",
    icon: "add",
    primary: true,
    to: "/credit-notes/new",
  },
  exportCsvAction({ onClick: exportCsv, disabled: exportBusy.value }),
]);

const fetchCreditNotes = async () => {
  loading.value = true;
  try {
    const response = await creditNoteService.getCreditNotes({
      page: currentPage.value,
      per_page: 10,
      ...queryParams(),
    });
    creditNotes.value = response.data.credit_notes;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
    errorMessage.value = "";
  } catch (error) {
    console.error("Failed to fetch credit notes:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to load the credit notes.",
    );
  } finally {
    loading.value = false;
  }
};

// Row actions live behind the row's "more" menu; the row itself opens the note.
// Posting puts the credit in the ledger, applying spends it on an invoice,
// voiding keeps the note and reverses its entry, and only a draft — which never
// reached the ledger — can be deleted.
const rowActions = (note) => {
  const actions = [
    {
      label: "Download PDF",
      icon: "picture_as_pdf",
      onClick: () => downloadPdf(note),
    },
    { label: "Print", icon: "print", to: `/credit-notes/${note.id}/print` },
  ];

  if (canPostNote(note)) {
    actions.push({
      label: "Post",
      icon: "check_circle",
      onClick: () => postNote(note),
    });
  }

  if (canApplyNote(note)) {
    actions.push({
      label: "Apply to invoice",
      icon: "link",
      onClick: () => openApply(note),
    });
  }

  if (canVoidNote(note)) {
    actions.push({
      label: "Void",
      icon: "block",
      tone: "error",
      onClick: () => voidNote(note),
    });
  }

  if (canDeleteNote(note)) {
    actions.push({
      label: "Delete",
      icon: "delete",
      tone: "error",
      onClick: () => confirmDelete(note),
    });
  }

  return actions;
};

const editCreditNote = (id) => {
  router.push(`/credit-notes/${id}/edit`);
};

const handleFilter = () => {
  currentPage.value = 1;
  fetchCreditNotes();
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchCreditNotes();
};

// ---- Lifecycle -----------------------------------------------------------

const postNote = async (note) => {
  if (
    !confirm(
      `Post credit note "${note.credit_note_number}"? This puts the credit in the ledger: it debits the revenue and the tax and credits Accounts Receivable.`,
    )
  )
    return;

  try {
    await creditNoteService.postCreditNote(note.id);
    fetchCreditNotes();
  } catch (error) {
    console.error("Failed to post credit note:", error);
    alert(apiErrorMessage(error, "Failed to post the credit note."));
  }
};

const voidNote = async (note) => {
  if (!confirm(voidConfirmation("credit note", note.credit_note_number)))
    return;

  try {
    await creditNoteService.voidCreditNote(note.id);
    fetchCreditNotes();
  } catch (error) {
    console.error("Failed to void credit note:", error);
    alert(apiErrorMessage(error, "Failed to void the credit note."));
  }
};

const confirmDelete = async (note) => {
  if (
    !confirm(
      `Are you sure you want to delete credit note "${note.credit_note_number}"? Only a draft can be deleted; a posted note is voided instead.`,
    )
  )
    return;

  try {
    await creditNoteService.deleteCreditNote(note.id);
    fetchCreditNotes();
  } catch (error) {
    console.error("Failed to delete credit note:", error);
    alert(apiErrorMessage(error, "Failed to delete the credit note."));
  }
};

// ---- Apply ---------------------------------------------------------------

const { documentsOf, openDocuments } = usePartyDocuments();

const applyTarget = ref(null);
const applyInvoices = ref([]);
const applyLoading = ref(false);
const applyError = ref("");
const isApplying = ref(false);

const openApply = async (note) => {
  applyTarget.value = note;
  applyInvoices.value = [];
  applyError.value = "";
  applyLoading.value = true;

  try {
    // Only a posted invoice can be credited, and only one that still owes
    // something can absorb the credit — the shared lookup knows both rules.
    const invoices = await documentsOf("customer", note.customer_id);
    applyInvoices.value = openDocuments(invoices, "customer");
  } catch (error) {
    console.error("Failed to fetch invoices:", error);
    applyError.value = apiErrorMessage(
      error,
      "Failed to load this customer's invoices.",
    );
  } finally {
    applyLoading.value = false;
  }
};

const closeApply = () => {
  applyTarget.value = null;
  applyInvoices.value = [];
  applyError.value = "";
};

const applyToInvoice = async (invoice) => {
  if (!applyTarget.value) return;

  isApplying.value = true;
  applyError.value = "";
  try {
    await creditNoteService.applyCreditNote(applyTarget.value.id, invoice.id);
    closeApply();
    fetchCreditNotes();
  } catch (error) {
    // The API refuses a credit larger than what the invoice still owes, and its
    // sentence says which figures were compared.
    console.error("Failed to apply credit note:", error);
    applyError.value = apiErrorMessage(
      error,
      "Failed to apply the credit note.",
    );
  } finally {
    isApplying.value = false;
  }
};

// ---- Download ------------------------------------------------------------

const downloadPdf = async (note) => {
  try {
    const response = await creditNoteService.getCreditNotePdf(note.id);
    const filename =
      filenameFromDisposition(response.headers?.["content-disposition"]) ||
      `${note.credit_note_number}.pdf`;
    saveBlob(response.data, filename);
  } catch (error) {
    // A download's error body arrives as a Blob as well, so its message has to
    // be read back out of it.
    console.error("Failed to download credit note:", error);
    alert(
      await blobErrorMessage(error, "The credit note could not be downloaded."),
    );
  }
};

onMounted(fetchCreditNotes);
</script>
