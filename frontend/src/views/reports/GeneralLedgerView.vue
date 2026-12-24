<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- Filters -->
    <div class="card flex flex-wrap gap-6 items-end no-print">
      <div class="mb-0 min-w-[240px]">
        <label class="form-label" for="gl-account">Account</label>
        <select id="gl-account" v-model="filters.accountId" class="form-select">
          <option value="" disabled>Select an account</option>
          <option
            v-for="account in accounts"
            :key="account.id"
            :value="account.id"
          >
            {{ account.code }} {{ account.name }}
          </option>
        </select>
      </div>
      <div class="mb-0">
        <label class="form-label">Start Date</label>
        <DateInput v-model="filters.startDate" />
      </div>
      <div class="mb-0">
        <label class="form-label">End Date</label>
        <DateInput v-model="filters.endDate" />
      </div>
      <button
        @click="fetchReport"
        :disabled="!filters.accountId"
        class="btn-primary"
      >
        Run Report
      </button>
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
          General Ledger
        </h2>
        <p class="text-muted">
          {{ reportData.account.code }} {{ reportData.account.name }} ·
          {{ reportData.start_date }} to {{ reportData.end_date }}
        </p>
        <p class="text-muted text-sm mt-2">
          Opening balance
          {{ formatMoney(reportData.opening_balance, reportData.currency) }}
        </p>
      </div>

      <TableCard>
        <table class="standard-table">
          <thead>
            <tr class="uppercase text-[10px] tracking-widest">
              <th>Date</th>
              <th>Reference</th>
              <th>Description</th>
              <th class="text-right">Debit</th>
              <th class="text-right">Credit</th>
              <th class="text-right">Balance</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="line in reportData.lines" :key="line.line_id">
              <td class="whitespace-nowrap text-muted">{{ line.date }}</td>
              <td class="whitespace-nowrap font-medium text-on-surface">
                {{ line.reference }}
                <span
                  v-if="line.source_module"
                  class="block text-xs text-muted"
                >
                  {{ line.source_module }}
                </span>
              </td>
              <td class="text-muted">
                {{ line.description || line.memo || "—" }}
              </td>
              <td class="whitespace-nowrap text-right text-on-surface">
                {{ formatMoney(line.debit, reportData.currency) }}
              </td>
              <td class="whitespace-nowrap text-right text-on-surface">
                {{ formatMoney(line.credit, reportData.currency) }}
              </td>
              <td
                class="whitespace-nowrap text-right font-bold text-on-surface"
              >
                {{ formatMoney(line.balance, reportData.currency) }}
              </td>
            </tr>
            <tr v-if="reportData.lines.length === 0">
              <td colspan="6" class="px-6 py-10 text-center text-muted">
                Nothing was posted to this account in this period.
              </td>
            </tr>
          </tbody>
          <tfoot class="font-bold bg-background">
            <tr>
              <td colspan="3" class="px-4 py-4 text-on-surface">Total</td>
              <td class="px-4 py-4 text-right text-on-surface">
                {{ formatMoney(reportData.total_debit, reportData.currency) }}
              </td>
              <td class="px-4 py-4 text-right text-on-surface">
                {{ formatMoney(reportData.total_credit, reportData.currency) }}
              </td>
              <td class="px-4 py-4 text-right text-on-surface">
                {{
                  formatMoney(reportData.closing_balance, reportData.currency)
                }}
              </td>
            </tr>
          </tfoot>
        </table>
      </TableCard>

      <div class="card flex justify-between font-bold text-on-surface">
        <span>Closing balance</span>
        <span>{{
          formatMoney(reportData.closing_balance, reportData.currency)
        }}</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, reactive } from "vue";
import { reportService } from "../../services/reportService";
import accountService from "../../services/accountService";
import { formatMoney } from "../../utils/currencies";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import DateInput from "../../components/DateInput.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

const loading = ref(true);
const reportData = ref(null);
const accounts = ref([]);
const errorMessage = ref("");

const today = new Date().toISOString().split("T")[0];

const filters = reactive({
  accountId: "",
  startDate: `${new Date().getFullYear()}-01-01`,
  endDate: today,
});

// The picker needs every account, not the first page of them: the one whose
// activity is being traced is usually not among the first ten. It asks for the
// API's largest page rather than for "everything", which the API no longer
// answers (Q-01).
const fetchAccounts = async () => {
  try {
    const response = await accountService.getAccounts({
      per_page: PICKER_PAGE_SIZE,
    });
    accounts.value = response.data.accounts || [];
    if (!filters.accountId && accounts.value.length) {
      filters.accountId = accounts.value[0].id;
    }
  } catch (error) {
    console.error("Error fetching accounts:", error);
    errorMessage.value =
      error.response?.data?.message || "Failed to load the chart of accounts.";
  }
};

//: The report's whole input, and so the export's too: the account and the range
//: on screen are what the file is a ledger of.
const currentParams = () => ({
  account_id: filters.accountId,
  start_date: filters.startDate,
  end_date: filters.endDate,
});

const fetchReport = async () => {
  if (!filters.accountId) return;
  loading.value = true;
  errorMessage.value = "";
  try {
    const response = await reportService.getGeneralLedger(currentParams());
    reportData.value = response.data;
  } catch (error) {
    console.error("Error fetching general ledger:", error);
    reportData.value = null;
    errorMessage.value =
      error.response?.data?.message || "Failed to load the general ledger.";
  } finally {
    loading.value = false;
  }
};

const exportPDF = () => {
  reportService.exportToPDF(
    "report-content",
    `General-Ledger-${filters.startDate}-to-${filters.endDate}.pdf`,
  );
};

// The export is an entry in the bar's "more" menu, and it asks for the report's
// own endpoint with the account and range on screen, read when it is pressed.
// There is nothing to export until an account has been chosen, and the entry
// stays out of the menu until there is.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: reportService.getGeneralLedger,
  params: currentParams,
  filename: "general-ledger.csv",
});

const navActions = computed(() => [
  {
    key: "export-pdf",
    label: "Export PDF",
    icon: "download",
    onClick: exportPDF,
  },
  exportCsvAction({
    onClick: exportCsv,
    disabled: exportBusy.value || !filters.accountId,
  }),
]);

onMounted(async () => {
  await fetchAccounts();
  await fetchReport();
});
</script>
