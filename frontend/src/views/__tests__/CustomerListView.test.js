import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import CustomerListView from "../customers/CustomerListView.vue";
import customerService from "../../services/customerService";
import settingsService from "../../services/settingsService";
import {
  installNavbarTargets,
  navbarActionTitles,
  openNavbarMenu,
  removeNavbarTargets,
} from "./navbarTargets";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    props: ["to"],
    template: '<a :href="to"><slot /></a>',
  },
}));

vi.mock("../../services/customerService");
vi.mock("../../services/settingsService");

let mountedWrappers = [];

const mountList = async () => {
  const wrapper = mount(CustomerListView);
  mountedWrappers.push(wrapper);
  await flushPromises();
  return wrapper;
};

describe("CustomerListView.vue", () => {
  beforeEach(() => {
    // The view puts its actions in the header, which is a teleport target rather
    // than part of its own markup.
    installNavbarTargets();
    vi.resetAllMocks();
    customerService.getCustomers.mockResolvedValue({
      data: {
        customers: [
          {
            id: 1,
            name: "Acme Ltd",
            email: "books@acme.test",
            balance: "1234.50",
          },
        ],
        pages: 1,
        current_page: 1,
      },
    });
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "EUR" }] },
    });
  });

  afterEach(() => {
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];
    removeNavbarTargets();
  });

  it("prints a customer's balance in the ledger's currency, not a dollar sign", async () => {
    const wrapper = await mountList();

    // Q-09: a balance is kept in the currency the installation records, so a euro
    // ledger says € — the dollar sign and the `toFixed(2)` it replaced are gone.
    expect(wrapper.text()).toContain("€1,234.50");
    expect(wrapper.text()).not.toContain("$1,234.50");
  });

  it("offers the CSV export in the bar's more menu", async () => {
    await mountList();

    // The export is the occasional step, not the action the screen is for, so it
    // is an entry in the overflow menu rather than a button of its own.
    expect(navbarActionTitles()).not.toContain("Export CSV");
    expect(await openNavbarMenu()).toContain("Export CSV");
  });

  it("asks for the customers on screen, page and filters included", async () => {
    await mountList();

    expect(customerService.getCustomers).toHaveBeenCalledWith({
      page: 1,
      per_page: 10,
      name: "",
      email: "",
    });
  });
});
