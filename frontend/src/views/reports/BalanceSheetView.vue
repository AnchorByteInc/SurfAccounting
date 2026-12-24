<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- Filters -->
    <div class="card flex flex-wrap gap-6 items-end no-print">
      <div class="mb-0">
        <label class="form-label">As of Date</label>
        <DateInput v-model="filters.date" />
      </div>
      <button @click="fetchReport" class="btn-primary">Run Report</button>
    </div>

    <!-- Report Content -->
    <div id="report-content" class="card p-0 overflow-hidden min-h-[600px]">
      <div class="text-center px-6 pt-12 mb-12">
        <h2 class="text-xl font-bold uppercase tracking-widest text-on-surface">
          Balance Sheet
        </h2>
        <p class="text-muted">As of {{ filters.date }}</p>
      </div>

      <div v-if="loading" class="flex justify-center py-12">
        <div
          class="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"
        ></div>
      </div>

      <div v-else-if="reportData" class="max-w-3xl mx-auto space-y-12 mb-12">
        <!-- Assets -->
        <section>
          <h3
            class="text-lg font-bold border-b border-divider pb-2 mb-6 uppercase tracking-wider text-on-surface"
          >
            Assets
          </h3>

          <div class="space-y-4 px-4">
            <div class="space-y-2">
              <div
                v-for="item in reportData.assets"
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
            </div>

            <div
              class="flex justify-between p-4 bg-background rounded-[10px] font-bold text-lg text-on-surface mt-6"
            >
              <span>Total Assets</span>
              <span>{{
                formatMoney(reportData.total_assets, reportData.currency)
              }}</span>
            </div>
          </div>
        </section>

        <!-- Liabilities and Equity -->
        <section>
          <h3
            class="text-lg font-bold border-b border-divider pb-2 mb-6 uppercase tracking-wider text-on-surface"
          >
            Liabilities & Equity
          </h3>

          <div class="space-y-8 px-4">
            <!-- Liabilities -->
            <div>
              <h4
                class="font-bold text-muted mb-4 uppercase text-xs tracking-widest"
              >
                Liabilities
              </h4>
              <div class="space-y-2 pl-4">
                <div
                  v-for="item in reportData.liabilities"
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
                  class="flex justify-between pt-2 border-t border-divider font-bold text-on-surface mt-4"
                >
                  <span>Total Liabilities</span>
                  <span>{{
                    formatMoney(
                      reportData.total_liabilities,
                      reportData.currency,
                    )
                  }}</span>
                </div>
              </div>
            </div>

            <!-- Equity: the accounts, then the two synthetic rows for earnings
                 that have not been closed into them yet ("PY" / "CY"). -->
            <div>
              <h4
                class="font-bold text-muted mb-4 uppercase text-xs tracking-widest"
              >
                Equity
              </h4>
              <div class="space-y-2 pl-4">
                <div
                  v-for="item in reportData.equity"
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
                  class="flex justify-between pt-2 border-t border-divider font-bold text-on-surface mt-4"
                >
                  <span>Total Equity</span>
                  <span>{{
                    formatMoney(reportData.total_equity, reportData.currency)
                  }}</span>
                </div>
              </div>
            </div>

            <div
              class="flex justify-between p-4 bg-background rounded-[10px] font-bold text-lg text-on-surface"
            >
              <span>Total Liabilities & Equity</span>
              <span>{{
                formatMoney(totalLiabilitiesAndEquity, reportData.currency)
              }}</span>
            </div>
          </div>
        </section>

        <!-- Balance Check: `balanced` is the API's own comparison of the two
             sides, so the view never has to decide what "close enough" means. -->
        <div
          v-if="!reportData.balanced"
          class="p-4 bg-error/10 text-error rounded-[10px] text-center font-bold no-print"
        >
          Warning: Balance sheet is not balanced! Difference:
          {{ formatMoney(difference, reportData.currency) }}
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, onMounted, reactive } from "vue";
import { reportService } from "../../services/reportService";
import { formatMoney } from "../../utils/currencies";
import AccountRowLabel from "../../components/AccountRowLabel.vue";
import DateInput from "../../components/DateInput.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { roundMoney, sumMoney } from "../../utils/money";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

const loading = ref(true);
const reportData = ref(null);

const filters = reactive({
  date: new Date().toISOString().split("T")[0],
});

//: The report's whole input, and so the export's too: the date on screen is the
//: date the file is a balance sheet for.
const currentParams = () => ({ as_of_date: filters.date });

//: Liabilities and equity added up the way the ledger adds them, so the figure
//: printed beside them is the one the API's own `balanced` flag was computed
//: from rather than a cent away from it (Q-08).
const totalLiabilitiesAndEquity = computed(() =>
  sumMoney(
    [reportData.value?.total_liabilities, reportData.value?.total_equity],
    reportData.value?.currency,
  ),
);

//: Assets less that total: the gap the warning names, rounded in the currency.
const difference = computed(() =>
  roundMoney(
    Number(reportData.value?.total_assets || 0) -
      totalLiabilitiesAndEquity.value,
    reportData.value?.currency,
  ),
);

const fetchReport = async () => {
  loading.value = true;
  try {
    const response = await reportService.getBalanceSheet(currentParams());
    reportData.value = response.data;
  } catch (error) {
    console.error("Error fetching balance sheet:", error);
  } finally {
    loading.value = false;
  }
};

const exportPDF = () => {
  reportService.exportToPDF(
    "report-content",
    `Balance-Sheet-${filters.date}.pdf`,
  );
};

// The export is an entry in the bar's "more" menu, and it asks for the report's
// own endpoint with the date on screen, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: reportService.getBalanceSheet,
  params: currentParams,
  filename: "balance-sheet.csv",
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
