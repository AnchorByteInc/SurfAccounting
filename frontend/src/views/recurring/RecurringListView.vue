<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- What the last run produced, with a link to each document, so the person
         who pressed the button can go straight to what it made. -->
    <p v-if="message" class="card text-sm font-bold text-primary" role="status">
      {{ message }}
    </p>

    <div v-if="lastRun.length" class="card space-y-3">
      <h3>Generated as a draft</h3>
      <p class="text-sm text-muted">
        A run generates drafts, so nothing is in the ledger yet. Review each one
        and post it through the ordinary invoice or bill lifecycle.
      </p>
      <ul class="space-y-2">
        <li
          v-for="document in lastRun"
          :key="`${document.recurring_document_id}-${document.document_number}`"
          class="flex flex-wrap items-baseline justify-between gap-2 rounded-[10px] bg-background p-3"
        >
          <span class="font-bold text-on-surface">{{ document.name }}</span>
          <RouterLink
            :to="
              generatedDocumentPath(
                document.document_type,
                document.document_id,
              )
            "
            class="text-primary font-bold hover:opacity-80"
          >
            {{ kindLabel(document.document_type) }}
            {{ document.document_number }}
          </RouterLink>
        </li>
      </ul>
    </div>

    <p v-if="errorMessage" class="card text-error text-sm" role="alert">
      {{ errorMessage }}
    </p>

    <!-- Filters -->
    <div class="card grid grid-cols-1 md:grid-cols-3 gap-6">
      <div class="mb-0">
        <label class="form-label">Kind</label>
        <select
          v-model="filters.kind"
          class="form-select"
          @change="handleFilter"
        >
          <option value="">All kinds</option>
          <option
            v-for="kind in RECURRING_KINDS"
            :key="kind.value"
            :value="kind.value"
          >
            {{ kind.label }}
          </option>
        </select>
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
      <div class="mb-0 flex items-end">
        <label class="inline-flex items-center gap-2 cursor-pointer text-sm">
          <input
            v-model="filters.due"
            type="checkbox"
            class="w-4 h-4 rounded text-primary focus:ring-primary"
            @change="handleFilter"
          />
          Due only
        </label>
      </div>
    </div>

    <p v-if="loading" class="card text-sm text-muted">
      Loading recurring documents…
    </p>

    <!-- Table -->
    <TableCard v-else-if="templates.length">
      <table class="standard-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Kind</th>
            <th>For</th>
            <th>Frequency</th>
            <th>Next</th>
            <th>Ends</th>
            <th class="text-right">Total</th>
            <th>Status</th>
            <th class="text-right">Generated</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="template in templates"
            :key="template.id"
            class="cursor-pointer hover:bg-primary/8"
            @click="editTemplate(template.id)"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ template.name }}
              <span v-if="template.is_due" class="chip ml-2">Due</span>
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ kindLabel(template.kind) }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ template.counterparty_name || "N/A" }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ frequencyLabel(template.frequency) }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ template.next_date }}
            </td>
            <td class="whitespace-nowrap text-muted">
              <!-- A template with no end date runs until it is paused. -->
              {{ template.end_date || "No end date" }}
            </td>
            <td class="whitespace-nowrap font-bold text-right text-on-surface">
              {{ formatMoney(template.total, template.currency) }}
            </td>
            <td class="whitespace-nowrap">
              <StatusPill
                :status="template.status"
                :status-classes="recurringStatusClasses"
              />
            </td>
            <td class="whitespace-nowrap text-right text-muted">
              {{ template.generated_count }}
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <RowActionsMenu :items="rowActions(template)" />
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

    <EmptyStateCard
      v-else
      title="No recurring documents yet"
      action-to="/recurring/new"
      action-label="Set up a recurring document"
    >
      <p>
        A retainer, the rent, a subscription: the same document every period.
        Entering it by hand each month is both work and a source of drift, so
        the lines are kept once as a template and a run turns the template into
        the next document — a <strong>draft</strong>, which posts nothing until
        you review and approve it.
      </p>
      <p>
        There is no scheduler, so a run is explicit:
        <strong>Run what is due</strong>
        generates every period owed, and each template can also be generated on
        its own.
      </p>
    </EmptyStateCard>

    <!--
      The confirmation a bulk run shows after a dry run. Nothing is written until
      it is confirmed, which is the point of asking twice.
    -->
    <DryRunConfirmModal
      :is-open="runModal.open"
      title="Generate what is due"
      intro="This is what a run would generate today. Nothing has been written yet."
      items-heading="Will be generated"
      confirm-label="Generate these drafts"
      busy-label="Generating..."
      :items="runModal.items"
      :skipped="runModal.skipped"
      :busy="runModal.busy"
      :error="runModal.error"
      empty-message="No template is due today, so there is nothing to generate."
      @close="closeRunModal"
      @confirm="confirmRunDue"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { RouterLink, useRouter } from "vue-router";
