import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { Bar } from "vue-chartjs";
import HomeView from "../HomeView.vue";
import api from "../../services/api";

vi.mock("../../services/api", () => ({ default: { get: vi.fn() } }));

// The real Bar needs a canvas, which jsdom does not have. The stub keeps the
// props so the data handed to Chart.js can be asserted.
vi.mock("vue-chartjs", () => ({
  Bar: {
    name: "Bar",
    props: ["data", "options"],
    template: "<div />",
  },
}));

// The dashboard's figures and its chart points both arrive as strings now, so
// these tests pin that the tiles are formatted in the ledger's currency and that
// Chart.js is handed numbers (it plots nothing for a string).
const dashboard = {
  metrics: {
    currency: "EUR",
    revenue: "1000.00",
    expenses: "250.00",
    net_income: "750.00",
    outstanding_ar: "300.00",
    outstanding_ap: "0.00",
    cash_balance: "1500.00",
  },
  monthly_data: [
    {
      month: "Jan 2026",
      start_date: "2026-01-01",
      end_date: "2026-01-31",
      revenue: "1000.00",
      expenses: "250.00",
      net_income: "750.00",
    },
    {
      month: "Feb 2026",
      start_date: "2026-02-01",
      end_date: "2026-02-28",
      revenue: "2000.00",
      expenses: "500.00",
      net_income: "1500.00",
    },
  ],
};

const mountView = async () => {
  api.get.mockResolvedValue({ data: dashboard });
  const wrapper = mount(HomeView);
  await flushPromises();
  return wrapper;
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe("HomeView.vue", () => {
  it("formats the tiles in the currency the dashboard reports", async () => {
    const wrapper = await mountView();
    const text = wrapper.text();

    expect(text).toContain("€1,000.00");
    expect(text).toContain("€1,500.00");
    // No stray "$" left over from the old hard-coded formatter.
    expect(text).not.toContain("$");
    expect(text).not.toContain("NaN");
  });

  it("hands the chart numbers rather than the API's strings", async () => {
    const wrapper = await mountView();
    const data = wrapper.findComponent(Bar).props("data");

    expect(data.labels).toEqual(["Jan 2026", "Feb 2026"]);
    expect(data.datasets[0].data).toEqual([1000, 2000]);
    expect(data.datasets[1].data).toEqual([250, 500]);
    expect(
      data.datasets[0].data.every((point) => typeof point === "number"),
    ).toBe(true);
  });

  it("picks the negative net income colour by comparing numbers", async () => {
    api.get.mockResolvedValue({
      data: {
        ...dashboard,
        metrics: { ...dashboard.metrics, net_income: "-1.00" },
      },
    });
    const wrapper = mount(HomeView);
    await flushPromises();

    expect(wrapper.html()).toContain("text-error");
  });
});
