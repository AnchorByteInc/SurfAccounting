import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import PaymentListView from "../payments/PaymentListView.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import paymentService from "../../services/paymentService";
import invoiceService from "../../services/invoiceService";
import billService from "../../services/billService";
import customerService from "../../services/customerService";
import vendorService from "../../services/vendorService";
import accountService from "../../services/accountService";
import settingsService from "../../services/settingsService";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../services/paymentService");
vi.mock("../../services/invoiceService");
vi.mock("../../services/billService");
vi.mock("../../services/customerService");
vi.mock("../../services/vendorService");
vi.mock("../../services/accountService");
vi.mock("../../services/settingsService");

const receipts = [
  {
    id: 1,
    date: "2026-02-01",
    amount: "120.00",
    settlement_amount: null,
    customer_id: 10,
    invoice_id: 7,
    account_id: 1,
    method: "Bank Transfer",
    is_unapplied: false,
  },
  {
    id: 2,
    date: "2026-02-02",
    amount: "300.00",
    settlement_amount: null,
    customer_id: 10,
    invoice_id: null,
    account_id: 1,
    method: "Check",
    is_unapplied: true,
  },
];

const vendorPayments = [
  {
    id: 5,
    date: "2026-02-03",
    amount: "75.50",
    settlement_amount: null,
    vendor_id: 3,
    bill_id: 12,
    account_id: 1,
    method: "Bank Transfer",
    reference: "DD-8841",
    is_unapplied: false,
  },
];

const invoicesOfCustomer = [
  {
    id: 7,
    invoice_number: "INV-0003",
    issue_date: "2026-01-20",
    balance: "20.00",
    status: "approved",
    base_currency: "USD",
  },
  {
    id: 9,
    invoice_number: "INV-0009",
    issue_date: "2026-02-01",
    balance: "120.00",
    status: "sent",
    base_currency: "USD",
  },
  {
    id: 8,
    invoice_number: "INV-0008",
    issue_date: "2026-01-10",
    balance: "0.00",
    status: "paid",
    base_currency: "USD",
  },
];

const billsOfVendor = [
  {
    id: 12,
    bill_number: "BILL-12",
    issue_date: "2026-01-25",
    balance: "75.50",
    status: "approved",
    base_currency: "USD",
  },
];

const mountRegister = async () => {
  paymentService.getPayments.mockResolvedValue({
    data: { payments: receipts, pages: 1, current_page: 1 },
  });
  paymentService.getVendorPayments.mockResolvedValue({
    data: { vendor_payments: vendorPayments, pages: 1, current_page: 1 },
  });

  const wrapper = mount(PaymentListView, {
    global: {
      stubs: ["RouterLink", "DateInput", "PaymentModal", "VendorPaymentModal"],
    },
  });
  await flushPromises();
  return wrapper;
};

const rowActions = (wrapper) =>
  wrapper.findAllComponents(RowActionsMenu).map((menu) => menu.props("items"));

const runRowAction = async (wrapper, rowIndex, label) => {
  const action = rowActions(wrapper)[rowIndex].find(
    (entry) => entry.label === label,
  );
  expect(action).toBeTruthy();
  action.onClick();
  await flushPromises();
};

// The Apply button of one document in the dialog, so a test names which document
// the money is settled against instead of taking whichever is listed first.
const applyButtonFor = (wrapper, documentNumber) => {
  const row = wrapper
    .findAll(".modal-container li")
    .find((item) => item.text().includes(documentNumber));
  expect(row).toBeTruthy();
  return row.findAll("button").find((button) => button.text() === "Apply");
};

