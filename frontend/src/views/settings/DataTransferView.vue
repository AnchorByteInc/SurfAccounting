<template>
  <div class="space-y-6">
    <p
      v-if="summaryError"
      class="card p-4 bg-error/10 text-error font-bold"
      role="alert"
    >
      {{ summaryError }}
    </p>

    <DatabaseSummaryCard :summary="summary" :loading="summaryLoading" />

    <!-- Export -->
    <div class="card">
      <h3 class="mb-2">Export Snapshot</h3>
      <p class="text-sm text-muted mb-6">
        Download every table as one JSON snapshot, for a backup or to load into
        another environment.
      </p>

      <form
        class="grid grid-cols-1 md:grid-cols-3 gap-6 items-end"
        @submit.prevent="downloadSnapshot"
      >
        <div class="md:col-span-2">
          <label class="form-label" for="exclude-tables">
            Tables to leave out
            <span class="font-normal text-muted">
              (optional, comma separated)
            </span>
          </label>
          <input
            id="exclude-tables"
            v-model="excludeTables"
            type="text"
            class="form-input"
            placeholder="e.g. audit_log, api_keys"
            :disabled="downloading"
          />
        </div>
        <div>
          <button
            type="submit"
            class="btn-primary w-full"
            :disabled="downloading"
          >
            <span
              v-if="downloading"
              class="material-icons animate-spin text-[20px]"
            >
              sync
            </span>
            {{ downloading ? "Preparing..." : "Download Snapshot" }}
          </button>
        </div>
      </form>

      <p v-if="exportMessage" class="text-primary text-sm mt-4" role="status">
        {{ exportMessage }}
      </p>
      <p v-if="exportError" class="text-error text-sm mt-4" role="alert">
        {{ exportError }}
      </p>
    </div>

    <!-- Import -->
    <div class="card">
      <h3 class="mb-2">Import Snapshot</h3>
      <p class="text-sm text-muted mb-6">
        Restore a snapshot into this database. Preview the file first: nothing
        is written until you confirm the import.
      </p>

      <p
        v-if="!importsAllowed"
        class="p-4 mb-6 rounded-[14px] bg-error/10 text-error font-bold"
        role="alert"
      >
        Importing is disabled in this environment.
      </p>

      <div class="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <label class="form-label" for="snapshot-file">Snapshot file</label>
          <input
            id="snapshot-file"
            type="file"
            accept=".json,.gz,application/json"
            :disabled="!importsAllowed || importing"
            class="block w-full text-sm text-gray-500 file:mr-4 file:py-2 file:px-4 file:rounded file:border-0 file:text-sm file:font-semibold file:bg-primary/10 file:text-primary hover:file:bg-primary/20 disabled:opacity-50"
            @change="handleFileSelect"
          />
          <FormFieldError :errors="importFieldErrors.file" />
        </div>
        <div>
          <label class="form-label" for="import-mode">Import mode</label>
          <select
            id="import-mode"
            v-model="mode"
            class="form-select"
            :disabled="!importsAllowed || importing"
            @change="resetPreview"
          >
            <option value="replace">Replace everything</option>
            <option value="merge">Merge into existing data</option>
          </select>
          <FormFieldError :errors="importFieldErrors.mode" />
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-3 mt-6">
        <button
          type="button"
          class="btn-secondary"
          :disabled="!selectedFile || previewing || !importsAllowed"
          @click="previewSnapshot"
        >
          <span
            v-if="previewing"
            class="material-icons animate-spin text-[20px]"
          >
            sync
          </span>
          {{ previewing ? "Checking..." : "Preview" }}
        </button>
        <span v-if="selectedFile" class="chip">
          <span class="material-icons text-[16px]">description</span>
          {{ selectedFile.name }}
        </span>
      </div>

      <p v-if="previewError" class="text-error text-sm mt-4" role="alert">
        {{ previewError }}
      </p>

      <!-- What the snapshot would do, before anything is written -->
      <div v-if="preview" class="mt-6 pt-6 border-t border-divider space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="min-w-0">
            <h4 class="font-bold text-on-surface">
              Snapshot from {{ bundle.environment }} ({{ bundle.dialect }})
            </h4>
            <p class="text-sm text-muted">
              {{ bundle.total_rows }} rows in {{ bundle.tables }} tables ·
              generated {{ bundle.generated_at }} · Surf Accounting
              {{ bundle.app_version }} · revision {{ bundle.alembic_revision }}
            </p>
            <p v-if="preview.target" class="text-sm text-muted">
              This database: {{ preview.target.dialect }}
              {{ preview.target.database }} · revision
              {{ preview.target.alembic_revision }} ·
              {{ preview.target.total_rows }} rows
            </p>
          </div>
          <PassFailBadge :status="preview.importable ? 'pass' : 'fail'" />
        </div>

        <MessageList title="Errors" tone="error" :messages="preview.errors" />
        <MessageList
          title="Warnings"
          tone="warning"
          :messages="preview.warnings"
        />

        <TransferChangesTable v-if="changes.length > 0" :changes="changes" />

        <div class="pt-4 border-t border-divider space-y-4">
          <label class="flex items-start gap-3">
            <input
              v-model="confirmed"
              type="checkbox"
              class="mt-1"
              :disabled="!canConfirm"
            />
            <span class="text-sm text-on-surface">{{ confirmationText }}</span>
          </label>
          <FormFieldError :errors="importFieldErrors.confirm" />

          <button
            type="button"
            class="btn-error"
            :disabled="!canImport || importing"
            @click="runImport"
          >
            <span
              v-if="importing"
              class="material-icons animate-spin text-[20px]"
            >
              sync
            </span>
            {{ importing ? "Importing..." : "Import Snapshot" }}
          </button>
        </div>
      </div>

      <p v-if="importError" class="text-error text-sm mt-4" role="alert">
        {{ importError }}
      </p>
      <MessageList
        class="mt-4"
        title="Errors"
        tone="error"
        :messages="importDetails"
      />

      <TransferResultCard
        v-if="importResult"
        class="mt-6"
        :result="importResult"
      />
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { transferService } from "../../services/transferService";
import DatabaseSummaryCard from "../../components/DatabaseSummaryCard.vue";
import TransferChangesTable from "../../components/TransferChangesTable.vue";
import TransferResultCard from "../../components/TransferResultCard.vue";
import MessageList from "../../components/MessageList.vue";
import PassFailBadge from "../../components/PassFailBadge.vue";
import FormFieldError from "../../components/FormFieldError.vue";
import {
  apiErrorMessage,
  blobErrorMessage,
  fieldErrors,
} from "../../utils/apiErrors";
import { filenameFromDisposition, saveBlob } from "../../utils/download";

