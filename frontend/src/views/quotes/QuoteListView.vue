<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- What the last lifecycle step said: the invoice a converted quote became,
         or why a step was refused. -->
    <p
      v-if="statusMessage"
      class="card text-sm font-bold text-primary"
      role="status"
    >
      {{ statusMessage }}
    </p>

    <p v-if="errorMessage" class="card text-error text-sm" role="alert">
      {{ errorMessage }}
    </p>

    <!-- Filters -->
    <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
      <div class="mb-0">
        <label class="form-label">Search</label>
        <input
          v-model="filters.q"
          type="search"
          placeholder="Quote number or customer"
          class="form-input"
          @input="handleFilter"
        />
      </div>
      <div class="mb-0">
        <label class="form-label">Status</label>
        <select
          v-model="filters.status"
          class="form-select"
          @change="handleFilter"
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
    </div>

    <p v-if="loading" class="card text-sm text-muted">Loading quotes…</p>

    <!-- Table -->
    <TableCard v-else-if="quotes.length">
      <table class="standard-table">
        <thead>
          <tr>
            <th>Number</th>
            <th>Customer</th>
            <th>Issued</th>
            <th>Expires</th>
            <th class="text-right">Total</th>
            <th>Status</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="quote in quotes"
            :key="quote.id"
            class="cursor-pointer hover:bg-primary/8"
            @click="editQuote(quote.id)"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ quote.quote_number }}
              <!-- A converted quote is finished as an offer: the invoice it became
                   is the document with anything left to do. -->
              <RouterLink
                v-if="quote.invoice_id"
                :to="`/invoices/${quote.invoice_id}/edit`"
                class="block text-xs font-normal text-primary hover:opacity-80"
                @click.stop
              >
                {{ quote.invoice_number }}
              </RouterLink>
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ quote.customer ? quote.customer.name : "N/A" }}
            </td>
            <td class="whitespace-nowrap text-muted">{{ quote.issue_date }}</td>
            <td class="whitespace-nowrap text-muted">
              {{ quote.expiry_date || "—" }}
              <span v-if="quote.is_expired" class="chip ml-2">Expired</span>
            </td>
            <td class="whitespace-nowrap font-bold text-right text-on-surface">
              {{ formatMoney(quote.total, quote.base_currency) }}
              <!-- A foreign quote is listed at what it would post, with the amount
                   the customer was quoted underneath. -->
              <div
                v-if="quote.currency && quote.currency !== quote.base_currency"
                class="text-xs font-normal text-muted"
              >
                {{ formatMoney(quote.currency_total, quote.currency) }}
              </div>
            </td>
            <td class="whitespace-nowrap">
              <StatusPill
                :status="quote.status"
                :status-classes="quoteStatusClasses"
              />
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <RowActionsMenu :items="rowActions(quote)" />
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

    <!-- A first-run screen rather than an empty table: with no quote there is
         nothing to show, so the card says what one is for. -->
    <EmptyStateCard
      v-else
      title="No quotes yet"
      action-to="/quotes/new"
      action-label="Write a quote"
    >
      <p>
        A quote is an offer to a customer: the lines, the prices and how long
        the offer stands, priced exactly as the invoice will be. Nothing is
        posted to the ledger and the customer owes nothing until they accept it
        — which is the point. An accepted quote becomes a draft invoice with one
        click, and that invoice is posted through the ordinary invoice
        lifecycle.
      </p>
    </EmptyStateCard>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { RouterLink, useRouter } from "vue-router";
import quoteService from "../../services/quoteService";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import StatusPill from "../../components/StatusPill.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import EmptyStateCard from "../../components/EmptyStateCard.vue";
import { quoteStatusClasses } from "../../utils/statusStyles";
import {
  ACTIVE_STATUS_FILTER,
  closedStatuses,
  quoteStatuses,
  resolveStatusFilter,
  statusFilterOptions,
} from "../../utils/statusFilters";
import { apiErrorMessage, blobErrorMessage } from "../../utils/apiErrors";
import { formatMoney } from "../../utils/currencies";
import { filenameFromDisposition, saveBlob } from "../../utils/download";
import {
  QUOTE,
  availableActions,
  availableConversion,
  isEditable,
} from "../../utils/documentLifecycle";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

const router = useRouter();

const quotes = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const loading = ref(true);
const errorMessage = ref("");
const statusMessage = ref("");

// "Active" means a quote still in play: a draft nobody has sent, one the customer
// holds, and one they agreed to but nobody has invoiced yet.
const statusOptions = statusFilterOptions(quoteStatuses);

const filters = reactive({
  q: "",
  status: ACTIVE_STATUS_FILTER,
});

// The request each lifecycle step makes. The rules about *when* a step is offered
// live in `utils/documentLifecycle.js`, which the quote form reads too.
const transitions = {
  send: quoteService.sendQuote,
  accept: quoteService.acceptQuote,
  decline: quoteService.declineQuote,
  cancel: quoteService.cancelQuote,
};

