import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import IntegrityCheckView from "../IntegrityCheckView.vue";
import { reportService } from "../../../services/reportService";
import {
  installNavbarTargets,
  removeNavbarTargets,
} from "../../__tests__/navbarTargets";

vi.mock("../../../services/reportService", () => ({
  reportService: { getIntegrityCheck: vi.fn() },
}));

// Every amount in this payload became a string, which turned the balance sheet
// card's "liabilities + equity" into string concatenation ("100.0050.00") until
// both sides were coerced.
const report = {
  trial_balance: { status: "pass", sum: "0.00" },
  balance_sheet: {
    status: "pass",
    assets: "150.00",
    liabilities: "100.00",
    equity: "50.00",
    difference: "0.00",
  },
  ar_subsidiary: {
    status: "pass",
    customer_total: "10.00",
    gl_balance: "10.00",
  },
  ap_subsidiary: {
    status: "pass",
    vendor_total: "20.00",
    gl_balance: "-20.00",
  },
  journal_entries: {
    status: "pass",
    unbalanced_count: 0,
    unbalanced_details: [],
  },
  orphaned_entries: { status: "pass", count: 0, details: [] },
};

beforeEach(() => {
  // The view puts its actions in the header, which is a teleport target rather
  // than part of its own markup.
  installNavbarTargets();
  vi.clearAllMocks();
});

afterEach(() => {
  removeNavbarTargets();
});

describe("IntegrityCheckView.vue", () => {
  it("adds liabilities and equity as numbers instead of concatenating them", async () => {
    reportService.getIntegrityCheck.mockResolvedValue({ data: report });
    const wrapper = mount(IntegrityCheckView);
    await flushPromises();

    const text = wrapper.text();
    expect(text).toContain("$150.00");
    expect(text).not.toContain("100.0050.00");
    expect(text).not.toContain("NaN");
  });

  it("shows the A/P GL balance as a positive credit figure", async () => {
    reportService.getIntegrityCheck.mockResolvedValue({ data: report });
    const wrapper = mount(IntegrityCheckView);
    await flushPromises();

    expect(wrapper.text()).toContain("$20.00");
  });

  it("still reports a failed check", async () => {
    reportService.getIntegrityCheck.mockResolvedValue({
      data: {
        ...report,
        balance_sheet: {
          ...report.balance_sheet,
          status: "fail",
          difference: "5.00",
        },
      },
    });
    const wrapper = mount(IntegrityCheckView);
    await flushPromises();

    expect(wrapper.text()).toContain("fail");
    expect(wrapper.text()).toContain("$5.00");
  });
});
