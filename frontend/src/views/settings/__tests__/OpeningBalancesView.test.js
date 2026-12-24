import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import OpeningBalancesView from "../OpeningBalancesView.vue";
import openingBalanceService from "../../../services/openingBalanceService";
import settingsService from "../../../services/settingsService";
import {
  clickNavbarAction,
  clickNavbarMenuItem,
  installNavbarTargets,
  navbarActionTitles,
  navbarMenuLabels,
  openNavbarMenu,
  removeNavbarTargets,
} from "../../__tests__/navbarTargets";

vi.mock("../../../services/openingBalanceService");
vi.mock("../../../services/settingsService");

const { push } = vi.hoisted(() => ({ push: vi.fn() }));

vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));

const ACCOUNTS = [
  {
    account_id: 1,
    code: "1000",
    name: "Cash",
    type: "Asset",
    debit: "0.0000",
    credit: "0.0000",
    current_balance: "0.0000",
  },
  {
    account_id: 2,
    code: "3000",
    name: "Owner's equity",
    type: "Equity",
    debit: "0.0000",
    credit: "0.0000",
    current_balance: "0.0000",
  },
];

const OPEN = {
  entry: null,
  accounts: ACCOUNTS,
  difference: "0.0000",
  balanced: true,
};

const POSTED = {
  entry: {
    id: 9,
    date: "2026-01-01",
    memo: "Opening balances at 2026-01-01",
    reference: "OPEN-2026",
    transaction_type: "Opening Balance",
    source_module: "OPENBAL",
    source_id: null,
    lines: [
      { id: 1, account_id: 1, debit: "100.0000", credit: "0.0000" },
      { id: 2, account_id: 2, debit: "0.0000", credit: "100.0000" },
    ],
  },
  accounts: ACCOUNTS,
  difference: "0.0000",
  balanced: true,
};

let mountedWrappers = [];

const mountView = async (payload = OPEN, settings = {}) => {
  openingBalanceService.getOpeningBalances.mockResolvedValue({ data: payload });
  settingsService.getSettingsList.mockResolvedValue({
    data: {
      settings: [
        {
          id: 1,
          default_currency: "USD",
          fiscal_year_start_month: 1,
          ...settings,
        },
      ],
    },
  });

  const wrapper = mount(OpeningBalancesView);
  mountedWrappers.push(wrapper);
  await flushPromises();
  return wrapper;
};

const debitInput = (wrapper, accountId) =>
  wrapper.find(`input[aria-label="Debit for ${labelOf(accountId)}"]`);

const creditInput = (wrapper, accountId) =>
  wrapper.find(`input[aria-label="Credit for ${labelOf(accountId)}"]`);

const labelOf = (accountId) => {
  const account = ACCOUNTS.find(
    (candidate) => candidate.account_id === accountId,
  );
  return `${account.code} ${account.name}`;
};

