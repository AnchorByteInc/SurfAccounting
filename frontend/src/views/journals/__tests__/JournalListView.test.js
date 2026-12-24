import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import JournalListView from "../JournalListView.vue";
import journalService from "../../../services/journalService";
import settingsService from "../../../services/settingsService";
import { useRouter } from "vue-router";
import { openNavbarMenu } from "../../__tests__/navbarTargets";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../../services/journalService");
vi.mock("../../../services/settingsService");

// `RowActionsMenu` collapses its actions into a teleported dropdown, so the
// tests open the row menu and read the items off the document, the way the other
// list-view tests do.
const rowMenuItems = () =>
  Array.from(document.querySelectorAll('[role="menuitem"]'));

const openFirstRowMenu = async (wrapper) => {
  const trigger = wrapper.find('button[aria-haspopup="menu"]');
  expect(trigger.exists()).toBe(true);
  await trigger.trigger("click");
  await flushPromises();
  return rowMenuItems();
};

describe("JournalListView.vue", () => {
  const entry = {
    id: 7,
    date: "2026-01-31",
    transaction_type: "Journal Entry",
    reference: "JE-0007",
    memo: "Accrue January rent",
    lines: [
      { id: 1, debit: "100.00", credit: "0.00" },
      { id: 2, debit: "0.00", credit: "100.00" },
    ],
  };

  beforeEach(() => {
    vi.resetAllMocks();
    useRouter.mockReturnValue({ push: vi.fn() });
    ["navbar-actions"].forEach((id) => {
      const el = document.createElement("div");
      el.id = id;
      document.body.appendChild(el);
    });
    journalService.getJournalEntries.mockResolvedValue({
      data: {
        journal_entries: [entry],
        total: 1,
        pages: 1,
        current_page: 1,
      },
    });
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "EUR" }] },
    });
  });

  afterEach(() => {
    ["navbar-actions"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) document.body.removeChild(el);
    });
    // A bar menu left open would answer the next test's row-menu reads with its
    // own entries, which are teleported to the body like the row menus are.
    document.querySelectorAll('[role="menu"]').forEach((menu) => menu.remove());
  });

  it("shows each entry's total in the ledger's currency", async () => {
    const wrapper = mount(JournalListView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();

    // The journal carries no currency of its own: every posting is in the
    // ledger's, which is the one the settings row records — not a hardcoded USD.
    expect(wrapper.text()).toContain("€100.00");
  });

  it("totals an entry from its debits, summed in the ledger's currency", async () => {
    journalService.getJournalEntries.mockResolvedValue({
      data: {
        journal_entries: [
          {
            ...entry,
            lines: [
              { id: 1, debit: "100.00", credit: "0.00" },
              { id: 2, debit: "23.45", credit: "0.00" },
            ],
          },
        ],
        total: 1,
        pages: 1,
        current_page: 1,
      },
    });

    const wrapper = mount(JournalListView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();

    // The total is the debits added up with `sumMoney` rather than with floats:
    // a total that disagrees with the ledger by a cent is a wrong total (Q-08).
    expect(wrapper.text()).toContain("€123.45");
  });

  it("offers the CSV export in the bar's more menu", async () => {
    const wrapper = mount(JournalListView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();

    // The export is the occasional step, not the action the screen is for, so it
    // is an entry in the overflow menu rather than a button of its own.
    expect(await openNavbarMenu()).toContain("Export CSV");

    // This file removes the header between tests, so the view that teleports into
    // it is unmounted here rather than left pointing at a target that is gone.
    wrapper.unmount();
  });

  it("offers a reversal on each row, and says the original stays", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    journalService.reverseJournalEntry.mockResolvedValue({ data: { id: 8 } });

    const wrapper = mount(JournalListView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();

    const items = await openFirstRowMenu(wrapper);
    const reverse = items.find((item) => item.textContent.includes("Reverse"));
    expect(reverse).toBeTruthy();

    reverse.click();
    await flushPromises();

    const message = confirmSpy.mock.calls[0][0];
    expect(message).toContain("The original entry stays");
    expect(message).toContain("reversing entry");
    expect(journalService.reverseJournalEntry).toHaveBeenCalledWith(7);
    // Initial load plus the reload after the reversal.
    expect(journalService.getJournalEntries).toHaveBeenCalledTimes(2);
    confirmSpy.mockRestore();
  });

  it("posts nothing when the reversal is not confirmed", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);

    const wrapper = mount(JournalListView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();

    const items = await openFirstRowMenu(wrapper);
    items.find((item) => item.textContent.includes("Reverse")).click();
    await flushPromises();

    expect(journalService.reverseJournalEntry).not.toHaveBeenCalled();
    confirmSpy.mockRestore();
  });

  it("shows the API's message when a reversal is refused", async () => {
    const message = "Journal entry 7 has already been reversed by entry 8.";
    journalService.reverseJournalEntry.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = mount(JournalListView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();

    const items = await openFirstRowMenu(wrapper);
    items.find((item) => item.textContent.includes("Reverse")).click();
    await flushPromises();

    expect(alertSpy).toHaveBeenCalledWith(message);
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });

  it("shows the API's message when a delete is refused", async () => {
    const message =
      "Journal entry 7 was posted by the ledger from INV 3 and cannot be " +
      "deleted here. Void the record it belongs to instead.";
    journalService.deleteJournalEntry.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = mount(JournalListView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();

    const items = await openFirstRowMenu(wrapper);
    items.find((item) => item.textContent.includes("Delete")).click();
    await flushPromises();

    expect(alertSpy).toHaveBeenCalledWith(message);
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });
});
