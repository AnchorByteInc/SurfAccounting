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
          Statement of Cash Flows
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
        <!-- Operating Activities: the period's result, then the working-capital
             movement that separates it from the cash it produced. -->
        <section>
          <h3
            class="text-lg font-bold border-b border-divider pb-2 mb-6 uppercase tracking-wider text-on-surface"
          >
            Cash flow from Operating Activities
          </h3>
          <div class="space-y-3 px-4 text-on-surface">
            <div class="flex justify-between gap-4">
              <span>Net Income</span>
              <span class="font-medium whitespace-nowrap">{{
                formatMoney(reportData.net_income, reportData.currency)
              }}</span>
            </div>
            <div
              v-if="Number(reportData.change_in_working_capital) !== 0"
              class="flex justify-between gap-4"
            >
              <span>Change in Working Capital</span>
              <span class="font-medium whitespace-nowrap">{{
                formatMoney(
                  reportData.change_in_working_capital,
                  reportData.currency,
                )
              }}</span>
            </div>

            <!-- Every non-cash operating account's effect on cash, which is the
                 detail behind the two lines above. -->
            <div
              v-for="item in reportData.operating_breakdown"
              :key="item.id"
              class="flex justify-between gap-4 pl-6 text-sm italic text-muted"
            >
              <span>{{ item.name }}</span>
              <span class="whitespace-nowrap">{{
                formatMoney(item.change, reportData.currency)
              }}</span>
            </div>

            <div
              class="flex justify-between pt-3 border-t border-divider font-bold mt-4 gap-4"
            >
              <span>Net cash provided by Operating Activities</span>
              <span class="whitespace-nowrap">{{
                formatMoney(reportData.net_operating_cash, reportData.currency)
              }}</span>
            </div>
          </div>
        </section>

        <!-- Investing Activities -->
        <section v-if="hasSection('investing')">
          <h3
            class="text-lg font-bold border-b border-divider pb-2 mb-6 uppercase tracking-wider text-on-surface"
          >
            Cash flow from Investing Activities
          </h3>
          <div class="space-y-3 px-4 text-on-surface">
            <div
              v-for="item in reportData.investing_breakdown"
              :key="item.id"
              class="flex justify-between gap-4 text-sm italic text-muted"
            >
              <span>{{ item.name }}</span>
              <span class="whitespace-nowrap">{{
                formatMoney(item.change, reportData.currency)
              }}</span>
            </div>
            <div
              class="flex justify-between pt-3 border-t border-divider font-bold gap-4"
            >
              <span>Net cash from Investing Activities</span>
              <span class="whitespace-nowrap">{{
                formatMoney(reportData.net_investing_cash, reportData.currency)
              }}</span>
            </div>
          </div>
        </section>

        <!-- Financing Activities -->
        <section v-if="hasSection('financing')">
          <h3
            class="text-lg font-bold border-b border-divider pb-2 mb-6 uppercase tracking-wider text-on-surface"
          >
            Cash flow from Financing Activities
          </h3>
          <div class="space-y-3 px-4 text-on-surface">
            <div
              v-for="item in reportData.financing_breakdown"
              :key="item.id"
              class="flex justify-between gap-4 text-sm italic text-muted"
            >
              <span>{{ item.name }}</span>
              <span class="whitespace-nowrap">{{
                formatMoney(item.change, reportData.currency)
              }}</span>
            </div>
            <div
              class="flex justify-between pt-3 border-t border-divider font-bold gap-4"
            >
              <span>Net cash from Financing Activities</span>
              <span class="whitespace-nowrap">{{
                formatMoney(reportData.net_financing_cash, reportData.currency)
              }}</span>
            </div>
          </div>
        </section>

        <!-- Reconciliation: the three sections against the movement the cash
             accounts actually show. -->
        <div class="pt-6 space-y-4 px-4">
          <div
            class="flex justify-between border-t border-divider pt-4 font-bold text-on-surface gap-4"
          >
            <span>Net increase (decrease) in cash and cash equivalents</span>
            <span class="whitespace-nowrap">{{
              formatMoney(reportData.net_change_in_cash, reportData.currency)
            }}</span>
          </div>
          <div class="flex justify-between text-muted italic gap-4">
            <span>Cash and cash equivalents at beginning of period</span>
            <span class="whitespace-nowrap">{{
              formatMoney(reportData.starting_cash, reportData.currency)
            }}</span>
          </div>
          <div
            class="flex justify-between p-4 bg-background rounded-[10px] font-bold text-lg text-on-surface gap-4"
          >
            <span>Cash and cash equivalents at end of period</span>
            <span class="whitespace-nowrap">{{
              formatMoney(reportData.ending_cash, reportData.currency)
            }}</span>
          </div>

          <!-- The control the statement has to pass: starting cash plus the
               change must equal ending cash. -->
          <div
            class="flex flex-wrap items-center justify-between gap-3 pt-2"
            :data-reconciles="reportData.reconciles ? 'pass' : 'fail'"
          >
            <span
              class="badge"
              :class="
                reportData.reconciles
                  ? 'bg-green-100 text-green-800'
                  : 'bg-red-100 text-red-800'
              "
            >
              {{ reportData.reconciles ? "Reconciled" : "Does not reconcile" }}
            </span>
            <span class="text-sm text-muted">
              Cash accounts moved
              {{ formatMoney(cashMoved, reportData.currency) }}, the sections
              account for
              {{
                formatMoney(reportData.net_change_in_cash, reportData.currency)
              }}
              <template v-if="!reportData.reconciles">
                — difference
                {{ formatMoney(reportData.difference, reportData.currency) }}
              </template>
            </span>
          </div>

          <!-- An account whose cash-flow category is not one of the three the
               statement prints still has to be visible. -->
          <div
            v-if="reportData.uncategorised_accounts?.length"
            class="p-4 bg-error/10 text-error rounded-[10px] text-sm font-bold no-print"
          >
            These accounts are in no cash flow section, so their movement is
            missing from the statement:
            {{ reportData.uncategorised_accounts.join(", ") }}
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
import { roundMoney } from "../../utils/money";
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

// A section is worth printing when it has rows or a non-zero total. The totals
// arrive as strings, so "0.00" has to be coerced before it is compared.
const hasSection = (section) =>
  Boolean(reportData.value?.[`${section}_breakdown`]?.length) ||
  Number(reportData.value?.[`net_${section}_cash`]) !== 0;

//: The report's whole input, and so the export's too: the range on screen is the
//: range the file covers.
const currentParams = () => ({
  start_date: filters.startDate,
  end_date: filters.endDate,
});

//: What the cash accounts moved, rounded in the ledger's currency so the figure
//: matches the sections' own totals rather than trailing a float remainder.
const cashMoved = computed(() =>
  roundMoney(
    Number(reportData.value?.ending_cash || 0) -
      Number(reportData.value?.starting_cash || 0),
    reportData.value?.currency,
  ),
);

const fetchReport = async () => {
  loading.value = true;
  try {
    const response = await reportService.getCashFlow(currentParams());
    reportData.value = response.data;
  } catch (error) {
    console.error("Error fetching cash flow:", error);
  } finally {
    loading.value = false;
  }
};

const exportPDF = () => {
  reportService.exportToPDF(
    "report-content",
    `Cash-Flow-${filters.startDate}-to-${filters.endDate}.pdf`,
  );
};

// The export is an entry in the bar's "more" menu, and it asks for the report's
// own endpoint with the range on screen, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: reportService.getCashFlow,
  params: currentParams,
  filename: "cash-flow.csv",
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