//: What the list and its export both ask for: the search and the status group,
//: resolved into the statuses the API matches.
const queryParams = () => ({
  q: filters.q,
  status: resolveStatusFilter(
    filters.status,
    quoteStatuses,
    closedStatuses.quote,
  ),
});

// The export is an entry in the bar's "more" menu, and it asks for the same
// filters the list is showing, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: quoteService.getQuotes,
  params: queryParams,
  filename: "quotes.csv",
});

const navActions = computed(() => [
  {
    key: "new-quote",
    label: "New Quote",
    icon: "add",
    primary: true,
    to: "/quotes/new",
  },
  exportCsvAction({ onClick: exportCsv, disabled: exportBusy.value }),
]);

const fetchQuotes = async () => {
  loading.value = true;
  try {
    const response = await quoteService.getQuotes({
      page: currentPage.value,
      per_page: 10,
      ...queryParams(),
    });
    quotes.value = response.data.quotes;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
    errorMessage.value = "";
  } catch (error) {
    console.error("Failed to fetch quotes:", error);
    errorMessage.value = apiErrorMessage(error, "Failed to load the quotes.");
  } finally {
    loading.value = false;
  }
};

// Row actions live behind the row's "more" menu; the row itself opens the quote.
// Only a draft can be edited or deleted — once it has been sent it is the record
// of what the customer was offered, so the ways on are the lifecycle steps and the
// conversion into an invoice.
const rowActions = (quote) => {
  const actions = [
    {
      label: "Download PDF",
      icon: "picture_as_pdf",
      onClick: () => downloadPdf(quote),
    },
    { label: "Print", icon: "print", to: `/quotes/${quote.id}/print` },
  ];

  if (isEditable(QUOTE, quote)) {
    actions.push({
      label: "Edit",
      icon: "edit",
      to: `/quotes/${quote.id}/edit`,
    });
  }

  availableActions(QUOTE, quote).forEach((action) => {
    actions.push({
      label: action.label,
      icon: action.icon,
      tone: action.tone,
      onClick: () => runAction(quote, action),
    });
  });

  const conversion = availableConversion(QUOTE, quote);
  if (conversion) {
    actions.push({
      label: conversion.label,
      icon: conversion.icon,
      onClick: () => convert(quote),
    });
  }

  if (isEditable(QUOTE, quote)) {
    actions.push({
      label: "Delete",
      icon: "delete",
      tone: "error",
      onClick: () => confirmDelete(quote),
    });
  }

  return actions;
};

const editQuote = (id) => router.push(`/quotes/${id}/edit`);

const handleFilter = () => {
  currentPage.value = 1;
  fetchQuotes();
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchQuotes();
};

// ---- Lifecycle -----------------------------------------------------------

const runAction = async (quote, action) => {
  if (!confirm(action.confirm(quote))) return;

  statusMessage.value = "";
  try {
    await transitions[action.key](quote.id);
    fetchQuotes();
  } catch (error) {
    // A step the API refuses says why in its own words ("Quote QUO-0001 is sent,
    // so it cannot be sent…"), which is the sentence worth showing.
    console.error(`Failed to ${action.key} quote:`, error);
    alert(apiErrorMessage(error, `Failed to ${action.key} the quote.`));
  }
};

const convert = async (quote) => {
  const conversion = availableConversion(QUOTE, quote);
  if (!conversion) return;
  if (!confirm(conversion.confirm(quote))) return;

  statusMessage.value = "";
  try {
    const response = await quoteService.convertQuote(quote.id);
    const invoice = response.data[conversion.documentKey];
    // The invoice is where the work continues, so the list says what the quote
    // became and opens it.
    statusMessage.value = `Quote ${quote.quote_number} was converted into invoice ${invoice.invoice_number}.`;
    router.push(conversion.editPath(invoice));
  } catch (error) {
    console.error("Failed to convert quote:", error);
    alert(apiErrorMessage(error, "Failed to convert the quote."));
  }
};

const confirmDelete = async (quote) => {
  if (
    !confirm(
      `Are you sure you want to delete quote "${quote.quote_number}"? Only a draft can be deleted; a quote that was sent is cancelled instead.`,
    )
  )
    return;

  try {
    await quoteService.deleteQuote(quote.id);
    fetchQuotes();
  } catch (error) {
    console.error("Failed to delete quote:", error);
    alert(apiErrorMessage(error, "Failed to delete the quote."));
  }
};

// ---- Download ------------------------------------------------------------

const downloadPdf = async (quote) => {
  try {
    const response = await quoteService.getQuotePdf(quote.id);
    saveBlob(
      response.data,
      filenameFromDisposition(response.headers?.["content-disposition"]) ||
        `${quote.quote_number}.pdf`,
    );
  } catch (error) {
    // A download's error body arrives as a Blob as well, so its message has to be
    // read back out of it.
    console.error("Failed to download quote:", error);
    alert(await blobErrorMessage(error, "The quote could not be downloaded."));
  }
};

onMounted(fetchQuotes);
</script>
