<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- Filters -->
    <div class="card">
      <form
        class="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-4 gap-4 items-end"
        @submit.prevent="applyFilters"
      >
        <div>
          <label class="form-label" for="audit-actor">Who</label>
          <select
            id="audit-actor"
            v-model="filters.actor"
            class="form-select"
            @change="applyFilters"
          >
            <option value="">Anyone</option>
            <option v-for="actor in facets.actors" :key="actor" :value="actor">
              {{ actor }}
            </option>
          </select>
        </div>

        <div>
          <label class="form-label" for="audit-entity">What</label>
          <select
            id="audit-entity"
            v-model="filters.entity"
            class="form-select"
            @change="applyFilters"
          >
            <option value="">Any table</option>
            <option
              v-for="entity in facets.entities"
              :key="entity"
              :value="entity"
            >
              {{ entity }}
            </option>
          </select>
        </div>

        <div>
          <label class="form-label" for="audit-action">Action</label>
          <select
            id="audit-action"
            v-model="filters.action"
            class="form-select"
            @change="applyFilters"
          >
            <option value="">Any action</option>
            <option
              v-for="action in facets.actions"
              :key="action"
              :value="action"
            >
              {{ action }}
            </option>
          </select>
        </div>

        <div>
          <label class="form-label" for="audit-source">Came through</label>
          <select
            id="audit-source"
            v-model="filters.source"
            class="form-select"
            @change="applyFilters"
          >
            <option value="">Anywhere</option>
            <option
              v-for="source in facets.sources"
              :key="source"
              :value="source"
            >
              {{ source }}
            </option>
          </select>
        </div>

        <div>
          <label class="form-label" for="audit-start">From</label>
          <DateInput
            id="audit-start"
            v-model="filters.start_date"
            placeholder="Any day"
          />
        </div>

        <div>
          <label class="form-label" for="audit-end">To</label>
          <DateInput
            id="audit-end"
            v-model="filters.end_date"
            placeholder="Any day"
          />
        </div>

        <div class="lg:col-span-2">
          <label class="form-label" for="audit-search">Search</label>
          <input
            id="audit-search"
            v-model="filters.q"
            type="search"
            class="form-input"
            placeholder="A value, a request path…"
          />
        </div>

        <div class="lg:col-span-4 flex flex-wrap justify-end gap-3">
          <button type="button" class="btn-secondary" @click="clearFilters">
            Clear
          </button>
          <button type="submit" class="btn-primary" :disabled="loading">
            {{ loading ? "Reading..." : "Apply Filters" }}
          </button>
        </div>
      </form>
    </div>

    <p
      v-if="error"
      class="card p-4 bg-error/10 text-error font-bold"
      role="alert"
    >
      {{ error }}
    </p>

    <div
      v-if="loading && entries.length === 0"
      class="flex justify-center py-12"
    >
      <div
        class="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"
      ></div>
    </div>

    <TableCard v-else>
      <template #header>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="text-lg font-bold">Every change, newest first</h2>
          <p class="text-sm text-muted m-0">
            {{ total }} {{ total === 1 ? "entry" : "entries" }}
          </p>
        </div>
      </template>

      <table class="standard-table">
        <thead>
          <tr>
            <th>When</th>
            <th>Who</th>
            <th>What</th>
            <th>Fields changed</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <template v-for="entry in entries" :key="entry.id">
            <tr class="cursor-pointer" @click="toggle(entry.id)">
              <td class="whitespace-nowrap text-muted">
                {{ formatDateTime(entry.created_at) }}
              </td>
              <td class="whitespace-nowrap">
                <span class="font-medium text-on-surface">{{
                  entry.actor
                }}</span>
                <span class="chip ml-2">{{ entry.credential }}</span>
                <span v-if="entry.api_key_id" class="block text-xs text-muted">
                  API key #{{ entry.api_key_id }}
                </span>
              </td>
              <td class="whitespace-nowrap">
                <span class="font-medium text-on-surface">{{
                  entry.entity
                }}</span>
                <span v-if="entry.entity_id" class="text-muted"
                  >#{{ entry.entity_id }}</span
                >
                <span class="badge bg-primary/10 text-primary ml-2">{{
                  entry.action
                }}</span>
              </td>
              <td class="text-muted">{{ changeSummary(entry) }}</td>
              <td class="whitespace-nowrap text-right">
                <button
                  type="button"
                  class="p-2 hover:bg-primary/8 rounded-full text-primary"
                  :title="
                    isExpanded(entry.id)
                      ? 'Hide the details'
                      : 'Show the details'
                  "
                  :aria-label="
                    isExpanded(entry.id)
                      ? 'Hide the details of this entry'
                      : 'Show the details of this entry'
                  "
                  :aria-expanded="isExpanded(entry.id)"
                  @click.stop="toggle(entry.id)"
                >
                  <span class="material-icons text-[20px]">{{
                    isExpanded(entry.id) ? "expand_less" : "expand_more"
                  }}</span>
                </button>
              </td>
            </tr>

            <!-- The field-level before and after, and how the change arrived -->
            <tr v-if="isExpanded(entry.id)" class="bg-primary/5">
              <td colspan="5">
                <div class="space-y-4">
                  <table
                    v-if="changeEntries(entry).length > 0"
                    class="standard-table"
                  >
                    <thead>
                      <tr class="uppercase text-[10px] tracking-widest">
                        <th>Field</th>
                        <th>Before</th>
                        <th>After</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr
                        v-for="[field, pair] in changeEntries(entry)"
                        :key="field"
                      >
                        <td class="whitespace-nowrap font-mono text-xs">
                          {{ field }}
                        </td>
                        <td class="text-muted">
                          <span class="line-through">{{
                            changeValue(pair?.[0])
                          }}</span>
                        </td>
                        <td class="font-bold text-on-surface">
                          {{ changeValue(pair?.[1]) }}
                        </td>
                      </tr>
                    </tbody>
                  </table>

                  <p v-else class="text-sm text-muted m-0">
                    No field changes were recorded for this entry.
                  </p>

                  <dl
                    class="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2 m-0 text-xs"
                  >
                    <div v-for="detail in detailsOf(entry)" :key="detail.label">
                      <dt
                        class="font-bold uppercase tracking-wide text-muted inline"
                      >
                        {{ detail.label }}:
                      </dt>
                      <dd class="inline m-0 ml-2 break-all text-on-surface">
                        {{ detail.value }}
                      </dd>
                    </div>
                  </dl>
                </div>
              </td>
            </tr>
          </template>

          <tr v-if="entries.length === 0">
            <td colspan="5" class="px-6 py-10 text-center text-muted">
              <template v-if="error">
                The trail could not be read. The message above says why.
              </template>
              <template v-else>
                No entries match these filters. Clear them to read the whole
                trail.
              </template>
            </td>
          </tr>
        </tbody>
      </table>

      <template #footer>
        <TablePagination
          :current-page="currentPage"
          :total-pages="totalPages"
          @change="goToPage"
        />
      </template>
    </TableCard>
  </div>
