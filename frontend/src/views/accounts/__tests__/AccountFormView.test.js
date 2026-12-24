import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import AccountFormView from "../AccountFormView.vue";
import accountService from "../../../services/accountService";
import { useRouter, useRoute } from "vue-router";
import {
  clickNavbarAction,
  installNavbarTargets,
  navbarActionTitles,
  removeNavbarTargets,
} from "../../__tests__/navbarTargets";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn(), back: vi.fn() })),
  useRoute: vi.fn(() => ({ params: {} })),
}));

vi.mock("../../../services/accountService");

describe("AccountFormView.vue", () => {
  let mountedWrappers = [];

  beforeEach(() => {
    // The view puts its Save and Cancel in the header, which is a teleport target
    // rather than part of the view's own markup.
    installNavbarTargets();
    vi.resetAllMocks();
    useRoute.mockReturnValue({ params: {} });
    useRouter.mockReturnValue({ push: vi.fn(), back: vi.fn() });
    accountService.getAccounts.mockResolvedValue({ data: { accounts: [] } });
  });

  afterEach(() => {
    // Unmount before the targets go: a component still teleporting into a removed
    // target patches a node that is no longer there.
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];
    removeNavbarTargets();
  });

  const mountEdit = async (account) => {
    useRoute.mockReturnValue({ params: { id: String(account.id) } });
    accountService.getAccount.mockResolvedValue({ data: account });
    const wrapper = mount(AccountFormView);
    mountedWrappers.push(wrapper);
    await flushPromises();
    return wrapper;
  };

  const mountCreate = async () => {
    const wrapper = mount(AccountFormView);
    mountedWrappers.push(wrapper);
    await flushPromises();
    return wrapper;
  };

  const cashFlowSelect = (wrapper) =>
    wrapper.find("#account_cash_flow_category");

  it("offers every cash-flow category plus the derived default", async () => {
    const wrapper = await mountEdit({
      id: 1,
      code: "1010",
      name: "Chequing",
      type: "Asset",
      subtype: "Bank",
      cash_flow_category: null,
      is_active: true,
    });

    const options = cashFlowSelect(wrapper)
      .findAll("option")
      .map((option) => option.text());
    expect(options).toEqual([
      "Derive from type and subtype",
      "Cash and cash equivalents",
      "Operating",
      "Investing",
      "Financing",
    ]);

    // `null` is what tells the API to derive the category from the type and
    // subtype, so the derived default is the option an unpinned account shows.
    expect(cashFlowSelect(wrapper).element.selectedIndex).toBe(0);
    expect(wrapper.text()).toContain("type and subtype decide it");
  });

  it("sends the chosen category", async () => {
    useRouter.mockReturnValue({ push: vi.fn(), back: vi.fn() });
    accountService.createAccount.mockResolvedValue({ data: { id: 2 } });

    const wrapper = await mountCreate();

    await wrapper.find("#account_code").setValue("1010");
    await wrapper.find("#account_name").setValue("Chequing");
    await wrapper.find("#account_type").setValue("Asset");
    await cashFlowSelect(wrapper).setValue("cash");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(accountService.createAccount).toHaveBeenCalledWith(
      expect.objectContaining({ cash_flow_category: "cash" }),
    );
  });

  it("sends null for an account whose category is derived", async () => {
    useRouter.mockReturnValue({ push: vi.fn(), back: vi.fn() });
    accountService.createAccount.mockResolvedValue({ data: { id: 2 } });

    const wrapper = await mountCreate();

    await wrapper.find("#account_code").setValue("5000");
    await wrapper.find("#account_name").setValue("Rent");
    await wrapper.find("#account_type").setValue("Expense");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = accountService.createAccount.mock.calls[0][0];
    expect(payload.cash_flow_category).toBeNull();
  });

  it("never sends the system flag, which the API owns", async () => {
    const wrapper = await mountEdit({
      id: 1,
      code: "1200",
      name: "Accounts Receivable",
      type: "Asset",
      subtype: "Accounts Receivable",
      is_active: true,
      is_system: true,
    });

    // It is reported, not offered as a switch: `is_system` is dump-only.
    expect(wrapper.text()).toContain("System account");
    expect(wrapper.findAll('input[type="checkbox"]').length).toBe(1);

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = accountService.updateAccount.mock.calls[0][1];
    expect(payload).not.toHaveProperty("is_system");
  });

  it("shows the API's message when a type change is refused", async () => {
    const message =
      "Account 1010 Chequing is Asset and has 12 journal line(s) and 0 " +
      "document line(s) posted to it, so its type cannot be changed to " +
      "Revenue: that would move its whole history onto a different statement. " +
      "Create the account with the right type and post a reclassification entry.";
    // A schema-wide rule has no field to sit next to, so marshmallow reports it
    // under `_schema`; the type select stays usable so the user can see why.
    accountService.updateAccount.mockRejectedValue({
      response: { status: 400, data: { _schema: [message] } },
    });
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountEdit({
      id: 1,
      code: "1010",
      name: "Chequing",
      type: "Asset",
      subtype: "Bank",
      is_active: true,
    });

    await wrapper.find("#account_type").setValue("Revenue");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(wrapper.text()).toContain(message);
    expect(wrapper.find("#account_type").element.disabled).toBe(false);
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
  });

  it("shows a refusal the API words as a plain message", async () => {
    const message =
      "Account 1010 Chequing is Asset and has postings, so its type cannot be changed.";
    accountService.updateAccount.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountEdit({
      id: 1,
      code: "1010",
      name: "Chequing",
      type: "Asset",
      subtype: "Bank",
      is_active: true,
    });

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(wrapper.text()).toContain(message);
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
  });

  it("does not offer a cash-flow section for a revenue or expense account", async () => {
    const wrapper = await mountEdit({
      id: 1,
      code: "4000",
      name: "Sales",
      type: "Revenue",
      subtype: "Income",
      is_active: true,
    });

    // Revenue and expenses are net income, which the statement always reports
    // under operating, so the API ignores a stored category for them.
    expect(cashFlowSelect(wrapper).element.disabled).toBe(true);
    expect(wrapper.text()).toContain("always operating");

    // Changing the type to one where the section is a real choice re-enables it.
    await wrapper.find("#account_type").setValue("Asset");
    await flushPromises();

    expect(cashFlowSelect(wrapper).element.disabled).toBe(false);
    expect(wrapper.text()).toContain("type and subtype decide it");
  });

  it("offers Save and Cancel in the header, not at the foot of the form", async () => {
    const push = vi.fn();
    useRouter.mockReturnValue({ push, back: vi.fn() });

    const wrapper = await mountEdit({
      id: 1,
      code: "1010",
      name: "Chequing",
      type: "Asset",
      subtype: "Bank",
      is_active: true,
    });

    // Save leads the bar and Cancel sits beside it; the card ends with the last
    // field rather than a row of buttons.
    expect(navbarActionTitles()).toEqual(["Save", "Cancel"]);
    expect(wrapper.find('form button[type="submit"]').exists()).toBe(false);

    // Save is the form's own submission, so the browser's `required` checks run
    // before anything is sent.
    await clickNavbarAction("Save");
    await flushPromises();
    expect(accountService.updateAccount).toHaveBeenCalled();

    await clickNavbarAction("Cancel");
    expect(push).toHaveBeenCalledWith("/settings/accounts");
  });
});
