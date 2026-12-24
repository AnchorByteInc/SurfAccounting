import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import PurchaseOrderFormView from "../purchase_orders/PurchaseOrderFormView.vue";
import purchaseOrderService from "../../services/purchaseOrderService";
import vendorService from "../../services/vendorService";
import accountService from "../../services/accountService";
import taxService from "../../services/taxService";
import itemService from "../../services/itemService";
import settingsService from "../../services/settingsService";
import { useRoute, useRouter } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  useRoute: vi.fn(() => ({ params: {} })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../services/purchaseOrderService");
vi.mock("../../services/vendorService");
vi.mock("../../services/accountService");
vi.mock("../../services/taxService");
vi.mock("../../services/itemService");
vi.mock("../../services/settingsService");

// The navbar collapses every action but the primary one on phones, so the tests
// below pin the viewport to a desktop width.
const originalMatchMedia = window.matchMedia;

const setDesktopViewport = () => {
  window.matchMedia = vi.fn((query) => ({
    matches: true,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
};

const navbarTitles = () =>
  Array.from(
    document.querySelectorAll("#navbar-actions button, #navbar-actions a"),
  )
    .map((item) => item.getAttribute("title"))
    // The triple-dot trigger is the bar's own furniture, not one of the view's
    // actions.
    .filter((title) => title && title !== "More Actions");

//: Opens the bar's triple-dot menu and returns the labels it holds.
const openMoreMenu = async () => {
  const trigger = Array.from(
    document.querySelectorAll("#navbar-actions button"),
  ).find((button) => button.getAttribute("title") === "More Actions");
  expect(trigger).toBeTruthy();
  trigger.click();
  await flushPromises();
  return Array.from(
    document.body.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).map((item) => item.querySelector("span:last-child")?.textContent.trim());
};

// An order the API has already stored, built fresh for every test because the form
// assigns the payload it is given and then edits its lines in place.
const storedOrder = (overrides = {}) => ({
  id: 1,
  order_number: "PO-0001",
  vendor_id: 1,
  order_date: "2026-03-04",
  expected_date: "2026-03-18",
  status: "draft",
  notes: "",
  terms: "",
  currency: "USD",
  base_currency: "USD",
  exchange_rate: null,
  rate_source: "manual",
  rate_date: null,
  subtotal: "100.00",
  tax: "10.00",
  total: "110.00",
  bill_id: null,
  bill_number: null,
  lines: [
    {
      id: 9,
      purchase_order_id: 1,
      description: "Paper",
      quantity: "2.00",
      unit_cost: "50.00",
      account_id: 1,
      taxes: [{ id: 1, name: "VAT", rate: "0.1" }],
    },
  ],
  ...overrides,
});

describe("PurchaseOrderFormView.vue", () => {
  beforeEach(() => {
    ["navbar-actions", "navbar-title"].forEach((id) => {
      if (document.getElementById(id)) return;
      const el = document.createElement("div");
      el.id = id;
      document.body.appendChild(el);
    });

    vi.resetAllMocks();
    setDesktopViewport();

    vendorService.getVendors.mockResolvedValue({
      data: { vendors: [{ id: 1, name: "Paper Co", currency: "USD" }] },
    });
    accountService.getAccounts.mockResolvedValue({
      data: {
        accounts: [
          { id: 1, code: "5000", name: "Office costs", type: "expense" },
        ],
      },
    });
    taxService.getTaxes.mockResolvedValue({
      data: { taxes: [{ id: 1, name: "VAT", rate: "0.1" }] },
    });
    itemService.getItems.mockResolvedValue({ data: { items: [] } });
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "USD" }] },
    });
  });

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    ["navbar-actions", "navbar-title"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) document.body.removeChild(el);
    });
  });

  const mountForm = async () => {
    const wrapper = mount(PurchaseOrderFormView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();
    return wrapper;
  };

  //: Fills the one line of a new order in, so the payload carries something.
  const fillFirstLine = async (wrapper) => {
    const row = wrapper.findAll("tbody tr")[0];
    const inputs = row.findAll("input");
    await inputs[0].setValue("Paper");
    await inputs[1].setValue(2);
    await inputs[2].setValue(50);
  };

  it("posts a create payload with the order's lines, priced as unit_cost", async () => {
    useRoute.mockReturnValue({ params: {} });
    const mockRouter = { push: vi.fn() };
    useRouter.mockReturnValue(mockRouter);
    purchaseOrderService.createPurchaseOrder.mockResolvedValue({
      data: { id: 1 },
    });

    const wrapper = await mountForm();
    await wrapper.findAll("select")[0].setValue(1); // Vendor
    await flushPromises();
    await fillFirstLine(wrapper);

    const row = wrapper.findAll("tbody tr")[0];
    await row.find('input[type="checkbox"]').setValue(true);

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(purchaseOrderService.createPurchaseOrder).toHaveBeenCalledWith(
      expect.objectContaining({
        vendor_id: 1,
        // An order with no promised delivery date says so by sending nothing.
        expected_date: null,
        lines: [
          expect.objectContaining({
            description: "Paper",
            quantity: 2,
            unit_cost: 50,
            account_id: 1,
            item_id: null,
            tax_ids: [1],
          }),
        ],
      }),
    );
    expect(mockRouter.push).toHaveBeenCalledWith("/purchase-orders");
  });

  it("refuses to save a line that is not filled in", async () => {
    useRoute.mockReturnValue({ params: {} });

    const wrapper = await mountForm();
    await wrapper.findAll("select")[0].setValue(1);
    await flushPromises();

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(purchaseOrderService.createPurchaseOrder).not.toHaveBeenCalled();
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "Every line needs a description",
    );
  });

  it("refuses an expected date before the order date", async () => {
    useRoute.mockReturnValue({ params: {} });

    const wrapper = await mountForm();
    await wrapper.findAll("select")[0].setValue(1);
    await flushPromises();
    await fillFirstLine(wrapper);

    const dates = wrapper.findAll('input[type="date"]');
    await dates[0].setValue("2026-03-10"); // order date
    await dates[1].setValue("2026-03-01"); // expected date, before it

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(purchaseOrderService.createPurchaseOrder).not.toHaveBeenCalled();
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "cannot be before the order date",
    );
  });

  it("is read-only once the order has left draft", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    purchaseOrderService.getPurchaseOrder.mockResolvedValue({
      data: storedOrder({ status: "sent" }),
    });

    const wrapper = await mountForm();

    expect(purchaseOrderService.getPurchaseOrder).toHaveBeenCalledWith("1");
    expect(wrapper.find("fieldset").attributes()).toHaveProperty("disabled");
    expect(wrapper.text()).toContain(
      "Purchase order PO-0001 cannot be edited because it is sent",
    );
    expect(navbarTitles()).not.toContain("Save");
    // The order can still be received, and that leads the bar; the print sits
    // beside it.
    expect(navbarTitles()).toEqual(["Receive", "Print"]);
    const folded = await openMoreMenu();
    expect(folded).toContain("Cancel Order");
  });

  it("updates a draft without restating its status or number", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    purchaseOrderService.getPurchaseOrder.mockResolvedValue({
      data: storedOrder(),
    });
    purchaseOrderService.updatePurchaseOrder.mockResolvedValue({
      data: storedOrder(),
    });

    const wrapper = await mountForm();
    const save = Array.from(
      document.querySelectorAll("#navbar-actions button"),
    ).find((button) => button.getAttribute("title") === "Save");
    save.click();
    await flushPromises();

    const payload = purchaseOrderService.updatePurchaseOrder.mock.calls[0][1];
    expect(purchaseOrderService.updatePurchaseOrder).toHaveBeenCalledWith(
      "1",
      expect.objectContaining({ vendor_id: 1, order_date: "2026-03-04" }),
    );
    expect(payload).not.toHaveProperty("status");
    expect(payload).not.toHaveProperty("order_number");
    expect(payload.lines[0]).toEqual(
      expect.objectContaining({ unit_cost: "50.00", tax_ids: [1] }),
    );
  });

  it("converts a received order into the draft bill it becomes", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    const mockRouter = { push: vi.fn() };
    useRouter.mockReturnValue(mockRouter);
    purchaseOrderService.getPurchaseOrder.mockResolvedValue({
      data: storedOrder({ status: "received" }),
    });
    purchaseOrderService.convertPurchaseOrder.mockResolvedValue({
      data: {
        purchase_order: storedOrder({ status: "converted" }),
        bill: { id: 15, bill_number: "BILL-0015" },
      },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = await mountForm();
    // Converting is the furthest a received order can go, so it leads the bar.
    const convertButton = Array.from(
      document.querySelectorAll("#navbar-actions button"),
    ).find((button) => button.getAttribute("title") === "Convert to bill");
    expect(convertButton).toBeTruthy();
    convertButton.click();
    await flushPromises();

    expect(purchaseOrderService.convertPurchaseOrder).toHaveBeenCalledWith("1");
    expect(mockRouter.push).toHaveBeenCalledWith("/bills/15/edit");
    confirmSpy.mockRestore();
  });
});
