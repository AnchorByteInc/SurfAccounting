import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import CashFlowView from "../CashFlowView.vue";
import { reportService } from "../../../services/reportService";

vi.mock("../../../services/reportService", () => ({
  reportService: { getCashFlow: vi.fn(), exportToPDF: vi.fn() },
}));

// The statement arrives with every amount as a string in the ledger's currency,
// so these tests pin the two things that broke when it did: the amounts must be
// formatted (not concatenated or printed raw) and the section/reconciliation
// guards must coerce "0.00" before comparing it to zero.
const statement = {
  currency: "USD",
  start_date: "2026-01-01",
  end_date: "2026-03-31",
  starting_cash: "100.00",
  net_income: "1000.00",
  change_in_working_capital: "-250.50",
  change_in_ar: "-250.50",
  change_in_ap: "0.00",
  operating_breakdown: [
    {
      id: 1,
      code: "1200",
      name: "1200 Accounts Receivable",
      change: "-250.50",
    },
    { id: 2, code: "4000", name: "4000 Sales", change: "1000.00" },
  ],
  net_operating_cash: "749.50",
  investing_breakdown: [],
  net_investing_cash: "0.00",
  financing_breakdown: [],
  net_financing_cash: "0.00",
  ending_cash: "849.50",
  net_change_in_cash: "749.50",
  reconciles: true,
  difference: "0.00",
  uncategorised_accounts: [],
};

const mountView = async (overrides = {}) => {
  reportService.getCashFlow.mockResolvedValue({
    data: { ...statement, ...overrides },
  });
  const wrapper = mount(CashFlowView, {
    global: { stubs: ["NavbarActions", "DateInput"] },
  });
  await flushPromises();
  return wrapper;
};

let target;

beforeEach(() => {
  target = document.createElement("div");
  target.id = "navbar-actions";
  document.body.appendChild(target);
});

afterEach(() => {
  target.remove();
  vi.clearAllMocks();
});

describe("CashFlowView.vue", () => {
  it("formats the amounts in the report's currency instead of printing them raw", async () => {
    const wrapper = await mountView();
    const text = wrapper.text();

    expect(text).toContain("$1,000.00");
    expect(text).toContain("$749.50");
    expect(text).toContain("$849.50");
    expect(text).not.toContain("NaN");
  });

  it("lists the operating breakdown rows under the operating section", async () => {
    const wrapper = await mountView();

    expect(wrapper.text()).toContain("1200 Accounts Receivable");
    expect(wrapper.text()).toContain(
      "Net cash provided by Operating Activities",
    );
  });

  it("hides an investing or financing section whose total is a zero string", async () => {
    const wrapper = await mountView();

    expect(wrapper.text()).not.toContain("Investing Activities");
    expect(wrapper.text()).not.toContain("Financing Activities");
  });

  it("shows a section that carries a non-zero total", async () => {
    const wrapper = await mountView({
      financing_breakdown: [
        { id: 3, code: "3000", name: "3000 Owner Equity", change: "500.00" },
      ],
      net_financing_cash: "500.00",
    });

    expect(wrapper.text()).toContain("Financing Activities");
    expect(wrapper.text()).toContain("3000 Owner Equity");
  });

  it("passes the reconciliation when the sections add up to the cash movement", async () => {
    const wrapper = await mountView();

    expect(wrapper.text()).toContain("Reconciled");
    expect(wrapper.text()).not.toContain("Does not reconcile");
  });

  it("fails the reconciliation and names the difference when they do not", async () => {
    const wrapper = await mountView({ reconciles: false, difference: "12.34" });

    expect(wrapper.text()).toContain("Does not reconcile");
    expect(wrapper.text()).toContain("$12.34");
  });

  it("warns about accounts that are in no cash flow section", async () => {
    const wrapper = await mountView({ uncategorised_accounts: ["1999"] });

    expect(wrapper.text()).toContain("1999");
    expect(wrapper.text()).toContain("no cash flow section");
  });
});
