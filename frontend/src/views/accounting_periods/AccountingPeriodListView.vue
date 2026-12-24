<template>
  <div class="space-y-6">
    <div
      v-if="actionError"
      class="card p-4 bg-error/10 text-error font-bold"
      role="alert"
    >
      {{ actionError }}
    </div>

    <!-- Create New Period Form -->
    <div class="card">
      <h3 class="mb-4">Create New Period</h3>
      <form
        @submit.prevent="handleCreate"
        class="grid grid-cols-1 md:grid-cols-4 gap-6 items-end"
      >
        <div class="mb-0">
          <label class="form-label">Name</label>
          <input
            v-model="newPeriod.name"
            type="text"
            placeholder="e.g. FY 2026 Q1"
            required
            class="form-input"
          />
        </div>
        <div class="mb-0">
          <label class="form-label">Start Date</label>
          <DateInput v-model="newPeriod.start_date" required />
        </div>
        <div class="mb-0">
          <label class="form-label">End Date</label>
          <DateInput v-model="newPeriod.end_date" required />
        </div>
        <div class="mb-0">
          <button type="submit" :disabled="loading" class="btn-primary w-full">
            {{ loading ? "Creating..." : "Create Period" }}
          </button>
        </div>
      </form>
    </div>

    <!-- Year End Close: rolling a fiscal year's result into retained earnings is
         a posting, so it belongs next to the periods that have to be open for it
         to be allowed. -->
    <div class="card">
      <h3 class="mb-2">Close Fiscal Year</h3>
      <p class="text-sm text-muted mb-4">
        Zeroes every revenue and expense account for the year into retained
        earnings. The year's last day has to fall in an open accounting period,
        and a year can only be closed once.
      </p>
      <form
        @submit.prevent="handleYearEndClose"
        class="flex flex-wrap gap-6 items-end"
      >
        <div class="mb-0">
          <label class="form-label" for="fiscal-year">Fiscal Year</label>
          <input
            id="fiscal-year"
            v-model.number="fiscalYear"
            type="number"
            min="1900"
            max="2999"
            step="1"
            required
            class="form-input"
          />
        </div>
        <div class="mb-0">
          <button type="submit" :disabled="closingYear" class="btn-primary">
            {{ closingYear ? "Closing..." : "Close Fiscal Year" }}
          </button>
        </div>
      </form>

      <p v-if="yearEndError" class="text-error font-bold mt-4" role="alert">
        {{ yearEndError }}
      </p>

      <div
        v-if="yearEndResult"
        class="mt-6 border-t border-divider pt-4 space-y-3"
      >
        <p class="font-bold text-on-surface mb-0">
          {{ yearEndResult.message }}
        </p>
        <p class="text-sm text-muted mb-0">
          Journal entry {{ yearEndResult.reference }} dated
          {{ yearEndResult.date }}
        </p>
        <div class="table-scroll">
          <table class="standard-table">
            <thead>
              <tr class="uppercase text-[10px] tracking-widest">
                <th>Description</th>
                <th class="text-right">Debit</th>
                <th class="text-right">Credit</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(line, index) in yearEndResult.lines" :key="index">
                <td class="text-on-surface">{{ line.description }}</td>
                <td class="whitespace-nowrap text-right text-on-surface">
                  {{ formatMoney(line.debit, currency) }}
                </td>
                <td class="whitespace-nowrap text-right text-on-surface">
                  {{ formatMoney(line.credit, currency) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- List of Periods -->
    <TableCard>
      <table class="standard-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Start Date</th>
            <th>End Date</th>
            <th>Status</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="period in periods" :key="period.id">
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ period.name }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ formatDate(period.start_date) }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ formatDate(period.end_date) }}
            </td>
            <td class="whitespace-nowrap">
              <span
                class="badge"
                :class="
                  period.is_closed ? 'btn-error' : 'bg-green-100 text-green-800'
                "
              >
                {{ period.is_closed ? "Closed" : "Open" }}
              </span>
              <!-- Who locked the books and when, and who unlocked them again:
                   reopening a period is the audited undo of a mistaken close. -->
              <span
                v-if="period.closed_at"
                class="block text-xs text-muted mt-1"
              >
                Closed by {{ period.closed_by || "unknown" }} on
                {{ formatDateTime(period.closed_at) }}
              </span>
              <span
                v-if="period.reopened_at"
                class="block text-xs text-muted mt-1"
              >
                Reopened by {{ period.reopened_by || "unknown" }} on
                {{ formatDateTime(period.reopened_at) }}
              </span>
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <button
                  v-if="!period.is_closed"
                  @click="handleClose(period.id)"
                  class="p-2 hover:bg-primary/8 rounded-full text-secondary"
                  title="Close Period"
                >
                  <span class="material-icons text-[20px]">lock</span>
                </button>
                <button
                  v-if="period.is_closed"
                  @click="handleReopen(period.id)"
                  class="p-2 hover:bg-primary/8 rounded-full text-secondary"
                  title="Reopen Period"
                >
                  <span class="material-icons text-[20px]">lock_open</span>
                </button>
                <!-- Delete stays available only for a period that has never been
                     closed: once the books have been signed off, the period is
                     part of the audit trail and has to be reopened instead. -->
                <button
                  v-if="canDelete(period)"
                  @click="handleDelete(period.id)"
                  class="p-2 hover:bg-primary/8 rounded-full text-error"
                  title="Delete"
                >
                  <span class="material-icons text-[20px]">delete</span>
                </button>
              </div>
            </td>
          </tr>
          <tr v-if="periods.length === 0">
            <td colspan="5" class="px-6 py-10 text-center text-muted">
              No accounting periods found.
            </td>
          </tr>
        </tbody>
      </table>
    </TableCard>
  </div>
