import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import PurchaseOrderListView from "../purchase_orders/PurchaseOrderListView.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import purchaseOrderService from "../../services/purchaseOrderService";
import { useRouter } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    props: ["to"],
    template: '<a :href="to"><slot /></a>',
  },
}));

vi.mock("../../services/purchaseOrderService");

//: One order per state the lifecycle allows.
const orders = [
  {
    id: 1,
    order_number: "PO-0001",
    vendor: { id: 20, name: "Paper Co" },
    order_date: "2026-03-01",
    expected_date: "2026-03-15",
    status: "draft",
    total: "300.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "300.00",
    bill_id: null,
    bill_number: null,
  },
  {
    id: 2,
    order_number: "PO-0002",
    vendor: { id: 20, name: "Paper Co" },
    order_date: "2026-03-02",
    expected_date: null,
    status: "sent",
    total: "120.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "120.00",
    bill_id: null,
    bill_number: null,
  },
  {
    id: 3,
    order_number: "PO-0003",
    vendor: { id: 21, name: "Ink Ltd" },
    order_date: "2026-03-03",
    expected_date: "2026-03-20",
    status: "received",
    total: "80.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "80.00",
    bill_id: null,
    bill_number: null,
  },
  {
    id: 4,
    order_number: "PO-0004",
    vendor: { id: 21, name: "Ink Ltd" },
    order_date: "2026-03-04",
    expected_date: "2026-03-21",
    status: "converted",
    total: "60.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "60.00",
    bill_id: 15,
    bill_number: "BILL-0015",
  },
];

const push = vi.fn();

const mountList = async (rows = orders) => {
  purchaseOrderService.getPurchaseOrders.mockResolvedValue({
    data: {
      purchase_orders: rows,
      total: rows.length,
      pages: 1,
      current_page: 1,
      per_page: 10,
    },
  });
  const wrapper = mount(PurchaseOrderListView, {
    global: { stubs: ["RouterLink", "DateInput"] },
  });
  await flushPromises();
  return wrapper;
};

const rowActions = (wrapper) =>
  wrapper.findAllComponents(RowActionsMenu).map((menu) => menu.props("items"));

const actionLabels = (wrapper, rowIndex) =>
  rowActions(wrapper)[rowIndex].map((action) => action.label);

const runRowAction = async (wrapper, rowIndex, label) => {
  const action = rowActions(wrapper)[rowIndex].find(
    (entry) => entry.label === label,
  );
  expect(action).toBeTruthy();
  action.onClick();
  await flushPromises();
};

