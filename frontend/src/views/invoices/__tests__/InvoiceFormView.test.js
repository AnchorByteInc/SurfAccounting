import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import InvoiceFormView from "../InvoiceFormView.vue";
import invoiceService from "../../../services/invoiceService";
import customerService from "../../../services/customerService";
import accountService from "../../../services/accountService";
import taxService from "../../../services/taxService";
import itemService from "../../../services/itemService";
import { useRouter, useRoute } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({
    push: vi.fn(),
  })),
  useRoute: vi.fn(() => ({
    params: {},
  })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../../services/invoiceService");
vi.mock("../../../services/customerService");
vi.mock("../../../services/accountService");
vi.mock("../../../services/taxService");
vi.mock("../../../services/itemService");

describe("InvoiceFormView.vue", () => {
  const mockCustomers = [
    { id: 1, name: "Customer A" },
    { id: 2, name: "Customer B" },
  ];
  const mockAccounts = [
    { id: 1, code: "4000", name: "Sales" },
    { id: 2, code: "4001", name: "Other Revenue" },
  ];
  const mockTaxes = [{ id: 1, name: "VAT", rate: "0.1" }];
  const mockItems = [
    {
      id: 1,
      name: "Test Item",
      price: "100",
      income_account_id: 1,
      sales_taxes: [{ id: 1 }],
    },
    {
      id: 2,
      name: "Untaxed Item",
      price: "50",
      income_account_id: 1,
      sales_taxes: [],
    },
  ];

  beforeEach(() => {
    // Create the teleport targets used by the layout header
    ["navbar-actions", "navbar-title"].forEach((id) => {
      const el = document.createElement("div");
      el.id = id;
      document.body.appendChild(el);
    });

    vi.resetAllMocks();
    customerService.getCustomers.mockResolvedValue({
      data: { customers: mockCustomers },
    });
    accountService.getAccounts.mockResolvedValue({
      data: { accounts: mockAccounts },
    });
    taxService.getTaxes.mockResolvedValue({
      data: { taxes: mockTaxes },
    });
    itemService.getItems.mockResolvedValue({
      data: { items: mockItems },
    });
  });

  afterEach(() => {
    ["navbar-actions", "navbar-title"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        document.body.removeChild(el);
      }
    });
  });

  it("shows the status pill next to the page title, not in the invoice header", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    invoiceService.getInvoice.mockResolvedValue({
      data: {
        id: 1,
        invoice_number: "INV-0001",
        status: "sent",
        issue_date: "2026-01-01",
        due_date: "2026-01-31",
        lines: [],
      },
    });

    const wrapper = mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    const titleSlot = document.getElementById("navbar-title");
    expect(titleSlot.textContent.trim()).toBe("sent");
    expect(titleSlot.querySelector(".badge").className).toContain(
      "badge-primary",
    );

    // The invoice header card no longer carries a status field of its own.
    expect(wrapper.text()).not.toContain("Status");
  });

  it("should render the form with initial values", async () => {
    const wrapper = mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    expect(wrapper.find("h3").text()).toBe("Invoice Lines");
    expect(wrapper.find("select").exists()).toBe(true);
    // Initially has 1 line
    expect(wrapper.findAll("tbody tr").length).toBe(1);
  });

  it("should calculate totals correctly", async () => {
    const wrapper = mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    const qtyInput = wrapper.find('input[type="number"]');
    const priceInput = wrapper.findAll('input[type="number"]')[1];

    await qtyInput.setValue(2);
    await priceInput.setValue(100);

    // Select an item that has tax
    const itemSelect = wrapper.find("table select");
    await itemSelect.setValue(1);
    await flushPromises();

    // Check totals in the UI
    const subtotalText = wrapper.text();
    expect(subtotalText).toContain("200.00");
    expect(subtotalText).toContain("20.00");
    expect(subtotalText).toContain("220.00");
  });

  it("should add and remove lines", async () => {
    const wrapper = mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    // Add a line
    const addButton = wrapper
      .findAll("button")
      .find((b) => b.text().includes("Add Line Item"));
    await addButton.trigger("click");
    expect(wrapper.findAll("tbody tr").length).toBe(2);

    // Remove a line
    const removeButton = wrapper.find('button[title="Remove"]');
    await removeButton.trigger("click");
    expect(wrapper.findAll("tbody tr").length).toBe(1);
  });

  it("should submit the form correctly", async () => {
    const mockRouter = { push: vi.fn() };
    useRouter.mockReturnValue(mockRouter);
    invoiceService.createInvoice.mockResolvedValue({ data: { id: 123 } });

    const wrapper = mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    // Fill the form
    await wrapper.find("select").setValue(1); // Customer
    await wrapper.findAll("input")[0].setValue("INV-2026-001"); // Invoice Number

    // Selection of item
    const itemSelect = wrapper.findAll("table select")[0];
    await itemSelect.setValue(1);
    await flushPromises();

    // Submit
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(invoiceService.createInvoice).toHaveBeenCalled();
    expect(mockRouter.push).toHaveBeenCalledWith("/invoices");
  });

  it("submits an empty tax selection when a line's inherited tax is unticked", async () => {
    useRouter.mockReturnValue({ push: vi.fn() });
    invoiceService.createInvoice.mockResolvedValue({ data: { id: 123 } });

    const wrapper = mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    // Selecting a taxed item pre-selects its sales tax on the line.
    await wrapper.find("select").setValue(1); // Customer
    await wrapper.findAll("table select")[0].setValue(1); // Item with sales tax
    await flushPromises();

    const taxCheckbox = wrapper.find('tbody input[type="checkbox"]');
    expect(taxCheckbox.element.checked).toBe(true);

    // Unticking it must be sent as an explicit empty selection, not omitted.
    await taxCheckbox.setValue(false);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = invoiceService.createInvoice.mock.calls[0][0];
    expect(payload.lines[0].tax_ids).toEqual([]);
  });

  it("sends the notes textarea value with the invoice payload", async () => {
    useRouter.mockReturnValue({ push: vi.fn() });
    invoiceService.createInvoice.mockResolvedValue({ data: { id: 123 } });

    const wrapper = mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    const notesField = wrapper.find("textarea");
    expect(notesField.exists()).toBe(true);
    await notesField.setValue("Thanks for your business!");

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = invoiceService.createInvoice.mock.calls[0][0];
    expect(payload.notes).toBe("Thanks for your business!");
  });

  it("drops inherited taxes when switching to an item without sales taxes", async () => {
    useRouter.mockReturnValue({ push: vi.fn() });
    invoiceService.createInvoice.mockResolvedValue({ data: { id: 123 } });

    const wrapper = mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    const itemSelect = wrapper.findAll("table select")[0];
    await itemSelect.setValue(1); // Taxed item
    await flushPromises();
    expect(wrapper.find('tbody input[type="checkbox"]').element.checked).toBe(
      true,
    );

    await itemSelect.setValue(2); // Item without sales taxes
    await flushPromises();

    expect(wrapper.find('tbody input[type="checkbox"]').element.checked).toBe(
      false,
    );

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = invoiceService.createInvoice.mock.calls[0][0];
    expect(payload.lines[0].tax_ids).toEqual([]);
  });

  it("allows submitting an invoice whose lines are all zero-priced", async () => {
    useRouter.mockReturnValue({ push: vi.fn() });
    invoiceService.createInvoice.mockResolvedValue({ data: { id: 123 } });
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    // A documentation invoice: a description with no charge attached.
    await wrapper.find("select").setValue(1); // Customer
    await wrapper.findAll('input[type="number"]')[1].setValue(0); // Unit price

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(alertSpy).not.toHaveBeenCalled();
    expect(invoiceService.createInvoice).toHaveBeenCalled();
    alertSpy.mockRestore();
  });

  it("settles a zero-value invoice without posting to the ledger", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    invoiceService.getInvoice.mockResolvedValue({
      data: {
        id: 1,
        invoice_number: "INV-0001",
        status: "draft",
        issue_date: "2026-01-01",
        due_date: "2026-01-31",
        total: "0.00",
        lines: [
          {
            id: 1,
            description: "Warranty replacement",
            quantity: 1,
            unit_price: 0,
            line_total: 0,
            account_id: 1,
            taxes: [],
          },
        ],
      },
    });
    invoiceService.approveInvoice.mockResolvedValue({ data: { id: 1 } });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    expect(wrapper.text()).toContain(
      "Nothing to bill: approve it for documentation only",
    );

    const approveButton = Array.from(
      document.querySelectorAll("#navbar-actions button"),
    ).find((button) => button.getAttribute("title") === "Approve Invoice");
    expect(approveButton).toBeTruthy();
    approveButton.click();
    await flushPromises();

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("documentation only"),
    );
    expect(invoiceService.approveInvoice).toHaveBeenCalledWith(1);
    confirmSpy.mockRestore();
  });

  it("offers Mark as Paid once a posted invoice has nothing outstanding", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    invoiceService.getInvoice.mockResolvedValue({
      data: {
        id: 1,
        invoice_number: "INV-0001",
        status: "sent",
        issue_date: "2026-01-01",
        due_date: "2026-01-31",
        total: "0.00",
        balance: "0.00",
        lines: [
          {
            id: 1,
            description: "Warranty replacement",
            quantity: 1,
            unit_price: 0,
            line_total: 0,
            account_id: 1,
            taxes: [],
          },
        ],
      },
    });
    invoiceService.markInvoicePaid.mockResolvedValue({ data: { id: 1 } });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    const actionButtons = () =>
      Array.from(document.querySelectorAll("#navbar-actions button"));
    const titles = () => actionButtons().map((b) => b.getAttribute("title"));

    // Nothing is owed, so the user completes the invoice instead of paying it.
    expect(titles()).toContain("Mark as Paid (nothing outstanding)");
    expect(titles()).not.toContain("Record Payment");

    const markPaidButton = actionButtons().find(
      (button) =>
        button.getAttribute("title") === "Mark as Paid (nothing outstanding)",
    );
    markPaidButton.click();
    await flushPromises();

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("Nothing is outstanding"),
    );
    expect(invoiceService.markInvoicePaid).toHaveBeenCalledWith(1);
    confirmSpy.mockRestore();
  });

  it("offers Pay instead of Mark as Paid while a balance is outstanding", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    invoiceService.getInvoice.mockResolvedValue({
      data: {
        id: 1,
        invoice_number: "INV-0001",
        status: "sent",
        issue_date: "2026-01-01",
        due_date: "2026-01-31",
        total: "100.00",
        balance: "100.00",
        lines: [
          {
            id: 1,
            description: "Consulting",
            quantity: 1,
            unit_price: 100,
            line_total: 100,
            account_id: 1,
            taxes: [],
          },
        ],
      },
    });

    mount(InvoiceFormView, {
      global: {
        stubs: ["RouterLink", "PaymentModal"],
      },
    });
    await flushPromises();

    const titles = Array.from(
      document.querySelectorAll("#navbar-actions button"),
    ).map((button) => button.getAttribute("title"));
    expect(titles).toContain("Record Payment");
    expect(titles).not.toContain("Mark as Paid (nothing outstanding)");
  });
});