// ---- The database this page is talking to --------------------------------

const summary = ref(null);
const summaryLoading = ref(true);
const summaryError = ref("");

const fetchSummary = async (silent = false) => {
  if (!silent) summaryLoading.value = true;
  summaryError.value = "";

  try {
    const response = await transferService.getSummary();
    summary.value = response.data;
  } catch (error) {
    console.error("Failed to fetch the database summary:", error);
    summaryError.value = apiErrorMessage(
      error,
      "Failed to load the database summary.",
    );
  } finally {
    summaryLoading.value = false;
  }
};

// A summary that has not arrived, or failed to arrive, must not block the import
// section: only the API saying so does that.
const importsAllowed = computed(() => summary.value?.imports_allowed !== false);

// ---- Export ---------------------------------------------------------------

const excludeTables = ref("");
const downloading = ref(false);
const exportMessage = ref("");
const exportError = ref("");

const exportParams = () => {
  const tables = excludeTables.value
    .split(",")
    .map((table) => table.trim())
    .filter(Boolean);
  return tables.length > 0 ? { exclude: tables.join(",") } : undefined;
};

// The shape the API uses for its own filename, so a download whose header was
// stripped still sorts next to the ones that kept it.
const fallbackSnapshotFilename = () =>
  `surf-accounting-export-${new Date()
    .toISOString()
    .replace(/[-:]/g, "")
    .replace(/\.\d+Z$/, "Z")}.json`;

