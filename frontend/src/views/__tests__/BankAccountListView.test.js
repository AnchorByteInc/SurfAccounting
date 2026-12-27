import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import BankAccountListView from "../bank_accounts/BankAccountListView.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import bankAccountService from "../../services/bankAccountService";
import { useRouter } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    props: ["to"],
    template: '<a :href="to"><slot /></a>',
  },
}));

vi.mock("../../services/bankAccountService");

const accounts = [
  {
    id: 1,
    name: "Checking",
    account_number: "123-456",
    account_id: 1,
    account_code: "1000",
    account_name: "Cash",
    balance: "1250.00",
    reconciliation_id: 3,
  },
  {
    id: 2,
    name: "Savings",
    account_number: null,
    account_id: 2,
    account_code: "1010",
    account_name: "Savings Account",
    balance: "4000.00",
    reconciliation_id: null,
  },
];

const push = vi.fn();

const mountView = async (bankAccounts = accounts) => {
  bankAccountService.getBankAccounts.mockResolvedValue({
    data: {
      bank_accounts: bankAccounts,
      total: bankAccounts.length,
      pages: 1,
      current_page: 1,
      per_page: 10,
    },
  });
  const wrapper = mount(BankAccountListView);
  await flushPromises();
  return wrapper;
};

const rowActions = (wrapper) =>
  wrapper.findAllComponents(RowActionsMenu).map((menu) => menu.props("items"));

describe("BankAccountListView.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    useRouter.mockReturnValue({ push });
    ["navbar-actions"].forEach((id) => {
      if (document.getElementById(id)) return;
      const el = document.createElement("div");
      el.id = id;
      document.body.appendChild(el);
    });
  });

  it("lists the API's bank accounts with their ledger account and balance", async () => {
    const wrapper = await mountView();
    const text = wrapper.text();

    expect(bankAccountService.getBankAccounts).toHaveBeenCalledWith({
      page: 1,
      per_page: 10,
    });
    expect(text).toContain("Checking");
    expect(text).toContain("123-456");
    // The ledger account is shown as `code - name`, not as a bare id.
    expect(text).toContain("1000 - Cash");
    expect(text).toContain("1010 - Savings Account");
    // The balance arrives as a string in the ledger's currency.
    expect(text).toContain("$1,250.00");
    expect(text).toContain("$4,000.00");
    expect(text).not.toContain("NaN");
  });

  it("marks a credit card row as one", async () => {
    const card = {
      id: 3,
      name: "Visa",
      account_number: "**** 4242",
      account_id: 3,
      account_code: "2300",
      account_name: "Credit Card",
      kind: "credit_card",
      balance: "250.00",
      reconciliation_id: null,
    };

    const wrapper = await mountView([...accounts, card]);

    // The balance of a card is what it owes, and the row says which account it is
    // (M-24).
    expect(wrapper.text()).toContain("Credit card");
    expect(wrapper.text()).toContain("2300 - Credit Card");
    expect(wrapper.text()).toContain("$250.00");
    expect(rowActions(wrapper)[2].map((action) => action.label)).toEqual([
      "Reconcile",
      "Edit",
      "Delete",
    ]);
  });

  it("offers reconcile, edit and delete on every row", async () => {
    const wrapper = await mountView();
    const [first, second] = rowActions(wrapper);

    // A draft is already open on the first account, so the action says so.
    expect(first.map((action) => action.label)).toEqual([
      "Continue reconciling",
      "Edit",
      "Delete",
    ]);
    expect(first[0].to).toBe("/bank-accounts/1/reconcile");
    expect(first[1].to).toBe("/bank-accounts/1/edit");
    expect(first[2].tone).toBe("error");

    expect(second.map((action) => action.label)).toEqual([
      "Reconcile",
      "Edit",
      "Delete",
    ]);
    expect(second[0].to).toBe("/bank-accounts/2/reconcile");
  });

  it("opens the reconciliation when a row is clicked", async () => {
    const wrapper = await mountView();

    await wrapper.findAll("tbody tr")[0].trigger("click");

    expect(push).toHaveBeenCalledWith("/bank-accounts/1/reconcile");
  });

  it("explains what an account is for when there are none", async () => {
    const wrapper = await mountView([]);

    expect(wrapper.text()).toContain("No bank or card accounts yet");
    expect(wrapper.text()).toContain("ledger account");
    const link = wrapper
      .findAll("a")
      .find((anchor) => anchor.text() === "Add a bank or card account");
    expect(link.attributes("href")).toBe("/bank-accounts/new");
  });

  it("shows the API's refusal when an account with a reconciliation is deleted", async () => {
    const message =
      "Bank account 'Checking' has 1 reconciliation(s) and cannot be deleted. " +
      "Delete the drafts first: a completed reconciliation is the record of a " +
      "period that was agreed with the bank.";
    bankAccountService.deleteBankAccount.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountView();
    const deleteAction = rowActions(wrapper)[0].find(
      (action) => action.label === "Delete",
    );
    deleteAction.onClick();
    await flushPromises();

    expect(confirmSpy).toHaveBeenCalled();
    expect(bankAccountService.deleteBankAccount).toHaveBeenCalledWith(1);
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "cannot be deleted",
    );

    confirmSpy.mockRestore();
    alertSpy.mockRestore();
  });
});