</template>

<script setup>
// The audit trail (M-12): every change the API recorded, who made it, through
// which credential, and the before and after of each field.
//
// Two decisions are worth stating:
//
// * **The filters offer what the trail contains**, not a list written here. The
//   facets endpoint reads the distinct actors, tables, actions and sources out of
//   the table, so a blueprint or an MCP tool added later shows up in the
//   dropdowns without this file changing — and a value that no longer occurs
//   stops being offered.
// * **Nothing is redacted on this side.** The API records secrets as
//   `[redacted]` when it writes the row; a screen that hid more would be hiding
//   the record rather than protecting it.
//
// The identifier filters match exactly (that is what the dropdowns hand back) and
// `q` is the loose one: it searches the recorded change and the request path, so
// a value can be found by something that appears nowhere else.
import { onMounted, reactive, ref, computed } from "vue";
import auditService from "../../services/auditService";
import DateInput from "../../components/DateInput.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import { apiErrorMessage } from "../../utils/apiErrors";
import { formatDateTime } from "../../utils/dates";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

//: Matches the API's own default page size, so "page 1" is the same set of rows.
const PER_PAGE = 25;

const entries = ref([]);
const total = ref(0);
const currentPage = ref(1);
const totalPages = ref(1);
const loading = ref(false);
const error = ref("");

