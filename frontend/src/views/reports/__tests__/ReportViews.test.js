import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

import BalanceSheetView from "../BalanceSheetView.vue";
import IncomeStatementView from "../IncomeStatementView.vue";
import ARAgingView from "../ARAgingView.vue";
import APAgingView from "../APAgingView.vue";
import GeneralLedgerView from "../GeneralLedgerView.vue";
import TaxReturnView from "../TaxReturnView.vue";
import ReportsDashboardView from "../ReportsDashboardView.vue";
import PeriodEndRevaluationCard from "../../../components/PeriodEndRevaluationCard.vue";

import { reportService } from "../../../services/reportService";
import accountService from "../../../services/accountService";
import { fxService } from "../../../services/fxService";

vi.mock("vue-router", () => ({
  RouterLink: { props: ["to"], template: "<a><slot /></a>" },
}));
vi.mock("../../../services/reportService", () => ({
  reportService: {
    getBalanceSheet: vi.fn(),
    getIncomeStatement: vi.fn(),
    getARAging: vi.fn(),
    getAPAging: vi.fn(),
    getGeneralLedger: vi.fn(),
    getTaxReturn: vi.fn(),
    exportToPDF: vi.fn(),
  },
}));
vi.mock("../../../services/accountService", () => ({
  default: { getAccounts: vi.fn() },
}));
vi.mock("../../../services/fxService", () => ({
  fxService: { getOpenBalances: vi.fn(), postRevaluation: vi.fn() },
}));

const row = {
  account_id: 1,
  account_code: "1000",
  account_name: "Cash",
  account_type: "Asset",
  subtype: null,
  is_active: true,
  level: 0,
  has_children: false,
  balance: "10.00",
};

let warnSpy;
let target;

beforeEach(() => {
  target = document.createElement("div");
  target.id = "navbar-actions";
  document.body.appendChild(target);
  warnSpy = vi.spyOn(console, "warn").mockImplementation(() => {});

  reportService.getBalanceSheet.mockResolvedValue({
    data: {
      currency: "USD",
      as_of_date: "2026-01-31",
      assets: [row],
      liabilities: [],
      equity: [
        {
          ...row,
          account_id: null,
          account_code: "CY",
          account_name: "Net income — current year",
          account_type: "Equity",
        },
      ],
      total_assets: "10.00",
      total_liabilities: "0.00",
      total_equity: "10.00",
      balanced: true,
    },
  });
  reportService.getIncomeStatement.mockResolvedValue({
    data: {
      currency: "USD",
      start_date: "2026-01-01",
      end_date: "2026-01-31",
      revenue: [
        {
          account_name: "4000 Sales",
          account_code: "4000",
          balance: "10.00",
          level: 1,
          is_active: false,
        },
      ],
      expenses: [],
      total_revenue: "10.00",
      total_expenses: "0.00",
      net_income: "10.00",
    },
  });
  reportService.getARAging.mockResolvedValue({
    data: {
      currency: "USD",
      as_of_date: "2026-01-31",
      summary: { current: "10.00", total: "10.00" },
      by_counterparty: [
        { customer_name: "Acme", current: "10.00", total: "10.00" },
      ],
      by_customer: [],
    },
  });
  reportService.getAPAging.mockResolvedValue({
    data: {
      currency: "USD",
      as_of_date: "2026-01-31",
      summary: { current: "10.00", total: "10.00" },
      by_counterparty: [
        { vendor_name: "Supplier", current: "10.00", total: "10.00" },
      ],
      by_vendor: [],
    },
  });
  accountService.getAccounts.mockResolvedValue({
    data: { accounts: [{ id: 1, code: "1000", name: "Cash" }] },
  });
  reportService.getGeneralLedger.mockResolvedValue({
    data: {
      currency: "USD",
      account: { id: 1, code: "1000", name: "Cash" },
      start_date: "2026-01-01",
      end_date: "2026-01-31",
      opening_balance: "0.00",
      lines: [
        {
          line_id: 1,
          entry_id: 1,
          date: "2026-01-02",
          reference: "JE-1",
          memo: null,
          description: "Opening",
          source_module: null,
          debit: "10.00",
          credit: "0.00",
          balance: "10.00",
        },
      ],
      total_debit: "10.00",
      total_credit: "0.00",
      closing_balance: "10.00",
    },
  });
  reportService.getTaxReturn.mockResolvedValue({
    data: {
      currency: "USD",
      start_date: "2026-01-01",
      end_date: "2026-01-31",
      rows: [
        {
          tax_id: 1,
          name: "GST",
          rate: "0.088750",
          effective_date: "2026-01-01",
          collected: "10.00",
          paid: "1.00",
          net_due: "9.00",
          liability_account_id: 5,
          asset_account_id: null,
        },
      ],
      total_collected: "10.00",
      total_paid: "1.00",
      total_due: "9.00",
    },
  });
  fxService.getOpenBalances.mockResolvedValue({
    data: {
      as_of_date: "2026-01-31",
      balances: [
        {
          currency: "EUR",
          base_currency: "USD",
          receivable: "10.00",
          payable: "0.00",
          invoices: ["INV-1"],
          bills: [],
        },
      ],
    },
  });
});

