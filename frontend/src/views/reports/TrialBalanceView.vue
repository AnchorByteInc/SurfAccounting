<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- Filters -->
    <div class="card flex flex-wrap gap-6 items-end no-print">
      <div class="mb-0">
        <label class="form-label">Start Date</label>
        <DateInput v-model="filters.startDate" />
      </div>
      <div class="mb-0">
        <label class="form-label">End Date</label>
        <DateInput v-model="filters.endDate" />
      </div>
      <button @click="fetchReport" class="btn-primary">Run Report</button>
    </div>

    <div v-if="errorMessage" class="card p-4 text-error font-bold" role="alert">
      {{ errorMessage }}
    </div>

    <div v-if="loading" class="flex justify-center py-12">
      <div
        class="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"
      ></div>
    </div>

    <!-- Report Content -->
    <div v-else-if="reportData" id="report-content" class="space-y-4">
      <div class="card text-center">
        <h2 class="text-xl font-bold uppercase tracking-widest text-on-surface">
          Trial Balance
        </h2>
        <p class="text-muted">
          {{ reportData.start_date }} to {{ reportData.end_date }}
        </p>
      </div>

      <TableCard>
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-3">
            <h3 class="mb-0">Accounts</h3>
            <span
              class="badge"
              :class="
                reportData.balanced
                  ? 'bg-green-100 text-green-800'
                  : 'bg-red-100 text-red-800'
              "
            >
              {{ reportData.balanced ? "Balanced" : "Out of balance" }}
            </span>
          </div>
        </template>

        <table class="standard-table">
          <thead>
            <tr class="uppercase text-[10px] tracking-widest">
              <th>Account</th>
              <th class="text-right">Opening</th>
              <th class="text-right">Debit</th>
              <th class="text-right">Credit</th>
              <th class="text-right">Closing</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in reportData.rows" :key="row.account_id">
              <td class="whitespace-nowrap">
                <AccountRowLabel
                  :label="`${row.account_code} ${row.account_name}`"
                  :is-active="row.is_active"
                />
                <span class="block text-xs text-muted">{{
                  row.account_type
                }}</span>
              </td>
              <td class="whitespace-nowrap text-right text-on-surface">
                {{ formatMoney(row.opening_balance, reportData.currency) }}
              </td>
              <td class="whitespace-nowrap text-right text-on-surface">
                {{ formatMoney(row.debit, reportData.currency) }}
              </td>
              <td class="whitespace-nowrap text-right text-on-surface">
                {{ formatMoney(row.credit, reportData.currency) }}
              </td>
              <td
                class="whitespace-nowrap text-right font-bold text-on-surface"
              >
                {{ formatMoney(row.balance, reportData.currency) }}
              </td>
            </tr>
            <tr v-if="reportData.rows.length === 0">
              <td colspan="5" class="px-6 py-10 text-center text-muted">
                No account had any activity in this period.
              </td>
            </tr>
          </tbody>
          <tfoot class="font-bold bg-background">
            <tr>
              <td class="px-4 py-4 text-on-surface">Total</td>
              <td class="px-4 py-4 text-right text-muted">—</td>
              <td class="px-4 py-4 text-right text-on-surface">
                {{ formatMoney(reportData.total_debit, reportData.currency) }}
              </td>
              <td class="px-4 py-4 text-right text-on-surface">
                {{ formatMoney(reportData.total_credit, reportData.currency) }}
              </td>
              <td class="px-4 py-4 text-right text-on-surface">
                {{
                  reportData.balanced
                    ? "—"
                    : formatMoney(reportData.difference, reportData.currency)
                }}
              </td>
            </tr>
          </tfoot>
        </table>
      </TableCard>

      <div
        v-if="!reportData.balanced"
        class="card p-4 bg-error/10 text-error text-center font-bold no-print"
      >
        The debits and credits do not agree. Difference:
        {{ formatMoney(reportData.difference, reportData.currency) }}
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, reactive } from "vue";
import { reportService } from "../../services/reportService";
import { formatMoney } from "../../utils/currencies";
import AccountRowLabel from "../../components/AccountRowLabel.vue";
import DateInput from "../../components/DateInput.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

const loading = ref(true);
const reportData = ref(null);
const errorMessage = ref("");

const today = new Date().toISOString().split("T")[0];

const filters = reactive({
  // A trial balance normally covers the fiscal year to date: the opening column
  // then shows what the accounts carried in from earlier years.
  startDate: `${new Date().getFullYear()}-01-01`,
  endDate: today,
});

//: The report's whole input, and so the export's too: the range on screen is the
//: range the file covers.
const currentParams = () => ({
  start_date: filters.startDate,
  end_date: filters.endDate,
});

const fetchReport = async () => {
  loading.value = true;
  errorMessage.value = "";
  try {
    const response = await reportService.getTrialBalance(currentParams());
    reportData.value = response.data;
  } catch (error) {
    console.error("Error fetching trial balance:", error);
    errorMessage.value =
      error.response?.data?.message || "Failed to load the trial balance.";
  } finally {
    loading.value = false;
  }
};

const exportPDF = () => {
  reportService.exportToPDF(
    "report-content",
    `Trial-Balance-${filters.startDate}-to-${filters.endDate}.pdf`,
  );
};

// The export is an entry in the bar's "more" menu, and it asks for the report's
// own endpoint with the range on screen, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: reportService.getTrialBalance,
  params: currentParams,
  filename: "trial-balance.csv",
});

const navActions = computed(() => [
  {
    key: "export-pdf",
    label: "Export PDF",
    icon: "download",
    onClick: exportPDF,
  },
  exportCsvAction({ onClick: exportCsv, disabled: exportBusy.value }),
]);

onMounted(() => {
  fetchReport();
});
</script>
