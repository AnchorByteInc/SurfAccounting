import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import AccountingPeriodListView from "../AccountingPeriodListView.vue";
import { accountingPeriodService } from "../../../services/accountingPeriodService";
import { reportService } from "../../../services/reportService";

vi.mock("../../../services/accountingPeriodService", () => ({
  accountingPeriodService: {
    getAccountingPeriods: vi.fn(),
    createAccountingPeriod: vi.fn(),
    closeAccountingPeriod: vi.fn(),
    reopenAccountingPeriod: vi.fn(),
    deleteAccountingPeriod: vi.fn(),
  },
}));
vi.mock("../../../services/reportService", () => ({
  reportService: { closeFiscalYear: vi.fn() },
}));

const openPeriod = {
  id: 1,
  name: "FY 2026 Q1",
  start_date: "2026-01-01",
  end_date: "2026-03-31",
  is_closed: false,
  closed_at: null,
  closed_by: null,
  reopened_at: null,
  reopened_by: null,
};

const closedPeriod = {
  id: 2,
  name: "FY 2025",
  start_date: "2025-01-01",
  end_date: "2025-12-31",
  is_closed: true,
  closed_at: "2026-01-05T09:30:00",
  closed_by: "ada",
  reopened_at: null,
  reopened_by: null,
};

const reopenedPeriod = {
  id: 3,
  name: "FY 2024",
  start_date: "2024-01-01",
  end_date: "2024-12-31",
  is_closed: false,
  closed_at: "2025-01-05T09:30:00",
  closed_by: "ada",
  reopened_at: "2025-02-01T11:00:00",
  reopened_by: "grace",
};

const mountView = async (periods) => {
  accountingPeriodService.getAccountingPeriods.mockResolvedValue({
    data: periods,
  });
  const wrapper = mount(AccountingPeriodListView, {
    global: { stubs: ["DateInput"] },
  });
  await flushPromises();
  return wrapper;
};

const buttonTitled = (wrapper, title) =>
  wrapper
    .findAll("button")
    .find((button) => button.attributes("title") === title);

let target;
let confirmSpy;

beforeEach(() => {
  target = document.createElement("div");
  target.id = "navbar-actions";
  document.body.appendChild(target);
  confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
});

afterEach(() => {
  target.remove();
  confirmSpy.mockRestore();
  vi.clearAllMocks();
});

describe("AccountingPeriodListView.vue", () => {
  it("offers Close and Delete on a period that has never been closed", async () => {
    const wrapper = await mountView([openPeriod]);

    expect(buttonTitled(wrapper, "Close Period")).toBeTruthy();
    expect(buttonTitled(wrapper, "Reopen Period")).toBeFalsy();
    expect(buttonTitled(wrapper, "Delete")).toBeTruthy();
  });

  it("offers Reopen instead of Close on a closed period, and no Delete", async () => {
    const wrapper = await mountView([closedPeriod]);

    expect(buttonTitled(wrapper, "Reopen Period")).toBeTruthy();
    expect(buttonTitled(wrapper, "Close Period")).toBeFalsy();
    expect(buttonTitled(wrapper, "Delete")).toBeFalsy();
  });

  it("records who closed the books and when", async () => {
    const wrapper = await mountView([closedPeriod]);

    expect(wrapper.text()).toContain("Closed by ada");
  });

  it("keeps a closed-then-reopened period undeletable and shows the reopen", async () => {
    const wrapper = await mountView([reopenedPeriod]);

    // Reopened periods are open again, but the audit trail means no Delete.
    expect(buttonTitled(wrapper, "Delete")).toBeFalsy();
    expect(wrapper.text()).toContain("Reopened by grace");
    expect(wrapper.text()).toContain("Closed by ada");
  });

  it("reopens a closed period through the service", async () => {
    const wrapper = await mountView([closedPeriod]);

    await buttonTitled(wrapper, "Reopen Period").trigger("click");
    await flushPromises();

    expect(accountingPeriodService.reopenAccountingPeriod).toHaveBeenCalledWith(
      2,
    );
  });

  it("surfaces the API's reason when a period cannot be deleted", async () => {
    accountingPeriodService.deleteAccountingPeriod.mockRejectedValue({
      response: {
        data: {
          message:
            "'FY 2025' has been closed before (by ada), so it is part of the audit trail and cannot be deleted.",
        },
      },
    });
    const wrapper = await mountView([openPeriod]);

    await buttonTitled(wrapper, "Delete").trigger("click");
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "cannot be deleted",
    );
  });

  it("posts the fiscal year and shows the entry the API returned", async () => {
    reportService.closeFiscalYear.mockResolvedValue({
      data: {
        message: "Fiscal year 2026 closed into retained earnings.",
        entry_id: 12,
        date: "2026-12-31",
        reference: "YEC-2026",
        lines: [
          {
            account_id: 4,
            debit: "1000.00",
            credit: "0.00",
            description: "Close 4000 Sales",
          },
          {
            account_id: 9,
            debit: "0.00",
            credit: "1000.00",
            description: "Retained earnings for 2026",
          },
        ],
      },
    });
    const wrapper = await mountView([openPeriod]);

    await wrapper.find("#fiscal-year").setValue("2026");
    await wrapper.findAll("form")[1].trigger("submit");
    await flushPromises();

    expect(reportService.closeFiscalYear).toHaveBeenCalledWith(2026);
    expect(wrapper.text()).toContain(
      "Fiscal year 2026 closed into retained earnings.",
    );
    expect(wrapper.text()).toContain("YEC-2026");
    expect(wrapper.text()).toContain("$1,000.00");
  });

  it("surfaces the API's reason when a year cannot be closed", async () => {
    reportService.closeFiscalYear.mockRejectedValue({
      response: {
        data: {
          message:
            "Fiscal year 2026 has no revenue or expense activity to close.",
        },
      },
    });
    const wrapper = await mountView([openPeriod]);

    await wrapper.find("#fiscal-year").setValue("2026");
    await wrapper.findAll("form")[1].trigger("submit");
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "no revenue or expense activity",
    );
  });
});