describe("PaymentListView.vue", () => {
  beforeEach(() => {
    // Teleport target used by the layout header actions.
    if (!document.getElementById("navbar-actions")) {
      const el = document.createElement("div");
      el.id = "navbar-actions";
      document.body.appendChild(el);
    }

    vi.resetAllMocks();
    customerService.getCustomers.mockResolvedValue({
      data: { customers: [{ id: 10, name: "Acme Ltd" }] },
    });
    vendorService.getVendors.mockResolvedValue({
      data: { vendors: [{ id: 3, name: "Widgets Wholesale" }] },
    });
    accountService.getAccounts.mockResolvedValue({
      data: { accounts: [{ id: 1, code: "1000", name: "Cash" }] },
    });
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "USD" }] },
    });
    invoiceService.getInvoices.mockResolvedValue({
      data: { invoices: invoicesOfCustomer },
    });
    billService.getBills.mockResolvedValue({ data: { bills: billsOfVendor } });
  });

  afterEach(() => {
    const el = document.getElementById("navbar-actions");
    if (el) document.body.removeChild(el);
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("lists the customer receipts with their party, document and account", async () => {
    const wrapper = await mountRegister();
    const text = wrapper.text();

    expect(paymentService.getPayments).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, per_page: 10 }),
    );
    expect(text).toContain("2026-02-01");
    expect(text).toContain("Acme Ltd");
    // The payments API carries the invoice's id, so its number is resolved from
    // the customer's own documents.
    expect(text).toContain("INV-0003");
    expect(text).toContain("1000 - Cash");
    expect(text).toContain("$120.00");
  });

  it("shows a receipt that settles nothing as unapplied", async () => {
    const wrapper = await mountRegister();

    const row = wrapper.findAll("tbody tr")[1];
    expect(row.find(".chip").text()).toBe("Unapplied");
  });

  it("lists the vendor payments on the other tab", async () => {
    const wrapper = await mountRegister();

    const vendorTab = wrapper
      .findAll('[role="tab"]')
      .find((tab) => tab.text() === "Vendor payments");
    await vendorTab.trigger("click");
    await flushPromises();

    expect(paymentService.getVendorPayments).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, per_page: 10 }),
    );
    const text = wrapper.text();
    expect(text).toContain("Widgets Wholesale");
    expect(text).toContain("BILL-12");
    expect(text).toContain("$75.50");
  });

  it("filters the register to the payments that settle nothing", async () => {
    const wrapper = await mountRegister();

    await wrapper.find('.switch input[type="checkbox"]').setValue(true);
    await flushPromises();

    expect(paymentService.getPayments).toHaveBeenCalledWith(
      expect.objectContaining({ unapplied: true }),
    );
  });

  it("filters by the party and the date range it is given", async () => {
    const wrapper = await mountRegister();

    await wrapper.findAll("select")[0].setValue(10);
    await flushPromises();

    expect(paymentService.getPayments).toHaveBeenCalledWith(
      expect.objectContaining({ customer_id: 10 }),
    );
  });

  it("offers Apply only on a payment that settles nothing", async () => {
    const wrapper = await mountRegister();

    expect(rowActions(wrapper)[0].map((action) => action.label)).toEqual([
      "Edit",
      "Delete",
    ]);
    expect(rowActions(wrapper)[1].map((action) => action.label)).toEqual([
      "Apply",
      "Edit",
      "Delete",
    ]);
  });

  it("applies an unapplied receipt to the invoice picked in the dialog", async () => {
    paymentService.applyPayment.mockResolvedValue({ data: { id: 2 } });

    const wrapper = await mountRegister();
    await runRowAction(wrapper, 1, "Apply");

    // Only the documents that still owe something can take the money.
    const dialog = wrapper.find(".modal-container").text();
    expect(dialog).toContain("INV-0009");
    expect(dialog).not.toContain("INV-0008");

    await applyButtonFor(wrapper, "INV-0009").trigger("click");
    await flushPromises();

    expect(paymentService.applyPayment).toHaveBeenCalledWith(2, 9);
  });

  it("shows the API's refusal when the payment is larger than the document owes", async () => {
    const message =
      "Payment of 300.00 exceeds the 20.00 still outstanding on invoice " +
      "INV-0003.";
    paymentService.applyPayment.mockRejectedValue({
      response: { status: 400, data: { message } },
    });

    const wrapper = await mountRegister();
    await runRowAction(wrapper, 1, "Apply");
    await applyButtonFor(wrapper, "INV-0003").trigger("click");
    await flushPromises();

    expect(wrapper.find(".modal-container [role='alert']").text()).toContain(
      "exceeds the 20.00",
    );
  });

  it("edits the method of a payment without touching its amount", async () => {
    paymentService.updatePayment.mockResolvedValue({ data: { id: 1 } });

    const wrapper = await mountRegister();
    await runRowAction(wrapper, 0, "Edit");

    await wrapper.find(".modal-container select").setValue("Cash");
    await wrapper.find(".modal-container form").trigger("submit");
    await flushPromises();

    expect(paymentService.updatePayment).toHaveBeenCalledWith(1, {
      method: "Cash",
    });
  });

  it("sends the reference with a vendor payment's method", async () => {
    paymentService.updateVendorPayment.mockResolvedValue({ data: { id: 5 } });

    const wrapper = await mountRegister();
    const vendorTab = wrapper
      .findAll('[role="tab"]')
      .find((tab) => tab.text() === "Vendor payments");
    await vendorTab.trigger("click");
    await flushPromises();

    await runRowAction(wrapper, 0, "Edit");
    await wrapper
      .find(".modal-container select")
      .setValue("Bank Transfer");
    await wrapper.find(".modal-container form").trigger("submit");
    await flushPromises();

    expect(paymentService.updateVendorPayment).toHaveBeenCalledWith(5, {
      method: "Bank Transfer",
      reference: "DD-8841",
    });
  });

  it("shows why the API refused to delete a payment in a closed period", async () => {
    const message =
      "The accounting period 2026-01 is closed, so a payment dated 2026-02-01 " +
      "cannot be deleted.";
    paymentService.deletePayment.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = await mountRegister();
    await runRowAction(wrapper, 0, "Delete");

    expect(paymentService.deletePayment).toHaveBeenCalledWith(1);
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "accounting period 2026-01 is closed",
    );

    confirmSpy.mockRestore();
  });
});
