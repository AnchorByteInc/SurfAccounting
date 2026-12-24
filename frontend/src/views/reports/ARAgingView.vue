<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- Report Content -->
    <div id="report-content" class="card p-0 overflow-hidden min-h-[600px]">
      <div class="text-center px-6 pt-12 mb-12">
        <h2 class="text-xl font-bold uppercase tracking-widest text-on-surface">
          Accounts Receivable Aging
        </h2>
        <p class="text-muted">As of {{ reportData?.as_of_date || today }}</p>
      </div>

      <div v-if="loading" class="flex justify-center py-12">
        <div
          class="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"
        ></div>
      </div>

      <AgingReportTable
        v-else-if="reportData"
        party-label="Customer"
        name-key="customer_name"
        :rows="rows"
        :summary="reportData.summary"
        :currency="reportData.currency"
      />
    </div>
  </div>
</template>

<script setup>
import { computed, ref, onMounted } from "vue";
import { reportService } from "../../services/reportService";
import AgingReportTable from "../../components/AgingReportTable.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

const loading = ref(true);
const reportData = ref(null);
const today = new Date().toISOString().split("T")[0];

// `by_counterparty` is the canonical key; `by_customer` is the legacy alias the
// API still sends.
const rows = computed(
  () =>
    reportData.value?.by_counterparty || reportData.value?.by_customer || [],
);

//: The report's whole input, and so the export's too: the date the aging was run
//: for is the one on screen, so the file cannot be an aging as of another day.
const currentParams = () => ({ as_of_date: reportData.value?.as_of_date });

const fetchReport = async () => {
  loading.value = true;
  try {
    const response = await reportService.getARAging(currentParams());
    reportData.value = response.data;
  } catch (error) {
    console.error("Error fetching A/R aging:", error);
  } finally {
    loading.value = false;
  }
};

const exportPDF = () => {
  reportService.exportToPDF("report-content", `AR-Aging-${today}.pdf`);
};

// The export is an entry in the bar's "more" menu, and it asks for the aging of
// the day on screen, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: reportService.getARAging,
  params: currentParams,
  filename: "ar-aging.csv",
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
