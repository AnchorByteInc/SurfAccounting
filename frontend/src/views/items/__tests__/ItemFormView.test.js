import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import ItemFormView from "../ItemFormView.vue";
import itemService from "../../../services/itemService";
import accountService from "../../../services/accountService";
import taxService from "../../../services/taxService";
import { useRoute } from "vue-router";
import {
  clickNavbarAction,
  installNavbarTargets,
  navbarActionTitles,
  removeNavbarTargets,
} from "../../__tests__/navbarTargets";

const { push } = vi.hoisted(() => ({ push: vi.fn() }));

vi.mock("vue-router", () => ({
  useRouter: () => ({ push }),
  useRoute: vi.fn(() => ({ params: {} })),
}));

vi.mock("../../../services/itemService");
vi.mock("../../../services/accountService");
vi.mock("../../../services/taxService");

const ITEM = {
  id: 1,
  name: "Consulting",
  description: "",
  price: "150.00",
  sellable: true,
  income_account_id: 1,
  purchaseable: false,
  expense_account_id: null,
  sales_taxes: [{ id: 3, name: "VAT", rate: "0.2" }],
};

let mountedWrappers = [];

const mountForm = async () => {
  const wrapper = mount(ItemFormView);
  mountedWrappers.push(wrapper);
  await flushPromises();
  return wrapper;
};

describe("ItemFormView.vue", () => {
  beforeEach(() => {
    // The view puts its Save and Cancel in the header, which is a teleport target
    // rather than part of the view's own markup.
    installNavbarTargets();
    vi.resetAllMocks();
    useRoute.mockReturnValue({ params: {} });
    accountService.getAccounts.mockResolvedValue({
      data: {
        accounts: [
          { id: 1, code: "4000", name: "Sales", type: "Revenue" },
          { id: 2, code: "5000", name: "Costs", type: "Expense" },
        ],
      },
    });
    taxService.getTaxes.mockResolvedValue({ data: { taxes: [] } });
  });

  afterEach(() => {
    // Unmount before the targets go: a component still teleporting into a removed
    // target patches a node that is no longer there.
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];
    removeNavbarTargets();
  });

  it("offers Save and Cancel in the header, not at the foot of the card", async () => {
    const wrapper = await mountForm();

    expect(navbarActionTitles()).toEqual(["Save", "Cancel"]);
    // The card ends with the last field rather than a row of buttons.
    expect(wrapper.find('form button[type="submit"]').exists()).toBe(false);
    expect(wrapper.find(".btn-primary").exists()).toBe(false);
  });

  it("creates the item from the header and returns to the list", async () => {
    itemService.createItem.mockResolvedValue({ data: { id: 2 } });

    const wrapper = await mountForm();
    await wrapper.find("input[type='text']").setValue("Consulting");
    await clickNavbarAction("Save");

    expect(itemService.createItem).toHaveBeenCalledWith(
      expect.objectContaining({ name: "Consulting" }),
    );
    expect(push).toHaveBeenCalledWith("/items");
  });

  it("is refused by the browser while the name is missing", async () => {
    itemService.createItem.mockResolvedValue({ data: { id: 2 } });

    const wrapper = await mountForm();

    // Save goes through the form, so its `required` fields are still checked
    // before a request is made — an empty item is not sent to the API.
    await clickNavbarAction("Save");
    expect(itemService.createItem).not.toHaveBeenCalled();

    await wrapper.find("input[type='text']").setValue("Consulting");
    await clickNavbarAction("Save");
    expect(itemService.createItem).toHaveBeenCalled();
  });

  it("edits an existing item, keeping what a cleared switch no longer covers out", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    itemService.getItem.mockResolvedValue({ data: ITEM });
    itemService.updateItem.mockResolvedValue({ data: ITEM });

    const wrapper = await mountForm();
    expect(wrapper.find("input[type='text']").element.value).toBe("Consulting");

    await clickNavbarAction("Save");

    expect(itemService.updateItem).toHaveBeenCalledWith(
      "1",
      expect.objectContaining({ expense_account_id: null }),
    );
    expect(push).toHaveBeenCalledWith("/items");
  });

  it("leaves with Cancel, writing nothing", async () => {
    await mountForm();

    await clickNavbarAction("Cancel");

    expect(push).toHaveBeenCalledWith("/items");
    expect(itemService.createItem).not.toHaveBeenCalled();
    expect(itemService.updateItem).not.toHaveBeenCalled();
  });

  it("shows a refusal that names no field in the banner at the top", async () => {
    itemService.createItem.mockRejectedValue({
      response: {
        status: 400,
        data: { message: "An item needs an income account to be sellable." },
      },
    });

    const wrapper = await mountForm();
    await wrapper.find("input[type='text']").setValue("Consulting");
    await clickNavbarAction("Save");

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "An item needs an income account to be sellable.",
    );
    expect(push).not.toHaveBeenCalled();
  });
});
