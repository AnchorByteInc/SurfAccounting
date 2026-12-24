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

    <!-- Report Content -->
    <div id="report-content" class="card p-0 overflow-hidden min-h-[600px]">
      <div class="text-center px-6 pt-12 mb-12">
        <h2 class="text-xl font-bold uppercase tracking-widest text-on-surface">
          Income Statement
        </h2>
        <p class="text-muted">
          {{ filters.startDate }} to {{ filters.endDate }}
        </p>
      </div>

      <div v-if="loading" class="flex justify-center py-12">
        <div
          class="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"
        ></div>
      </div>

      <div v-else-if="reportData" class="max-w-3xl mx-auto space-y-12 mb-12">
        <!-- Revenue -->
        <section>
          <h3
            class="text-lg font-bold border-b border-divider pb-2 mb-6 uppercase tracking-wider text-on-surface"
          >
            Revenue
          </h3>
          <div class="space-y-2 px-4">
            <div
              v-for="item in reportData.revenue"
              :key="item.account_code"
              class="flex justify-between gap-4"
            >
              <AccountRowLabel
                :label="item.account_name"
                :level="item.level"
                :is-active="item.is_active"
              />
              <span class="font-medium text-on-surface whitespace-nowrap">{{
                formatMoney(item.balance, reportData.currency)
              }}</span>
            </div>
            <div
              class="flex justify-between pt-3 border-t border-divider font-bold text-on-surface mt-4"
            >
              <span>Total Revenue</span>
              <span>{{
                formatMoney(reportData.total_revenue, reportData.currency)
              }}</span>
            </div>
          </div>
        </section>

        <!-- Expenses -->
        <section>
          <h3
            class="text-lg font-bold border-b border-divider pb-2 mb-6 uppercase tracking-wider text-on-surface"
          >
            Expenses
          </h3>
          <div class="space-y-2 px-4">
            <div
              v-for="item in reportData.expenses"
              :key="item.account_code"
              class="flex justify-between gap-4"
            >
              <AccountRowLabel
                :label="item.account_name"
                :level="item.level"
                :is-active="item.is_active"
              />
              <span class="font-medium text-on-surface whitespace-nowrap">{{
                formatMoney(item.balance, reportData.currency)
              }}</span>
            </div>
            <div
              class="flex justify-between pt-3 border-t border-divider font-bold text-on-surface mt-4"
            >
              <span>Total Expenses</span>
              <span>{{
                formatMoney(reportData.total_expenses, reportData.currency)
              }}</span>
            </div>
          </div>
        </section>

        <!-- Net Income -->
        <div class="pt-6 px-4">
          <div
            class="flex justify-between p-4 bg-background rounded-[10px] font-bold text-lg text-on-surface"
          >
            <span>Net Income</span>
            <span
              :class="
                Number(reportData.net_income) >= 0
                  ? 'text-primary'
                  : 'text-error'
              "
            >
              {{ formatMoney(reportData.net_income, reportData.currency) }}
            </span>
          </div>
        </div>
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
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

const loading = ref(true);
const reportData = ref(null);

const filters = reactive({
  startDate: new Date(new Date().getFullYear(), new Date().getMonth(), 1)
    .toISOString()
    .split("T")[0],
  endDate: new Date().toISOString().split("T")[0],
});

//: The report's whole input, and so the export's too: the range on screen is the
//: range the file covers.
const currentParams = () => ({
  start_date: filters.startDate,
  end_date: filters.endDate,
});

const fetchReport = async () => {
  loading.value = true;
  try {
    const response = await reportService.getIncomeStatement(currentParams());
    reportData.value = response.data;
  } catch (error) {
    console.error("Error fetching income statement:", error);
  } finally {
    loading.value = false;
  }
};

const exportPDF = () => {
  reportService.exportToPDF(
    "report-content",
    `Income-Statement-${filters.startDate}-to-${filters.endDate}.pdf`,
  );
};

// The export is an entry in the bar's "more" menu, and it asks for the report's
// own endpoint with the range on screen, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: reportService.getIncomeStatement,
  params: currentParams,
  filename: "income-statement.csv",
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