afterEach(() => {
  target.remove();
  warnSpy.mockRestore();
  vi.clearAllMocks();
});

const mountAndCheck = async (component) => {
  const wrapper = mount(component, {
    global: { stubs: { DateInput: true } },
  });
  await flushPromises();
  return wrapper;
};

const warnings = () => warnSpy.mock.calls.map(([message]) => String(message));

describe("report view smoke", () => {
  it("renders every view without an unresolved binding or component", async () => {
    for (const component of [
      BalanceSheetView,
      IncomeStatementView,
      ARAgingView,
      APAgingView,
      GeneralLedgerView,
      TaxReturnView,
      ReportsDashboardView,
      PeriodEndRevaluationCard,
    ]) {
      const wrapper = await mountAndCheck(component);
      expect(wrapper.html().length).toBeGreaterThan(0);
      wrapper.unmount();
    }

    expect(
      warnings().filter((message) =>
        /resolve|not defined|undefined/.test(message),
      ),
    ).toEqual([]);
  });

  it("loads the open foreign balances when asked", async () => {
    const wrapper = await mountAndCheck(PeriodEndRevaluationCard);

    await wrapper.findAll("button")[0].trigger("click");
    await flushPromises();

    expect(fxService.getOpenBalances).toHaveBeenCalled();
    expect(wrapper.text()).toContain("EUR");
  });

  it("will not post a revaluation before every rate is filled in", async () => {
    const wrapper = await mountAndCheck(PeriodEndRevaluationCard);

    await wrapper.findAll("button")[0].trigger("click");
    await flushPromises();
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Post revaluation"))
      .trigger("click");
    await flushPromises();

    expect(fxService.postRevaluation).not.toHaveBeenCalled();
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "Enter a closing rate for EUR",
    );
  });

  it("posts the closing rate and shows what the difference was", async () => {
    fxService.postRevaluation.mockResolvedValue({
      data: {
        as_of_date: "2026-01-31",
        base_currency: "USD",
        rows: [
          {
            currency: "EUR",
            rate: "1.2",
            receivable_booked: "10.00",
            receivable_revalued: "12.00",
            payable_booked: "0.00",
            payable_revalued: "0.00",
            net_difference: "2.00",
            reference: "FXRV-EUR-2026-01-31",
            entry_id: 5,
          },
        ],
        total_net_difference: "2.00",
      },
    });
    const wrapper = await mountAndCheck(PeriodEndRevaluationCard);

    await wrapper.findAll("button")[0].trigger("click");
    await flushPromises();
    await wrapper.find("input[type='number']").setValue("1.2");
    await wrapper
      .findAll("button")
      .find((button) => button.text().includes("Post revaluation"))
      .trigger("click");
    await flushPromises();

    expect(fxService.postRevaluation).toHaveBeenCalledWith(expect.any(String), {
      EUR: "1.2",
    });
    expect(wrapper.text()).toContain("$2.00");
    expect(wrapper.text()).toContain("FXRV-EUR-2026-01-31");
  });

  it("formats the tax rate as a trimmed percentage", async () => {
    const wrapper = await mountAndCheck(TaxReturnView);

    expect(wrapper.text()).toContain("8.875%");
  });
});
