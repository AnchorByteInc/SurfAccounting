<template>
  <div class="space-y-6">
    <div v-if="loading" class="flex justify-center items-center h-64">
      <div
        class="animate-spin rounded-full h-12 w-12 border-b-2 border-primary"
      ></div>
    </div>

    <div
      v-else-if="error"
      class="mx-4 p-4 rounded-lg bg-error/10 text-error font-bold"
      role="alert"
    >
      <p>Error: {{ error }}</p>
    </div>

    <div v-else class="space-y-10">
      <!-- Dashboard UI cards -->
      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        <div class="card card-hover">
          <p
            class="text-[10px] font-bold text-muted uppercase tracking-widest mb-2"
          >
            Monthly Revenue
          </p>
          <p class="text-2xl font-bold text-primary">
            {{ formatMoney(metrics.revenue, metrics.currency) }}
          </p>
        </div>
        <div class="card card-hover">
          <p
            class="text-[10px] font-bold text-muted uppercase tracking-widest mb-2"
          >
            Monthly Expenses
          </p>
          <p class="text-2xl font-bold text-error">
            {{ formatMoney(metrics.expenses, metrics.currency) }}
          </p>
        </div>
        <div class="card card-hover">
          <p
            class="text-[10px] font-bold text-muted uppercase tracking-widest mb-2"
          >
            Monthly Net Income
          </p>
          <p
            class="text-2xl font-bold"
            :class="
              Number(metrics.net_income) >= 0 ? 'text-primary' : 'text-error'
            "
          >
            {{ formatMoney(metrics.net_income, metrics.currency) }}
          </p>
        </div>
        <div class="card card-hover">
          <p
            class="text-[10px] font-bold text-muted uppercase tracking-widest mb-2"
          >
            Outstanding A/R
          </p>
          <p class="text-2xl font-bold text-on-surface">
            {{ formatMoney(metrics.outstanding_ar, metrics.currency) }}
          </p>
        </div>
        <div class="card card-hover">
          <p
            class="text-[10px] font-bold text-muted uppercase tracking-widest mb-2"
          >
            Outstanding A/P
          </p>
          <p class="text-2xl font-bold text-on-surface">
            {{ formatMoney(metrics.outstanding_ap, metrics.currency) }}
          </p>
        </div>
        <div class="card card-hover">
          <p
            class="text-[10px] font-bold text-muted uppercase tracking-widest mb-2"
          >
            Total Cash Balance
          </p>
          <p class="text-2xl font-bold text-primary">
            {{ formatMoney(metrics.cash_balance, metrics.currency) }}
          </p>
        </div>
      </div>

      <!-- Charts -->
      <div class="card">
        <h3 class="mb-6">Revenue vs Expenses (Last 6 Months)</h3>
        <div class="h-80 w-full">
          <Bar
            v-if="chartData.labels.length > 0"
            :data="chartData"
            :options="chartOptions"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, onMounted, reactive } from "vue";
import api from "../services/api";
import { DEFAULT_CURRENCY, formatMoney } from "../utils/currencies";
import { Bar } from "vue-chartjs";
import {
  Chart as ChartJS,
  Title,
  Tooltip,
  Legend,
  BarElement,
  CategoryScale,
  LinearScale,
} from "chart.js";

ChartJS.register(
  Title,
  Tooltip,
  Legend,
  BarElement,
  CategoryScale,
  LinearScale,
);

const metrics = ref({
  currency: DEFAULT_CURRENCY,
  revenue: "0.00",
  expenses: "0.00",
  net_income: "0.00",
  outstanding_ar: "0.00",
  outstanding_ap: "0.00",
  cash_balance: "0.00",
});

const chartData = reactive({
  labels: [],
  datasets: [],
});

// The axis labels are amounts in the ledger's currency, so the tick formatter
// has to follow the currency the dashboard reports rather than a fixed "$".
const chartOptions = computed(() => ({
  responsive: true,
  maintainAspectRatio: false,
  plugins: {
    legend: {
      position: "top",
      labels: {
        usePointStyle: true,
        pointStyle: "circle",
        padding: 20,
        font: {
          family: "'Helvetica', sans-serif",
          weight: "bold",
        },
      },
    },
    tooltip: {
      backgroundColor: "#0f4c61",
      titleFont: { family: "'Helvetica', sans-serif" },
      bodyFont: { family: "'Helvetica', sans-serif" },
      cornerRadius: 10,
      padding: 12,
    },
  },
  scales: {
    x: {
      grid: {
        display: false,
      },
      ticks: {
        font: {
          family: "'Helvetica', sans-serif",
        },
      },
    },
    y: {
      beginAtZero: true,
      grid: {
        color: "#f1f6f9",
      },
      ticks: {
        callback: (value) => formatMoney(value, metrics.value.currency),
        font: {
          family: "'Helvetica', sans-serif",
        },
      },
      border: {
        display: false,
      },
    },
  },
}));

const loading = ref(true);
const error = ref(null);

const fetchData = async () => {
  loading.value = true;
  error.value = null;
  try {
    const response = await api.get("/dashboard");
    const { metrics: resMetrics, monthly_data } = response.data;
    metrics.value = resMetrics;

    // Prepare chart data. Chart.js plots numbers, and the API sends money as
    // strings with the currency's precision, so every point is coerced.
    chartData.labels = monthly_data.map((d) => d.month);
    chartData.datasets = [
      {
        label: "Revenue",
        backgroundColor: "#1a5f7a",
        hoverBackgroundColor: "#0f4c61",
        borderRadius: 6,
        data: monthly_data.map((d) => Number(d.revenue)),
      },
      {
        label: "Expenses",
        backgroundColor: "#e63946",
        hoverBackgroundColor: "#cc2b37",
        borderRadius: 6,
        data: monthly_data.map((d) => Number(d.expenses)),
      },
    ];
  } catch (err) {
    console.error("Failed to fetch dashboard data:", err);
    error.value = "Failed to load dashboard data. Please try again later.";
  } finally {
    loading.value = false;
  }
};

onMounted(() => {
  fetchData();
});
</script>
