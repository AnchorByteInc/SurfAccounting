import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import ReconciliationView from "../bank_accounts/ReconciliationView.vue";
import bankAccountService from "../../services/bankAccountService";
import reconciliationService from "../../services/reconciliationService";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { useRoute } from "vue-router";

vi.mock("vue-router", () => ({
  useRoute: vi.fn(() => ({ params: { id: "1" } })),
  RouterLink: {
    props: ["to"],
    template: '<a :href="to"><slot /></a>',
  },
}));

vi.mock("../../services/bankAccountService");
vi.mock("../../services/reconciliationService");

const bankAccount = {
  id: 1,
  name: "Checking",
  account_number: "123-456",
  account_id: 1,
  account_code: "1000",
  account_name: "Cash",
  balance: "1250.00",
  reconciliation_id: 3,
};

const ledgerLines = () => [
  {
    journal_entry_line_id: 1,
    journal_entry_id: 1,
    date: "2026-02-27",
    reference: "Opening float",
    memo: "Opening float",
    description: null,
    amount: "500.00",
    cleared: true,
  },
  {
    journal_entry_line_id: 2,
    journal_entry_id: 2,
    date: "2026-03-05",
    reference: "INV-1",
    memo: null,
    description: null,
    amount: "1000.00",
    cleared: false,
  },
];

const statementLines = () => [
  {
    id: 1,
    date: "2026-03-05",
    description: "Customer payment",
    reference: "INV-1",
    amount: "1000.00",
    matched: true,
    journal_entry_line_id: 2,
  },
];

//: A reconciliation as the API answers one — the figures and both sides.
const makeReconciliation = (overrides = {}) => ({
  id: 3,
  bank_account_id: 1,
  bank_account: bankAccount,
  start_date: "2026-03-01",
  end_date: "2026-03-31",
  status: "draft",
  completed_date: null,
  notes: null,
  starting_balance: "500.00",
  ending_balance: "1250.00",
  cleared_total: "750.00",
  cleared_balance: "1250.00",
  difference: "0.00",
  statement_total: "1000.00",
  unmatched_statement_lines: 0,
  lines: ledgerLines(),
  statement_lines: statementLines(),
  ...overrides,
});

//: The same row as the list endpoint answers it: figures, no lines.
const makeListRow = (overrides = {}) => {
  const { lines, statement_lines, ...row } = makeReconciliation(overrides);
  return row;
};

