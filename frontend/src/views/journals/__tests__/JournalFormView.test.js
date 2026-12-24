import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import JournalFormView from "../JournalFormView.vue";
import journalService from "../../../services/journalService";
import accountService from "../../../services/accountService";
import settingsService from "../../../services/settingsService";
import { useRouter, useRoute } from "vue-router";
import { PICKER_PAGE_SIZE } from "../../../utils/pagination";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  useRoute: vi.fn(() => ({ params: {} })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../../services/journalService");
vi.mock("../../../services/accountService");
vi.mock("../../../services/settingsService");

describe("JournalFormView.vue", () => {
  beforeEach(() => {
    // The form teleports its Save/Cancel pair into the layout's action bar, so the
    // target has to exist before it mounts.
    ["navbar-actions", "navbar-title"].forEach((id) => {
      if (document.getElementById(id)) return;
      const el = document.createElement("div");
      el.id = id;
      document.body.appendChild(el);
    });

    vi.resetAllMocks();
    useRoute.mockReturnValue({ params: {} });
    useRouter.mockReturnValue({ push: vi.fn() });
    accountService.getAccounts.mockResolvedValue({
      data: {
        accounts: [
          { id: 1, code: "1010", name: "Chequing" },
          { id: 2, code: "4000", name: "Sales" },
        ],
      },
    });
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "EUR" }] },
    });
  });

  afterEach(() => {
    ["navbar-actions", "navbar-title"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) document.body.removeChild(el);
    });
  });

  const mountEntry = async (entry) => {
    useRoute.mockReturnValue({ params: { id: String(entry.id) } });
    journalService.getJournalEntry.mockResolvedValue({ data: entry });
    const wrapper = mount(JournalFormView);
    await flushPromises();
    return wrapper;
  };

  const entry = {
    id: 7,
    date: "2026-01-31",
    transaction_type: "Journal Entry",
    reference: "JE-0007",
    memo: "Accrue January rent",
    lines: [
      { id: 1, account_id: 1, debit: "100.00", credit: "0.00" },
      { id: 2, account_id: 2, debit: "0.00", credit: "100.00" },
    ],
  };

  it("warns that an entry the ledger posted is read-only", async () => {
    const wrapper = await mountEntry({
      ...entry,
      source_module: "INV",
      source_id: 3,
    });

    expect(wrapper.text()).toContain("posted by the ledger");
    expect(wrapper.text()).toContain("INV");
    expect(wrapper.text()).toContain("read-only");
  });

  it("leaves the action bar empty for an entry the ledger posted", async () => {
    await mountEntry({ ...entry, source_module: "INV", source_id: 3 });

    // The way back is the header's own back link — this route carries
    // `meta.backPath` — so the bar does not repeat it, and an empty bar is a
    // legitimate answer rather than a gap to fill with something.
    expect(
      document.querySelectorAll("#navbar-actions button, #navbar-actions a"),
    ).toHaveLength(0);
  });

  it("offers Save and Cancel for an entry typed by hand", async () => {
    await mountEntry(entry);

    const titles = [...document.querySelectorAll("#navbar-actions button")].map(
      (button) => button.getAttribute("title"),
    );
    expect(titles).toEqual(["Save", "Cancel"]);
  });

  it("shows no read-only warning for an entry typed by hand", async () => {
    const wrapper = await mountEntry(entry);

    expect(wrapper.text()).not.toContain("posted by the ledger");
  });

  it("totals the entry in the ledger's currency", async () => {
    const wrapper = await mountEntry(entry);

    // A journal entry has no currency of its own: its lines post in the ledger's,
    // which is the one the settings row records — not a hardcoded USD.
    expect(wrapper.text()).toContain("€100.00");
    expect(wrapper.text()).not.toContain("$100.00");
  });

  it("asks for the whole chart of accounts, up to the API's page ceiling", async () => {
    mount(JournalFormView);
    await flushPromises();

    // `?per_page=0` no longer means "everything", so the picker asks for the
    // largest page the API answers with (Q-01).
    expect(accountService.getAccounts).toHaveBeenCalledWith({
      per_page: PICKER_PAGE_SIZE,
    });
  });

  it("sends the typed amounts as the decimal strings the API stores", async () => {
    journalService.createJournalEntry.mockResolvedValue({ data: { id: 8 } });

    const wrapper = mount(JournalFormView);
    await flushPromises();

    const selects = wrapper.findAll("tbody select");
    await selects[0].setValue(1);
    await selects[1].setValue(2);
    const numbers = wrapper.findAll('input[type="number"]');
    await numbers[0].setValue(100);
    await numbers[3].setValue(100);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = journalService.createJournalEntry.mock.calls[0][0];
    // A `Decimal(as_string=True)` field takes text: the amount goes as it was
    // typed rather than through a float (Q-08), and the side a line does not use
    // is `null` rather than a zero.
    expect(payload.lines.map((line) => line.debit)).toEqual(["100", null]);
    expect(payload.lines.map((line) => line.credit)).toEqual([null, "100"]);
  });

  it("saves a posted amount back exactly as it arrived", async () => {
    journalService.updateJournalEntry.mockResolvedValue({ data: entry });

    const wrapper = await mountEntry(entry);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = journalService.updateJournalEntry.mock.calls[0][1];
    // Not `100`, which is what a `parseFloat` round trip would send: an amount
    // the API stored with the currency's decimals comes back with them.
    expect(payload.lines.map((line) => line.debit)).toEqual(["100.00", null]);
    expect(payload.lines.map((line) => line.credit)).toEqual([null, "100.00"]);
  });

  it("shows the API's message when the whole-entry update is refused", async () => {
    const message =
      "Journal entry 7 was posted by the ledger from INV 3 and is read-only. " +
      "Change the record it belongs to instead.";
    journalService.updateJournalEntry.mockRejectedValue({
      response: { status: 400, data: { message } },
    });

    const wrapper = await mountEntry(entry);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(wrapper.text()).toContain(message);
  });

  it("shows the API's 405 guidance when a line-level change is refused", async () => {
    const message =
      "A journal entry is posted as a complete, balanced set of lines. Edit the " +
      "whole entry with PUT /api/journal_entries/<id>, or reverse it with " +
      "POST /api/journal_entries/<id>/reverse and post a corrected entry.";
    journalService.createJournalEntry.mockRejectedValue({
      response: { status: 405, data: { message } },
    });

    const wrapper = mount(JournalFormView);
    await flushPromises();

    const selects = wrapper.findAll("tbody select");
    await selects[0].setValue(1);
    await selects[1].setValue(2);
    const numbers = wrapper.findAll('input[type="number"]');
    await numbers[0].setValue(100); // debit
    await numbers[3].setValue(100); // credit on the second line
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(wrapper.text()).toContain(message);
  });
});
