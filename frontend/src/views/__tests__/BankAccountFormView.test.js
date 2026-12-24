import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import BankAccountFormView from "../bank_accounts/BankAccountFormView.vue";
import bankAccountService from "../../services/bankAccountService";
import accountService from "../../services/accountService";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { useRoute, useRouter } from "vue-router";
import {
  clickNavbarAction,
  installNavbarTargets,
  navbarActionTitles,
  removeNavbarTargets,
} from "./navbarTargets";

vi.mock("vue-router", () => ({
  useRoute: vi.fn(() => ({ params: {} })),
  useRouter: vi.fn(() => ({ push: vi.fn() })),
}));

vi.mock("../../services/bankAccountService");
vi.mock("../../services/accountService");

const assetAccounts = [
  { id: 1, code: "1000", name: "Cash", type: "Asset", subtype: "Bank" },
  {
    id: 2,
    code: "1010",
    name: "Savings Account",
    type: "Asset",
    subtype: "Savings",
  },
];

const push = vi.fn();

let mountedWrappers = [];

const mountForm = async () => {
  const wrapper = mount(BankAccountFormView);
  mountedWrappers.push(wrapper);
  await flushPromises();
  return wrapper;
};

const fillForm = async (wrapper) => {
  await wrapper.find("#bank_account_name").setValue("Business Checking");
  await wrapper.find("#bank_account_number").setValue("123-456");
  await wrapper.find("#bank_account_ledger").setValue(1);
};

describe("BankAccountFormView.vue", () => {
  beforeEach(() => {
    // The view puts its Save and Cancel in the header, which is a teleport target
    // rather than part of the view's own markup.
    installNavbarTargets();
    vi.resetAllMocks();
    useRoute.mockReturnValue({ params: {} });
    useRouter.mockReturnValue({ push });
    accountService.getAccounts.mockResolvedValue({
      data: { accounts: assetAccounts },
    });
  });

  afterEach(() => {
    // Unmount before the targets go: a component still teleporting into a removed
    // target patches a node that is no longer there.
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];
    removeNavbarTargets();
  });

  it("offers only asset accounts, as code - name with the subtype", async () => {
    const wrapper = await mountForm();

    expect(accountService.getAccounts).toHaveBeenCalledWith({
      type: "asset",
      per_page: PICKER_PAGE_SIZE,
    });

    const options = wrapper
      .find("#bank_account_ledger")
      .findAll("option")
      .map((option) => option.text());
    expect(options).toEqual([
      "Select an asset account",
      "1000 - Cash (Bank)",
      "1010 - Savings Account (Savings)",
    ]);
  });

  it("posts the new bank account and returns to the list", async () => {
    bankAccountService.createBankAccount.mockResolvedValue({ data: { id: 3 } });

    const wrapper = await mountForm();
    await fillForm(wrapper);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(bankAccountService.createBankAccount).toHaveBeenCalledWith({
      name: "Business Checking",
      account_number: "123-456",
      account_id: 1,
    });
    expect(push).toHaveBeenCalledWith("/bank-accounts");
  });

  it("offers Save and Cancel in the header, not at the foot of the form", async () => {
    const wrapper = await mountForm();

    expect(navbarActionTitles()).toEqual(["Save", "Cancel"]);
    expect(wrapper.find('form button[type="submit"]').exists()).toBe(false);

    // Save is the form's own submission, so the browser's `required` checks run
    // before anything is sent: an empty form is refused rather than posted.
    await clickNavbarAction("Save");
    expect(bankAccountService.createBankAccount).not.toHaveBeenCalled();

    await fillForm(wrapper);
    await clickNavbarAction("Save");
    await flushPromises();
    expect(bankAccountService.createBankAccount).toHaveBeenCalled();

    await clickNavbarAction("Cancel");
    expect(push).toHaveBeenCalledWith("/bank-accounts");
  });

  it("sends an omitted account number as null", async () => {
    bankAccountService.createBankAccount.mockResolvedValue({ data: { id: 3 } });

    const wrapper = await mountForm();
    await wrapper.find("#bank_account_name").setValue("Business Checking");
    await wrapper.find("#bank_account_ledger").setValue(1);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(bankAccountService.createBankAccount.mock.calls[0][0]).toMatchObject(
      { account_number: null },
    );
  });

  it("shows the API's message next to the ledger account it refuses", async () => {
    const message =
      "Account 4000 - Sales is Revenue, not an asset. A bank account has to " +
      "point at an asset account: the reconciliation compares the statement " +
      "with that account's ledger balance.";
    bankAccountService.createBankAccount.mockRejectedValue({
      response: { status: 400, data: { account_id: [message] } },
    });
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountForm();
    await fillForm(wrapper);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(wrapper.text()).toContain(message);
    // A field message belongs next to its input, not in a dialog.
    expect(alertSpy).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();

    alertSpy.mockRestore();
  });

  it("loads and pre-selects the record it edits", async () => {
    useRoute.mockReturnValue({ params: { id: "2" } });
    bankAccountService.getBankAccount.mockResolvedValue({
      data: {
        id: 2,
        name: "Savings",
        account_number: null,
        account_id: 2,
        account_code: "1010",
        account_name: "Savings Account",
        balance: "4000.00",
        reconciliation_id: null,
      },
    });
    bankAccountService.updateBankAccount.mockResolvedValue({ data: { id: 2 } });

    const wrapper = await mountForm();

    expect(bankAccountService.getBankAccount).toHaveBeenCalledWith("2");
    expect(wrapper.find("#bank_account_name").element.value).toBe("Savings");
    expect(wrapper.find("#bank_account_ledger").element.value).toBe("2");

    await wrapper.find("#bank_account_name").setValue("Savings Account");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(bankAccountService.updateBankAccount).toHaveBeenCalledWith("2", {
      name: "Savings Account",
      account_number: null,
      account_id: 2,
    });
    expect(push).toHaveBeenCalledWith("/bank-accounts");
  });
});