</template>

<script setup>
import { ref, onMounted } from "vue";
import { accountingPeriodService } from "../../services/accountingPeriodService";
import { reportService } from "../../services/reportService";
import { formatMoney } from "../../utils/currencies";
import { formatDate, formatDateTime } from "../../utils/dates";
import DateInput from "../../components/DateInput.vue";
import TableCard from "../../components/TableCard.vue";
import { useLedgerCurrency } from "../../composables/useLedgerCurrency";

//: The closing entry posts in the ledger's currency, so its lines are shown in
//: the one the settings row records rather than in a hardcoded one (Q-09).
const { currency, load: loadCurrency } = useLedgerCurrency();

const periods = ref([]);
const loading = ref(false);
const actionError = ref("");
const newPeriod = ref({
  name: "",
  start_date: "",
  end_date: "",
});

const fiscalYear = ref(new Date().getFullYear());
const closingYear = ref(false);
const yearEndError = ref("");
const yearEndResult = ref(null);

const fetchPeriods = async () => {
  try {
    const response = await accountingPeriodService.getAccountingPeriods();
    periods.value = response.data;
  } catch (error) {
    console.error("Failed to fetch periods:", error);
    actionError.value =
      error.response?.data?.message || "Failed to load the accounting periods.";
  }
};

// The API's own message is the useful one — "already been closed", "falls in a
// closed accounting period", "no revenue or expense activity" — so it is shown
// as it came rather than replaced by a generic failure.
const messageOf = (error, fallback) =>
  error.response?.data?.message || error.response?.data?.msg || fallback;

const handleCreate = async () => {
  loading.value = true;
  actionError.value = "";
  try {
    await accountingPeriodService.createAccountingPeriod(newPeriod.value);
    newPeriod.value = { name: "", start_date: "", end_date: "" };
    await fetchPeriods();
  } catch (error) {
    console.error("Failed to create period:", error);
    actionError.value = messageOf(error, "Failed to create the period.");
  } finally {
    loading.value = false;
  }
};

const handleClose = async (id) => {
  if (
    !confirm(
      "Are you sure you want to close this accounting period? This will lock all transactions within its date range.",
    )
  ) {
    return;
  }
  actionError.value = "";
  try {
    await accountingPeriodService.closeAccountingPeriod(id);
    await fetchPeriods();
  } catch (error) {
    console.error("Failed to close period:", error);
    actionError.value = messageOf(error, "Failed to close the period.");
  }
};

const handleReopen = async (id) => {
  if (
    !confirm(
      "Reopen this accounting period? Postings will be accepted in its date range again, and the reopen is recorded against your name.",
    )
  ) {
    return;
  }
  actionError.value = "";
  try {
    await accountingPeriodService.reopenAccountingPeriod(id);
    await fetchPeriods();
  } catch (error) {
    console.error("Failed to reopen period:", error);
    actionError.value = messageOf(error, "Failed to reopen the period.");
  }
};

const handleDelete = async (id) => {
  if (!confirm("Are you sure you want to delete this accounting period?")) {
    return;
  }
  actionError.value = "";
  try {
    await accountingPeriodService.deleteAccountingPeriod(id);
    await fetchPeriods();
  } catch (error) {
    console.error("Failed to delete period:", error);
    actionError.value = messageOf(error, "Failed to delete the period.");
  }
};

// A period that was ever closed keeps its audit trail, so it can only be
// reopened, never deleted.
const canDelete = (period) => !period.is_closed && !period.closed_at;

const handleYearEndClose = async () => {
  const year = Number(fiscalYear.value);
  if (
    !confirm(
      `Close fiscal year ${year}? Every revenue and expense account for that year will be zeroed into retained earnings by a journal entry.`,
    )
  ) {
    return;
  }
  closingYear.value = true;
  yearEndError.value = "";
  yearEndResult.value = null;
  try {
    const response = await reportService.closeFiscalYear(year);
    yearEndResult.value = response.data;
    await fetchPeriods();
  } catch (error) {
    console.error("Failed to close fiscal year:", error);
    yearEndError.value = messageOf(error, "Failed to close the fiscal year.");
  } finally {
    closingYear.value = false;
  }
};

onMounted(() => {
  loadCurrency();
  fetchPeriods();
});
</script>