import recurringService from "../../services/recurringService";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import StatusPill from "../../components/StatusPill.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import EmptyStateCard from "../../components/EmptyStateCard.vue";
import DryRunConfirmModal from "../../components/DryRunConfirmModal.vue";
import { recurringStatusClasses } from "../../utils/statusStyles";
import {
  ACTIVE_STATUS_FILTER,
  closedStatuses,
  recurringStatuses,
  resolveStatusFilter,
  statusFilterOptions,
} from "../../utils/statusFilters";
import { apiErrorMessage } from "../../utils/apiErrors";
import { formatMoney } from "../../utils/currencies";
import {
  RECURRING_KINDS,
  canPause,
  canResume,
  frequencyLabel,
  generatedDocumentPath,
  kindLabel,
} from "../../utils/recurring";

const router = useRouter();

const templates = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const loading = ref(true);
const errorMessage = ref("");
const message = ref("");
//: What the last run generated, with the documents to open.
const lastRun = ref([]);

// "Active" here means a template that has not reached the end of its series:
// a running one and a paused one are both still worth seeing.
const statusOptions = statusFilterOptions(recurringStatuses);

const filters = reactive({
  kind: "",
  status: ACTIVE_STATUS_FILTER,
  due: false,
});

// The bulk run's dialog: what the dry run reported, and the run itself once it is
// confirmed.
const runModal = reactive({
  open: false,
  items: [],
  skipped: [],
  busy: false,
  error: "",
});

// The bar's actions are a computed so the handler declared further down is
// resolved when the bar renders rather than here, and so "Run what is due" is
// disabled while a dry run is being fetched. Writing a new template is what the
// register is for, so it leads; the run sits beside it and folds away on a phone.
const navActions = computed(() => [
  {
    key: "new-recurring",
    label: "New Recurring Document",
    icon: "add",
    primary: true,
    to: "/recurring/new",
  },
  {
    key: "run-due",
    label: "Run what is due",
    icon: "play_circle",
    disabled: runModal.busy,
    onClick: openRunDue,
  },
]);

const fetchTemplates = async () => {
  loading.value = true;
  try {
    const response = await recurringService.getRecurringDocuments({
      page: currentPage.value,
      per_page: 10,
      kind: filters.kind,
      due: filters.due ? 1 : undefined,
      status: resolveStatusFilter(
        filters.status,
        recurringStatuses,
        closedStatuses.recurring,
      ),
    });
    templates.value = response.data.recurring_documents;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
    errorMessage.value = "";
  } catch (error) {
    console.error("Failed to fetch recurring documents:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to load the recurring documents.",
    );
  } finally {
    loading.value = false;
  }
};

// Row actions live behind the row's "more" menu; the row itself opens the
// template. Generating is offered on any template — a paused or early one answers
// with the reason, which is more use than hiding the button.
const rowActions = (template) => {
  const actions = [
    {
      label: "Edit",
      icon: "edit",
      to: `/recurring/${template.id}/edit`,
    },
  ];

  if (canPause(template)) {
    actions.push({
      label: "Pause",
      icon: "pause_circle",
      onClick: () => pauseTemplate(template),
    });
  }

  if (canResume(template)) {
    actions.push({
      label: "Resume",
      icon: "play_circle",
      onClick: () => resumeTemplate(template),
    });
  }

  actions.push({
    label: "Generate now",
    icon: "bolt",
    onClick: () => generateNow(template),
  });

  actions.push({
    label: "Delete",
    icon: "delete",
    tone: "error",
    onClick: () => confirmDelete(template),
  });

  return actions;
};