describe("OpeningBalancesView.vue", () => {
  beforeEach(() => {
    // The view puts its actions in the header, which is a teleport target rather
    // than part of the view's own markup.
    installNavbarTargets();
    vi.resetAllMocks();
    vi.stubGlobal(
      "confirm",
      vi.fn(() => true),
    );
  });

  afterEach(() => {
    // Unmount before the targets go: a component still teleporting into a removed
    // target patches a node that is no longer there.
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];
    removeNavbarTargets();
  });

  it("lists the balance-sheet accounts with a debit and a credit each", async () => {
    const wrapper = await mountView();

    expect(wrapper.text()).toContain("1000 — Cash");
    expect(wrapper.text()).toContain("3000 — Owner's equity");
    expect(debitInput(wrapper, 1).exists()).toBe(true);
    expect(creditInput(wrapper, 1).exists()).toBe(true);
  });

  it("defaults the date to the first day of the current fiscal year", async () => {
    const wrapper = await mountView(OPEN, { fiscal_year_start_month: 4 });

    const value = wrapper.find("#opening-date").element.value;
    expect(value).toMatch(/^\d{4}-04-01$/);
  });

  it("refuses to post while the two sides differ", async () => {
    const wrapper = await mountView();

    await debitInput(wrapper, 1).setValue("100");
    await flushPromises();

    expect(wrapper.find('[data-test="difference"]').text()).toContain("100.00");
    expect(wrapper.text()).toContain("does not balance");

    // Posting is in the action bar, and it is unavailable while the two sides
    // disagree rather than failing after the click.
    expect(navbarActionTitles()).toEqual(["Post opening balances", "Cancel"]);
    const post = document.querySelector(
      '#navbar-actions [title="Post opening balances"]',
    );
    expect(post.disabled).toBe(true);

    // Even if the form were submitted another way, nothing is sent.
    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(openingBalanceService.postOpeningBalances).not.toHaveBeenCalled();
    expect(confirm).not.toHaveBeenCalled();
  });

  it("posts a balanced set, leaving the blank rows out", async () => {
    openingBalanceService.postOpeningBalances.mockResolvedValue({
      data: {
        ...POSTED,
        message: "Opening balances posted as journal entry 9.",
      },
    });

    const wrapper = await mountView();

    await debitInput(wrapper, 1).setValue("100");
    await creditInput(wrapper, 2).setValue("100");
    await flushPromises();

    expect(wrapper.find('[data-test="difference"]').text()).toContain("0.00");
    expect(wrapper.text()).toContain("Debits and credits agree");

    await wrapper.find("form").trigger("submit");
    await flushPromises();

    // Opening the books is a posting, so it is confirmed before it is sent.
    expect(confirm).toHaveBeenCalled();

    const payload = openingBalanceService.postOpeningBalances.mock.calls[0][0];
    expect(payload.date).toMatch(/^\d{4}-01-01$/);
    expect(payload.lines).toEqual([
      { account_id: 1, debit: "100" },
      { account_id: 2, credit: "100" },
    ]);

    // The answer carries the table as it now stands, so the screen switches to
    // the posted view rather than guessing.
    expect(wrapper.text()).toContain("The books are open");
    expect(wrapper.text()).toContain(
      "Opening balances posted as journal entry 9.",
    );
    expect(debitInput(wrapper, 1).exists()).toBe(false);
  });

  it("posts from the header action bar, and Cancel leaves without posting", async () => {
    openingBalanceService.postOpeningBalances.mockResolvedValue({
      data: { ...POSTED, message: "Opening balances posted." },
    });

    const wrapper = await mountView();
    await debitInput(wrapper, 1).setValue("100");
    await creditInput(wrapper, 2).setValue("100");
    await flushPromises();

    // Cancel leaves without posting anything; the posting is the bar's own action.
    await clickNavbarAction("Cancel");
    expect(push).toHaveBeenCalledWith("/settings");
    expect(openingBalanceService.postOpeningBalances).not.toHaveBeenCalled();

    await clickNavbarAction("Post opening balances");
    await flushPromises();
    expect(openingBalanceService.postOpeningBalances).toHaveBeenCalledTimes(1);
  });

  it("sends nothing when the confirmation is dismissed", async () => {
    vi.stubGlobal(
      "confirm",
      vi.fn(() => false),
    );

    const wrapper = await mountView();
    await debitInput(wrapper, 1).setValue("100");
    await creditInput(wrapper, 2).setValue("100");
    await flushPromises();

    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(openingBalanceService.postOpeningBalances).not.toHaveBeenCalled();
  });

  it("shows a posted entry read-only, with the reversal that corrects it", async () => {
    openingBalanceService.reverseOpeningBalances.mockResolvedValue({
      data: {
        ...OPEN,
        message: "Opening balances reversed by journal entry 10.",
      },
    });

    const wrapper = await mountView(POSTED);

    expect(wrapper.text()).toContain("The books are open");
    expect(wrapper.text()).toContain("Opening balances at 2026-01-01");
    expect(wrapper.text()).toContain("OPEN-2026");
    // Nothing to type into: the figures are a posted entry.
    expect(wrapper.find("#opening-date").exists()).toBe(false);
    expect(wrapper.find('button[type="submit"]').exists()).toBe(false);

    // The screen is read-only, so the bar offers the way back and — behind the
    // overflow menu, where a destructive step belongs — the reversal.
    expect(navbarActionTitles()).toEqual(["Back"]);
    expect(await openNavbarMenu()).toContain("Reverse opening balances");

    await clickNavbarMenuItem("Reverse opening balances");
    await flushPromises();

    expect(confirm).toHaveBeenCalled();
    expect(openingBalanceService.reverseOpeningBalances).toHaveBeenCalled();
    // A reversal leaves the books open again: the table comes back empty.
    expect(wrapper.text()).toContain("Open the books");
    expect(debitInput(wrapper, 1).exists()).toBe(true);
  });

  it("shows the API's sentence when the set is refused", async () => {
    openingBalanceService.postOpeningBalances.mockRejectedValue({
      response: {
        status: 400,
        data: {
          message:
            "Transaction date 2026-01-01 falls within a closed accounting period.",
        },
      },
    });

    const wrapper = await mountView();
    await debitInput(wrapper, 1).setValue("100");
    await creditInput(wrapper, 2).setValue("100");
    await flushPromises();
    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "closed accounting period",
    );
  });

  it("shows the API's sentence when the table cannot be read", async () => {
    openingBalanceService.getOpeningBalances.mockRejectedValue({
      response: {
        status: 403,
        data: { message: "Your account may not change journal entries." },
      },
    });
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [] },
    });

    const wrapper = mount(OpeningBalancesView);
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toBe(
      "Your account may not change journal entries.",
    );
  });
});
