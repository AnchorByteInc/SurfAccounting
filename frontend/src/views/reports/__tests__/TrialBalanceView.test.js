import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import TrialBalanceView from "../TrialBalanceView.vue";
import { reportService } from "../../../services/reportService";
import {
  clickNavbarMenuItem,
  openNavbarMenu,
} from "../../__tests__/navbarTargets";

vi.mock("../../../services/reportService", () => ({
  reportService: { getTrialBalance: vi.fn(), exportToPDF: vi.fn() },
}));

const report = {
  currency: "USD",
  start_date: "2026-01-01",
  end_date: "2026-12-31",
  rows: [
    {
      account_id: 1,
      account_code: "1000",
      account_name: "Cash",
      account_type: "Asset",
      is_active: true,
      opening_balance: "0.00",
      debit: "1234.56",
      credit: "0.00",
      balance: "1234.56",
    },
    {
      account_id: 2,
      account_code: "4000",
      account_name: "Sales",
      account_type: "Revenue",
      is_active: false,
      opening_balance: "0.00",
      debit: "0.00",
      credit: "1234.56",
      balance: "-1234.56",
    },
  ],
  total_debit: "1234.56",
  total_credit: "1234.56",
  balanced: true,
  difference: "0.00",
};

const mountView = async (data = report) => {
  reportService.getTrialBalance.mockResolvedValue({ data });
  const wrapper = mount(TrialBalanceView, {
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

describe("TrialBalanceView.vue", () => {
  it("lists each account with its code and movement, formatted in the report's currency", async () => {
    const wrapper = await mountView();
    const text = wrapper.text();

    expect(text).toContain("1000 Cash");
    expect(text).toContain("4000 Sales");
    expect(text).toContain("$1,234.56");
    expect(text).not.toContain("NaN");
  });

  it("marks a retired account that still carries a balance", async () => {
    const wrapper = await mountView();

    expect(wrapper.text()).toContain("inactive");
  });

  it("passes when the two sides agree", async () => {
    const wrapper = await mountView();

    expect(wrapper.text()).toContain("Balanced");
    expect(wrapper.text()).not.toContain("Out of balance");
  });

  it("fails and names the difference when they do not", async () => {
    const wrapper = await mountView({
      ...report,
      balanced: false,
      difference: "10.00",
    });

    expect(wrapper.text()).toContain("Out of balance");
    expect(wrapper.text()).toContain("$10.00");
  });

  it("surfaces the API's message when the report cannot be produced", async () => {
    reportService.getTrialBalance.mockRejectedValue({
      response: { data: { message: "start_date must be an ISO date." } },
    });
    const wrapper = mount(TrialBalanceView, {
      global: { stubs: ["NavbarActions", "DateInput"] },
    });
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toBe(
      "start_date must be an ISO date.",
    );
  });

  it("exports the trial balance over the range on screen", async () => {
    URL.createObjectURL = vi.fn(() => "blob:trial-balance");
    URL.revokeObjectURL = vi.fn();
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});

    // The export is an entry in the bar's more menu, so this test mounts the real
    // action bar and opens the menu the way a person would.
    reportService.getTrialBalance.mockResolvedValue({ data: report });
    const wrapper = mount(TrialBalanceView, {
      global: { stubs: ["DateInput"] },
    });
    await flushPromises();

    expect(await openNavbarMenu()).toContain("Export CSV");
    await clickNavbarMenuItem("Export CSV");

    // The same endpoint, the same dates and `format=csv` added: the file is the
    // statement on screen rather than a second one built from other dates (M-22).
    const [params, config] = reportService.getTrialBalance.mock.calls.at(-1);
    expect(params).toMatchObject({
      start_date: expect.any(String),
      end_date: expect.any(String),
      format: "csv",
    });
    expect(config).toEqual({ responseType: "blob" });
    expect(click).toHaveBeenCalled();

    wrapper.unmount();
    click.mockRestore();
  });
});