describe("PurchaseOrderListView.vue", () => {
  beforeEach(() => {
    if (!document.getElementById("navbar-actions")) {
      const el = document.createElement("div");
      el.id = "navbar-actions";
      document.body.appendChild(el);
    }

    vi.resetAllMocks();
    useRouter.mockReturnValue({ push });
    URL.createObjectURL = vi.fn(() => "blob:order");
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    const el = document.getElementById("navbar-actions");
    if (el) document.body.removeChild(el);
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("lists the API's purchase orders with their vendor and dates", async () => {
    const wrapper = await mountList();
    const text = wrapper.text();

    expect(purchaseOrderService.getPurchaseOrders).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, per_page: 10 }),
    );
    expect(text).toContain("PO-0001");
    expect(text).toContain("Paper Co");
    expect(text).toContain("2026-03-15");
    // An order with no promised delivery date says so rather than showing a gap.
    expect(text).toContain("Not promised");
    expect(text).toContain("$300.00");
  });

  it("asks the API for the orders still in play by default", async () => {
    await mountList();

    expect(purchaseOrderService.getPurchaseOrders).toHaveBeenCalledWith(
      expect.objectContaining({ status: "draft,sent,received" }),
    );
  });

  it("passes the search box and the chosen status to the API", async () => {
    const wrapper = await mountList();

    await wrapper.find('input[type="search"]').setValue("Ink");
    await flushPromises();
    expect(purchaseOrderService.getPurchaseOrders).toHaveBeenLastCalledWith(
      expect.objectContaining({ q: "Ink", page: 1 }),
    );

    await wrapper.find("select").setValue("received");
    await flushPromises();
    expect(purchaseOrderService.getPurchaseOrders).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: "received" }),
    );
  });

  it("links a converted order to the bill it became", async () => {
    const wrapper = await mountList();

    const link = wrapper
      .findAll("a")
      .find((anchor) => anchor.text() === "BILL-0015");
    expect(link.attributes("href")).toBe("/bills/15/edit");
  });

  it("opens the order when its row is clicked", async () => {
    const wrapper = await mountList();

    await wrapper.findAll("tbody tr")[0].trigger("click");

    expect(push).toHaveBeenCalledWith("/purchase-orders/1/edit");
  });

  it("offers the actions each status allows", async () => {
    const wrapper = await mountList();

    expect(actionLabels(wrapper, 0)).toEqual([
      "Download PDF",
      "Print",
      "Edit",
      "Send",
      "Receive",
      "Cancel Order",
      "Delete",
    ]);
    // A sent order can still be received, but no longer sent or edited.
    expect(actionLabels(wrapper, 1)).toEqual([
      "Download PDF",
      "Print",
      "Receive",
      "Cancel Order",
    ]);
    // A received order is the one that becomes a bill.
    expect(actionLabels(wrapper, 2)).toEqual([
      "Download PDF",
      "Print",
      "Cancel Order",
      "Convert to bill",
    ]);
    // A converted order has nothing left to do.
    expect(actionLabels(wrapper, 3)).toEqual(["Download PDF", "Print"]);
  });

  it("receives an order after confirming it, and reloads the list", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    purchaseOrderService.receivePurchaseOrder.mockResolvedValue({
      data: { id: 2 },
    });

    const wrapper = await mountList();
    await runRowAction(wrapper, 1, "Receive");

    expect(confirmSpy).toHaveBeenCalledWith(expect.stringContaining("PO-0002"));
    expect(purchaseOrderService.receivePurchaseOrder).toHaveBeenCalledWith(2);
    expect(purchaseOrderService.getPurchaseOrders).toHaveBeenCalledTimes(2);
    confirmSpy.mockRestore();
  });

  it("converts a received order into the bill it becomes", async () => {
    const confirmSpy = vi
      .spyOn(window, "confirm")
      .mockImplementation(() => true);
    purchaseOrderService.convertPurchaseOrder.mockResolvedValue({
      data: {
        purchase_order: { ...orders[2], status: "converted", bill_id: 15 },
        bill: { id: 15, bill_number: "BILL-0015" },
      },
    });

    const wrapper = await mountList();
    await runRowAction(wrapper, 2, "Convert to bill");

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("draft bill"),
    );
    expect(purchaseOrderService.convertPurchaseOrder).toHaveBeenCalledWith(3);
    expect(push).toHaveBeenCalledWith("/bills/15/edit");
    expect(wrapper.text()).toContain("BILL-0015");
    confirmSpy.mockRestore();
  });

  it("shows the API's refusal when a step is not allowed", async () => {
    const message =
      "Purchase order PO-0001 is draft, so it cannot be received. Only a draft " +
      "or a sent purchase order can be received.";
    purchaseOrderService.receivePurchaseOrder.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountList();
    await runRowAction(wrapper, 0, "Receive");

    expect(alertSpy).toHaveBeenCalledWith(message);
    confirmSpy.mockRestore();
    alertSpy.mockRestore();
  });

  it("explains what a purchase order is for when there are none", async () => {
    const wrapper = await mountList([]);

    expect(wrapper.text()).toContain("No purchase orders yet");
    expect(wrapper.text()).toContain("what you ask a vendor to supply");
    const link = wrapper
      .findAll("a")
      .find((anchor) => anchor.text() === "Place a purchase order");
    expect(link.attributes("href")).toBe("/purchase-orders/new");
  });
});
