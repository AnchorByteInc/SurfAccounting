<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- Filters -->
    <div class="card flex flex-wrap gap-6 items-end no-print">
      <div class="mb-0 min-w-[240px]">
        <label class="form-label" for="statement-party">{{ partyLabel }}</label>
        <select
          id="statement-party"
          v-model="filters.partyId"
          class="form-select"
        >
          <option value="" disabled>Select a {{ kind }}</option>
          <option v-for="party in parties" :key="party.id" :value="party.id">
            {{ party.name }}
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
        :disabled="!filters.partyId"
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
          {{ isCustomer ? "Customer" : "Vendor" }} Statement
        </h2>
        <p class="font-bold text-on-surface mb-0">
          {{ reportData.counterparty.name }}
        </p>
        <p v-if="reportData.counterparty.email" class="text-muted">
          {{ reportData.counterparty.email }}
        </p>
        <p class="text-muted">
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
              <th>Description</th>
              <th>Reference</th>
              <th class="text-right">Debit</th>
              <th class="text-right">Credit</th>
              <th class="text-right">Balance</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(line, index) in reportData.lines" :key="index">
              <td class="whitespace-nowrap text-muted">{{ line.date }}</td>
              <td class="text-on-surface">{{ line.description }}</td>
              <td class="whitespace-nowrap text-muted">
                {{ line.reference || "—" }}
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
                Nothing was posted for this {{ kind }} in this period.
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

      <div class="card flex justify-between font-bold text-lg text-on-surface">
        <span>Closing balance</span>
        <span>{{
          formatMoney(reportData.closing_balance, reportData.currency)
        }}</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, onMounted, reactive } from "vue";
import { reportService } from "../../services/reportService";
import customerService from "../../services/customerService";
import vendorService from "../../services/vendorService";
import { formatMoney } from "../../utils/currencies";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import DateInput from "../../components/DateInput.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import { useCsvExport } from "../../composables/useCsvExport";
import { exportCsvAction } from "../../utils/navActions";

// One view for both statements: the customer and the vendor statement are the
// same table over a different endpoint, so only the party list and the request
// differ. The route passes which one it is.
const props = defineProps({
  kind: {
    type: String,
    default: "customer",
    validator: (value) => ["customer", "vendor"].includes(value),
  },
});

const isCustomer = computed(() => props.kind === "customer");
const partyLabel = computed(() => (isCustomer.value ? "Customer" : "Vendor"));

const loading = ref(true);
const reportData = ref(null);
const parties = ref([]);
const errorMessage = ref("");

const filters = reactive({
  partyId: "",
  startDate: `${new Date().getFullYear()}-01-01`,
  endDate: new Date().toISOString().split("T")[0],
});

const fetchParties = async () => {
  try {
    // A picker, not a page: the party whose statement is wanted is rarely the
    // first one the API would send (Q-01).
    const response = isCustomer.value
      ? await customerService.getCustomers({ per_page: PICKER_PAGE_SIZE })
      : await vendorService.getVendors({ per_page: PICKER_PAGE_SIZE });
    parties.value =
      (isCustomer.value ? response.data.customers : response.data.vendors) ||
      [];
    if (!filters.partyId && parties.value.length) {
      filters.partyId = parties.value[0].id;
    }
  } catch (error) {
    console.error(`Error fetching ${props.kind}s:`, error);
    errorMessage.value =
      error.response?.data?.message || `Failed to load the ${props.kind} list.`;
  }
};

//: The statement's whole input, and so the export's too: the party and the range
//: on screen are what the file is a statement of.
const currentParams = () =>
  isCustomer.value
    ? {
        customer_id: filters.partyId,
        start_date: filters.startDate,
        end_date: filters.endDate,
      }
    : {
        vendor_id: filters.partyId,
        start_date: filters.startDate,
        end_date: filters.endDate,
      };

//: The side the screen is showing, so the export asks the same endpoint the table
//: was filled from.
const statementRequest = computed(() =>
  isCustomer.value
    ? reportService.getCustomerStatement
    : reportService.getVendorStatement,
);

//: What the API calls the file, matching the side being shown.
const exportFilename = computed(() => `${props.kind}-statement.csv`);

const fetchReport = async () => {
  if (!filters.partyId) return;
  loading.value = true;
  errorMessage.value = "";
  try {
    const response = await statementRequest.value(currentParams());
    reportData.value = response.data;
  } catch (error) {
    console.error(`Error fetching ${props.kind} statement:`, error);
    reportData.value = null;
    errorMessage.value =
      error.response?.data?.message ||
      `Failed to load the ${props.kind} statement.`;
  } finally {
    loading.value = false;
  }
};

const exportPDF = () => {
  const name = reportData.value?.counterparty?.name || props.kind;
  reportService.exportToPDF(
    "report-content",
    `${isCustomer.value ? "Customer" : "Vendor"}-Statement-${name}-` +
      `${filters.startDate}-to-${filters.endDate}.pdf`,
  );
};

// The export is the statement's own request, so the file is the statement on
// screen; there is nothing to export until a party has been chosen, and the
// entry stays out of the menu until there is.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: statementRequest,
  params: currentParams,
  filename: exportFilename,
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
    disabled: exportBusy.value || !filters.partyId,
  }),
]);

onMounted(async () => {
  await fetchParties();
  await fetchReport();
});
</script>