const downloadSnapshot = async () => {
  downloading.value = true;
  exportMessage.value = "";
  exportError.value = "";

  try {
    const response = await transferService.exportSnapshot(exportParams());
    const filename =
      filenameFromDisposition(response.headers?.["content-disposition"]) ||
      fallbackSnapshotFilename();
    saveBlob(response.data, filename);
    exportMessage.value = `Downloaded ${filename}.`;
  } catch (error) {
    console.error("Snapshot export failed:", error);
    exportError.value = await blobErrorMessage(
      error,
      "The snapshot could not be exported.",
    );
  } finally {
    downloading.value = false;
  }
};

// ---- Import ---------------------------------------------------------------

const selectedFile = ref(null);
const mode = ref("replace");
const previewing = ref(false);
const preview = ref(null);
const previewError = ref("");
const confirmed = ref(false);
const importing = ref(false);
const importResult = ref(null);
const importError = ref("");
const importDetails = ref([]);
const importFieldErrors = ref({});

const bundle = computed(() => preview.value?.bundle ?? {});
const changes = computed(() => preview.value?.changes ?? []);

const confirmationText = computed(() =>
  mode.value === "replace"
    ? "I understand this overwrites the current data in this database."
    : "I understand this merges the snapshot into the current data.",
);

// Nothing destructive is offered until the API has said the file can be applied
// and the user has ticked the confirmation. The checkbox itself is gated on the
// first of those only, so it stays usable while it is still unticked.
const canConfirm = computed(
  () => importsAllowed.value && preview.value?.importable === true,
);
const canImport = computed(() => canConfirm.value && confirmed.value);

// A preview only describes the file as it was read, so anything that changes the
// request throws it away rather than leaving a stale plan next to a live button.
const resetPreview = () => {
  preview.value = null;
  previewError.value = "";
  importResult.value = null;
  importError.value = "";
  importDetails.value = [];
  importFieldErrors.value = {};
  confirmed.value = false;
};

const handleFileSelect = (event) => {
  selectedFile.value = event.target.files?.[0] ?? null;
  resetPreview();
};

const previewSnapshot = async () => {
  if (!selectedFile.value) return;

  previewing.value = true;
  resetPreview();

  try {
    const response = await transferService.previewSnapshot(
      selectedFile.value,
      mode.value,
    );
    preview.value = response.data;
  } catch (error) {
    console.error("Snapshot preview failed:", error);
    previewError.value = apiErrorMessage(
      error,
      "The snapshot could not be read.",
    );
    importFieldErrors.value = fieldErrors(error);
  } finally {
    previewing.value = false;
  }
};

const runImport = async () => {
  if (!canImport.value) return;

  importing.value = true;
  importError.value = "";
  importDetails.value = [];
  importFieldErrors.value = {};

  try {
    const response = await transferService.importSnapshot(
      selectedFile.value,
      mode.value,
    );
    importResult.value = response.data;
    // The snapshot has been applied, so the plan it came from is spent and the
    // summary behind the card describes a database that no longer exists.
    preview.value = null;
    confirmed.value = false;
    await fetchSummary(true);
  } catch (error) {
    console.error("Snapshot import failed:", error);
    importError.value = apiErrorMessage(
      error,
      "The snapshot was not imported.",
    );
    // A refused import names the fields it rejected; a 409 instead carries a
    // list of reasons under `errors`, which `fieldErrors` would report as a
    // field of that name.
    const fields = fieldErrors(error);
    delete fields.errors;
    importFieldErrors.value = fields;
    importDetails.value = Array.isArray(error.response?.data?.errors)
      ? error.response.data.errors
      : [];
  } finally {
    importing.value = false;
  }
};

onMounted(fetchSummary);
</script>