const facets = reactive({
  actors: [],
  entities: [],
  actions: [],
  sources: [],
});

const filters = reactive({
  actor: "",
  entity: "",
  action: "",
  source: "",
  start_date: "",
  end_date: "",
  q: "",
});

const expandedIds = ref([]);

const isExpanded = (id) => expandedIds.value.includes(id);

const toggle = (id) => {
  expandedIds.value = isExpanded(id)
    ? expandedIds.value.filter((value) => value !== id)
    : [...expandedIds.value, id];
};

// ---- Reading the trail ----------------------------------------------------

/**
 * The filters that were actually set, as the API takes them.
 *
 * An empty string would be sent as `?actor=` and read by the API as "no filter"
 * anyway, but leaving it out keeps the address bar and the request log honest
 * about what was asked for. The export asks for the same set, so the file is the
 * trail the screen is filtered to rather than the whole table.
 */
const filterParams = () => {
  const params = {};
  Object.entries(filters).forEach(([key, value]) => {
    const trimmed = typeof value === "string" ? value.trim() : value;
    if (trimmed) params[key] = trimmed;
  });
  return params;
};

// The export is an entry in the bar's "more" menu, and it asks for the same
// filters the trail is showing, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: auditService.getEntries,
  params: filterParams,
  filename: "entries.csv",
});

const navActions = computed(() => [
  exportCsvAction({ onClick: exportCsv, disabled: exportBusy.value }),
]);

const currentParams = () => ({
  page: currentPage.value,
  per_page: PER_PAGE,
  ...filterParams(),
});

const fetchEntries = async () => {
  loading.value = true;
  error.value = "";
  try {
    const response = await auditService.getEntries(currentParams());
    const data = response.data || {};
    entries.value = data.entries || [];
    total.value = data.total || 0;
    currentPage.value = data.current_page || 1;
    totalPages.value = Math.max(data.pages || 1, 1);
  } catch (err) {
    console.error("Failed to read the audit trail:", err);
    entries.value = [];
    total.value = 0;
    totalPages.value = 1;
    error.value = apiErrorMessage(err, "The audit trail could not be read.");
  } finally {
    loading.value = false;
  }
};

const fetchFacets = async () => {
  try {
    const response = await auditService.getFacets();
    const data = response.data || {};
    facets.actors = data.actors || [];
    facets.entities = data.entities || [];
    facets.actions = data.actions || [];
    facets.sources = data.sources || [];
  } catch (err) {
    // A dropdown with nothing in it still lets the dates and the search work, so
    // this is not worth an error banner of its own.
    console.error("Failed to read the audit trail's filter values:", err);
  }
};

// A filter that changed describes a different set of rows, so the page goes back
// to the first one: page 7 of the previous search does not exist in this one.
const applyFilters = () => {
  currentPage.value = 1;
  fetchEntries();
};

const clearFilters = () => {
  Object.keys(filters).forEach((key) => {
    filters[key] = "";
  });
  applyFilters();
};

const goToPage = (page) => {
  currentPage.value = page;
  fetchEntries();
};

// ---- Rendering one entry --------------------------------------------------

const changeEntries = (entry) => {
  const changes = entry?.changes;
  if (!changes || typeof changes !== "object") return [];
  return Object.entries(changes);
};

//: The summary column: which fields moved, without opening the row.
const changeSummary = (entry) => {
  const fields = changeEntries(entry).map(([field]) => field);
  if (fields.length === 0) return "—";
  const shown = fields.slice(0, 3).join(", ");
  return fields.length > 3 ? `${shown} +${fields.length - 3} more` : shown;
};

//: One side of a change as text. `null` is a real value here — a field that was
//: empty and now is not — so it reads as a dash rather than as the word "null".
const changeValue = (value) => {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
};

const detailsOf = (entry) =>
  [
    { label: "Source", value: entry.source },
    { label: "Request", value: entry.request_id },
    { label: "Method", value: entry.method },
    { label: "Path", value: entry.path },
    { label: "IP", value: entry.ip },
    { label: "Entry", value: `#${entry.id}` },
  ].filter((detail) => detail.value);

onMounted(() => {
  fetchFacets();
  fetchEntries();
});
</script>