const editTemplate = (id) => router.push(`/recurring/${id}/edit`);

const handleFilter = () => {
  currentPage.value = 1;
  fetchTemplates();
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchTemplates();
};

// ---- Running -------------------------------------------------------------

const closeRunModal = () => {
  runModal.open = false;
  runModal.items = [];
  runModal.skipped = [];
  runModal.error = "";
};

/**
 * Ask what a run would do, and show it before doing it.
 *
 * The API's dry run takes the same path as the real one and rolls it back, so the
 * list below is exactly what the run will generate — including the numbers the
 * documents will carry.
 */
const openRunDue = async () => {
  message.value = "";
  errorMessage.value = "";
  runModal.items = [];
  runModal.skipped = [];
  runModal.error = "";
  runModal.busy = true;

  try {
    const response = await recurringService.runDueRecurringDocuments({
      dryRun: true,
    });
    runModal.items = (response.data.generated || []).map((entry, index) => ({
      key: `${entry.recurring_document_id}-${index}`,
      label: entry.name,
      detail: `${kindLabel(entry.document_type)} ${entry.document_number}`,
    }));
    runModal.skipped = (response.data.skipped || []).map((entry, index) => ({
      key: `${entry.recurring_document_id}-${index}`,
      label: entry.name,
      reason: entry.reason,
    }));
    runModal.open = true;
  } catch (error) {
    console.error("Failed to check what is due:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to check which recurring documents are due.",
    );
  } finally {
    runModal.busy = false;
  }
};

const confirmRunDue = async () => {
  if (runModal.busy) return;

  runModal.busy = true;
  runModal.error = "";
  try {
    const response = await recurringService.runDueRecurringDocuments({});
    lastRun.value = response.data.generated || [];
    message.value = lastRun.value.length
      ? `Generated ${lastRun.value.length} draft document${lastRun.value.length === 1 ? "" : "s"}.`
      : "Nothing was due, so nothing was generated.";
    closeRunModal();
    fetchTemplates();
  } catch (error) {
    console.error("Failed to generate the recurring documents:", error);
    runModal.error = apiErrorMessage(
      error,
      "Failed to generate the recurring documents.",
    );
  } finally {
    runModal.busy = false;
  }
};

/**
 * Generate the next document from one template.
 *
 * A template that is paused, finished or simply not due yet answers `400` with the
 * reason — and, when it is early, the date it becomes due — so the button stays
 * available and the API's sentence is what is shown.
 */
const generateNow = async (template) => {
  if (
    !confirm(
      `Generate the next ${kindLabel(template.kind).toLowerCase()} from "${template.name}" now? It is created as a draft, so nothing is posted to the ledger.`,
    )
  )
    return;

  message.value = "";
  errorMessage.value = "";
  try {
    const response = await recurringService.runRecurringDocument(template.id);
    lastRun.value = response.data.generated ? [response.data.generated] : [];
    message.value = response.data.generated
      ? `${response.data.generated.document_number} was generated as a draft.`
      : "";
    fetchTemplates();
  } catch (error) {
    console.error("Failed to generate the recurring document:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to generate the document.",
    );
  }
};

const pauseTemplate = async (template) => {
  try {
    await recurringService.pauseRecurringDocument(template.id);
    fetchTemplates();
  } catch (error) {
    console.error("Failed to pause the template:", error);
    alert(apiErrorMessage(error, "Failed to pause the template."));
  }
};

const resumeTemplate = async (template) => {
  try {
    await recurringService.resumeRecurringDocument(template.id);
    fetchTemplates();
  } catch (error) {
    // A template whose end date has passed cannot be resumed, and the API's
    // sentence says so.
    console.error("Failed to resume the template:", error);
    alert(apiErrorMessage(error, "Failed to resume the template."));
  }
};

const confirmDelete = async (template) => {
  if (
    !confirm(
      `Delete the recurring template "${template.name}"? The documents it already generated are ordinary invoices and bills and stay where they are; deleting the template only stops the series.`,
    )
  )
    return;

  try {
    await recurringService.deleteRecurringDocument(template.id);
    fetchTemplates();
  } catch (error) {
    console.error("Failed to delete the template:", error);
    alert(apiErrorMessage(error, "Failed to delete the template."));
  }
};

onMounted(fetchTemplates);
</script>