const today = () => new Date().toISOString().slice(0, 10);
const firstOfMonth = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-01`;
};

const mountView = async ({
  reconciliations = [],
  full = null,
  account = bankAccount,
} = {}) => {
  bankAccountService.getBankAccount.mockResolvedValue({ data: account });
  reconciliationService.getReconciliations.mockResolvedValue({
    data: {
      reconciliations,
      total: reconciliations.length,
      pages: 1,
      current_page: 1,
      per_page: reconciliations.length,
    },
  });
  if (full) {
    reconciliationService.getReconciliation.mockResolvedValue({ data: full });
  }
  const wrapper = mount(ReconciliationView);
  await flushPromises();
  return wrapper;
};

const buttonByLabel = (wrapper, label) =>
  wrapper.findAll("button").find((button) => button.text() === label);

describe("ReconciliationView.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    useRoute.mockReturnValue({ params: { id: "1" } });
  });

  it("starts a reconciliation when the account has no draft", async () => {
    reconciliationService.createReconciliation.mockResolvedValue({
      data: makeReconciliation(),
    });

    const wrapper = await mountView();

    expect(bankAccountService.getBankAccount).toHaveBeenCalledWith(1);
    expect(reconciliationService.getReconciliations).toHaveBeenCalledWith({
      bank_account_id: 1,
      per_page: PICKER_PAGE_SIZE,
    });
    expect(wrapper.text()).toContain("Start a reconciliation");
    // The period defaults to the month to date.
    expect(wrapper.find("#reconciliation_start").element.value).toBe(
      firstOfMonth(),
    );
    expect(wrapper.find("#reconciliation_end").element.value).toBe(today());

    await wrapper.find("#reconciliation_ending_balance").setValue("1250.00");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(reconciliationService.createReconciliation).toHaveBeenCalledWith({
      bank_account_id: 1,
      start_date: firstOfMonth(),
      end_date: today(),
      ending_balance: "1250",
    });
    // The draft is open now, so the working screen replaces the start card.
    expect(wrapper.text()).not.toContain("Start a reconciliation");
    expect(buttonByLabel(wrapper, "Complete Reconciliation")).toBeDefined();
  });

  it("words the closing balance for a card, whose statement prints the other way round", async () => {
    const card = {
      ...bankAccount,
      id: 2,
      name: "Visa",
      account_number: "**** 4242",
      account_code: "2300",
      account_name: "Credit Card",
      balance: "250.00",
      kind: "credit_card",
      reconciliation_id: null,
    };

    const wrapper = await mountView({ account: card });

    // The balance of a card is what it owes, not what it holds (M-24).
    expect(wrapper.text()).toContain("balance $250.00");
    expect(wrapper.text()).toContain(
      "The balance the card statement says is owed",
    );
  });

  it("tells a card's owner not to turn the statement's signs round", async () => {
    const card = {
      ...bankAccount,
      id: 2,
      name: "Visa",
      account_code: "2300",
      account_name: "Credit Card",
      balance: "250.00",
      kind: "credit_card",
      reconciliation_id: 4,
    };
    const draft = makeReconciliation({
      id: 4,
      bank_account_id: 2,
      bank_account: card,
    });

    const wrapper = await mountView({
      reconciliations: [
        makeListRow({ id: 4, bank_account_id: 2, bank_account: card }),
      ],
      full: draft,
      account: card,
    });

    expect(wrapper.text()).toContain("a purchase is a positive amount");
    expect(wrapper.text()).toContain("Statement");
  });

  it("opens the draft that is already in progress", async () => {
    const draft = makeReconciliation();
    const wrapper = await mountView({
      reconciliations: [makeListRow()],
      full: draft,
    });

    // The list has no lines, so the draft is fetched in full.
    expect(reconciliationService.getReconciliation).toHaveBeenCalledWith(3);
    expect(wrapper.text()).toContain("2026-03-01 to 2026-03-31");
    expect(wrapper.text()).toContain("$500.00");
    expect(wrapper.text()).toContain("$750.00");
    expect(wrapper.text()).toContain("$1,250.00");
    // Balanced, so the strip says so rather than showing an unexplained amount.
    expect(wrapper.text()).toContain("Cleared — nothing outstanding");
    // A line dated before the period is labelled as an earlier-period item.
    expect(wrapper.text()).toContain("Earlier period");
  });

  it("sends the complete set of cleared ids when a line is ticked", async () => {
    reconciliationService.setClearedLines
      .mockResolvedValueOnce({
        data: makeReconciliation({
          lines: ledgerLines().map((line) => ({ ...line, cleared: true })),
        }),
      })
      .mockResolvedValueOnce({
        data: makeReconciliation({
          lines: ledgerLines().map((line) => ({
            ...line,
            cleared: line.journal_entry_line_id === 2,
          })),
        }),
      });

    const wrapper = await mountView({
      reconciliations: [makeListRow()],
      full: makeReconciliation(),
    });

    let checkboxes = wrapper.findAll('input[type="checkbox"]');
    expect(checkboxes).toHaveLength(2);
    expect(checkboxes[0].element.checked).toBe(true);
    expect(checkboxes[1].element.checked).toBe(false);

    await checkboxes[1].setValue(true);
    await flushPromises();

    // Both lines, not just the one that changed: the endpoint replaces the set.
    expect(reconciliationService.setClearedLines).toHaveBeenNthCalledWith(
      1,
      3,
      [1, 2],
    );

    checkboxes = wrapper.findAll('input[type="checkbox"]');
    await checkboxes[0].setValue(false);
    await flushPromises();

    expect(reconciliationService.setClearedLines).toHaveBeenNthCalledWith(
      2,
      3,
      [2],
    );
  });

  it("keeps Complete Reconciliation disabled until the difference is zero and every row is matched", async () => {
    const wrapper = await mountView({
      reconciliations: [makeListRow()],
      full: makeReconciliation({
        ending_balance: "1262.00",
        cleared_balance: "1250.00",
        difference: "12.00",
        unmatched_statement_lines: 1,
      }),
    });

    const blocked = buttonByLabel(wrapper, "Complete Reconciliation");
    expect(blocked.attributes("disabled")).toBeDefined();
    expect(wrapper.text()).toContain("$12.00 still unexplained");
    expect(wrapper.text()).toContain("Cannot complete yet");
    expect(wrapper.text()).toContain("$12.00 away from");
    expect(wrapper.text()).toContain("1 statement line has not been matched");

    const balanced = await mountView({
      reconciliations: [makeListRow()],
      full: makeReconciliation(),
    });

    const enabled = buttonByLabel(balanced, "Complete Reconciliation");
    expect(enabled.attributes("disabled")).toBeUndefined();
    expect(balanced.text()).not.toContain("Cannot complete yet");
  });

  it("saves a corrected statement closing balance", async () => {
    reconciliationService.updateReconciliation.mockResolvedValue({
      data: makeReconciliation({
        ending_balance: "1300.00",
        difference: "50.00",
      }),
    });

    const wrapper = await mountView({
      reconciliations: [makeListRow()],
      full: makeReconciliation(),
    });

    const field = wrapper.find("#draft_ending_balance");
    expect(field.element.value).toBe("1250.00");
    await field.setValue("1300");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(reconciliationService.updateReconciliation).toHaveBeenCalledWith(3, {
      ending_balance: "1300",
    });
    // The API answers with the re-derived summary, so the strip shows the new
    // difference rather than anything the SPA worked out for itself.
    expect(wrapper.text()).toContain("$1,300.00");
    expect(wrapper.text()).toContain("$50.00 still unexplained");
  });

  it("shows the API's refusal when the period cannot be completed", async () => {
    const message =
      "Reconciliation 3 cannot be completed: 1 statement line has not been " +
      "matched to the ledger. A difference is either an entry that has not been " +
      "posted yet — a bank fee, for example — or a line that has not been cleared.";
    reconciliationService.completeReconciliation.mockRejectedValue({
      response: { status: 400, data: { message } },
    });

    const wrapper = await mountView({
      reconciliations: [makeListRow()],
      full: makeReconciliation(),
    });

    await buttonByLabel(wrapper, "Complete Reconciliation").trigger("click");
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "cannot be completed",
    );
  });

  it("deletes the draft after confirming and returns to the start card", async () => {
    reconciliationService.deleteReconciliation.mockResolvedValue({
      data: { message: "Reconciliation deleted" },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = await mountView({
      reconciliations: [makeListRow()],
      full: makeReconciliation(),
    });

    // The account has no draft once the delete has gone through.
    reconciliationService.getReconciliations.mockResolvedValue({
      data: {
        reconciliations: [],
        total: 0,
        pages: 1,
        current_page: 1,
        per_page: 0,
      },
    });

    await buttonByLabel(wrapper, "Delete Draft").trigger("click");
    await flushPromises();

    expect(confirmSpy).toHaveBeenCalled();
    expect(reconciliationService.deleteReconciliation).toHaveBeenCalledWith(3);
    expect(wrapper.text()).toContain("Start a reconciliation");
    expect(wrapper.text()).not.toContain("Delete Draft");

    confirmSpy.mockRestore();
  });

  it("renders a completed reconciliation read-only", async () => {
    const completed = makeReconciliation({
      id: 2,
      status: "completed",
      completed_date: "2026-03-31",
      start_date: "2026-02-01",
      end_date: "2026-02-28",
    });
    reconciliationService.getReconciliation.mockResolvedValue({
      data: completed,
    });

    const wrapper = await mountView({
      reconciliations: [makeListRow({ id: 2, status: "completed" })],
    });

    // Nothing is open yet: the account's history is the way back in.
    expect(wrapper.text()).toContain("Completed reconciliations");
    await wrapper.find("tbody tr").trigger("click");
    await flushPromises();

    expect(reconciliationService.getReconciliation).toHaveBeenCalledWith(2);
    expect(wrapper.text()).toContain("Agreed on 2026-03-31");
    expect(wrapper.text()).toContain("Lines cleared");
    expect(wrapper.text()).toContain("Opening float");

    // Read-only: no ticks to make, nothing to import, nothing to delete.
    expect(wrapper.findAll('input[type="checkbox"]')).toHaveLength(0);
    expect(wrapper.find('input[type="file"]').exists()).toBe(false);
    expect(buttonByLabel(wrapper, "Delete Draft")).toBeUndefined();
    expect(buttonByLabel(wrapper, "Complete Reconciliation")).toBeUndefined();
  });

  it("imports the statement as a file and reports what matched", async () => {
    reconciliationService.importStatement.mockResolvedValue({
      data: makeReconciliation({
        statement_lines: [
          ...statementLines(),
          {
            id: 2,
            date: "2026-03-09",
            description: "Bank fee",
            reference: null,
            amount: "-12.00",
            matched: false,
            journal_entry_line_id: null,
          },
        ],
        unmatched_statement_lines: 1,
      }),
    });

    const wrapper = await mountView({
      reconciliations: [makeListRow()],
      full: makeReconciliation(),
    });

    const file = new File(
      ["date,description,amount\n2026-03-05,Customer payment,1000.00\n"],
      "statement.csv",
      { type: "text/csv" },
    );
    const input = wrapper.find('input[type="file"]');
    expect(input.attributes("accept")).toBe(".csv");
    Object.defineProperty(input.element, "files", { value: [file] });
    await input.trigger("change");
    await flushPromises();

    expect(reconciliationService.importStatement).toHaveBeenCalledWith(3, file);
    expect(wrapper.text()).toContain("2 row(s)");
    expect(wrapper.text()).toContain("1 matched to the ledger");
    expect(wrapper.text()).toContain("1 still to explain");
    expect(wrapper.text()).toContain("Unmatched");
  });
});
