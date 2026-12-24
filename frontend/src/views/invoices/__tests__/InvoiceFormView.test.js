import { mount, flushPromises } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import InvoiceFormView from "../InvoiceFormView.vue";
import invoiceService from "../../../services/invoiceService";
import customerService from "../../../services/customerService";
import accountService from "../../../services/accountService";
import taxService from "../../../services/taxService";
import itemService from "../../../services/itemService";
import settingsService from "../../../services/settingsService";
import attachmentService from "../../../services/attachmentService";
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
vi.mock("../../../services/settingsService");
vi.mock("../../../services/attachmentService");

// `NavbarActions` collapses every action but the primary one into the overflow
// menu on phones, so the tests below pin the viewport to a desktop width and
// read the actions straight off the bar.
const originalMatchMedia = window.matchMedia;

const setDesktopViewport = () => {
  window.matchMedia = vi.fn((query) => ({
    matches: true,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
};

// Titles of the actions in the navbar bar. The triple-dot trigger is the bar's
// own furniture rather than one of the view's actions, so it is left out; a
// "Print" action is a link to the document's printable page, so anchors count too.
const navbarTitles = () =>
  Array.from(
    document.querySelectorAll("#navbar-actions button, #navbar-actions a"),
  )
    .map((item) => item.getAttribute("title"))
    .filter((title) => title && title !== "More Actions");

const clickNavbarAction = async (title) => {
  const button = Array.from(
    document.querySelectorAll("#navbar-actions button, #navbar-actions a"),
  ).find((candidate) => candidate.getAttribute("title") === title);
  expect(button).toBeTruthy();
  button.click();
  await flushPromises();
};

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

//: Runs the entry with the given label out of the open menu.
const clickMenuItem = async (label) => {
  const item = Array.from(
    document.body.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).find((entry) => entry.textContent.includes(label));
  expect(item).toBeTruthy();
  item.click();
  await flushPromises();
};

describe("InvoiceFormView.vue", () => {
  //: Every wrapper the current test mounted, unmounted again before its teleport
  //: targets are removed.
  let mountedWrappers = [];

  const mountView = (options) => {
    const wrapper = mount(InvoiceFormView, options);
    mountedWrappers.push(wrapper);
    return wrapper;
  };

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
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "USD" }] },
    });
    // The attachment panel on a saved invoice lists what the API holds; there is
    // nothing filed in these tests.
    attachmentService.getAttachments.mockResolvedValue({
      data: { attachments: [], total: 0 },
    });
  });

  afterEach(() => {
    // Unmount before the teleport targets go: a component still rendering into a
    // removed target patches a node that is no longer there.
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];
    window.matchMedia = originalMatchMedia;
    ["navbar-actions", "navbar-title"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        document.body.removeChild(el);
      }
    });
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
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

    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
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
    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();

    expect(wrapper.find("h3").text()).toBe("Invoice Lines");
    expect(wrapper.find("select").exists()).toBe(true);
    // Initially has 1 line
    expect(wrapper.findAll("tbody tr").length).toBe(1);
  });

  it("should calculate totals correctly", async () => {
    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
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
    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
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

    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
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

    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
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

    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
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

    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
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

    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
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

    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();

    expect(wrapper.text()).toContain(
      "Nothing to bill: approve it for documentation only",
    );

    // The approval waits behind the overflow menu: Save is what the bar is for
    // while the draft is being edited.
    expect(await openMoreMenu()).toContain("Approve");
    await clickMenuItem("Approve");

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

    mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();

    const actionButtons = () =>
      Array.from(
        document.querySelectorAll("#navbar-actions button, #navbar-actions a"),
      );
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

    mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();

    const titles = Array.from(
      document.querySelectorAll("#navbar-actions button, #navbar-actions a"),
    ).map((button) => button.getAttribute("title"));
    expect(titles).toContain("Record Payment");
    expect(titles).not.toContain("Mark as Paid (nothing outstanding)");
  });

  // The API owns the lifecycle: a status is set by /post, /send, /mark-paid and
  // /void, a posted invoice is frozen, and only a draft can be deleted. These
  // tests pin the form to that contract.

  const invoiceWith = (overrides = {}) => ({
    id: 1,
    invoice_number: "INV-0001",
    status: "draft",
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
    ...overrides,
  });

  const mountEdit = async (invoiceData) => {
    useRoute.mockReturnValue({ params: { id: String(invoiceData.id) } });
    invoiceService.getInvoice.mockResolvedValue({ data: invoiceData });
    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();
    return wrapper;
  };

  it("offers Save and Cancel, and folds Delete away, while the invoice is a draft", async () => {
    setDesktopViewport();
    const wrapper = await mountEdit(invoiceWith());

    // Save leads the bar with its word, Cancel sits beside it, and the print is an
    // icon of its own.
    expect(navbarTitles()).toEqual(["Save", "Cancel", "Print"]);
    // Approving and deleting the draft are real choices, but not the one this
    // screen is for while it is being edited.
    const folded = await openMoreMenu();
    expect(folded).toContain("Approve");
    expect(folded).toContain("Delete Invoice");
    expect(folded).not.toContain("Void Invoice");

    // A draft is the one status whose amounts are not in the ledger yet, so it
    // is the only one the form may still edit.
    expect(wrapper.find("fieldset").element.disabled).toBe(false);
    expect(wrapper.text()).not.toContain("can no longer be edited");
  });

  it("leads a posted invoice with its next step and folds Void away", async () => {
    setDesktopViewport();
    const wrapper = await mountEdit(invoiceWith({ status: "approved" }));

    // Sending is what an approved invoice is waiting for, so it leads the bar.
    expect(navbarTitles()).toEqual(["Mark as Sent", "Print"]);
    const folded = await openMoreMenu();
    expect(folded).toContain("Void Invoice");
    expect(folded).not.toContain("Delete Invoice");

    // The form is read-only: the API refuses a rewrite of a posted invoice.
    expect(wrapper.find("fieldset").element.disabled).toBe(true);
    expect(wrapper.text()).toContain("can no longer be edited");
  });

  it("voids a posted invoice instead of rewriting its status", async () => {
    setDesktopViewport();
    invoiceService.voidInvoice.mockResolvedValue({
      data: invoiceWith({ status: "cancelled" }),
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    await mountEdit(invoiceWith({ status: "approved" }));
    await openMoreMenu();
    await clickMenuItem("Void Invoice");

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("reversing entry"),
    );
    expect(invoiceService.voidInvoice).toHaveBeenCalledWith("1");
    // The status is owned by the lifecycle endpoints; a PUT carrying it is
    // refused, so the form must never send one.
    expect(invoiceService.updateInvoice).not.toHaveBeenCalled();
    confirmSpy.mockRestore();
  });

  it("shows the API's message when a void is refused", async () => {
    setDesktopViewport();
    const message =
      "Invoice INV-0001 has 1 payment(s) recorded against it. Delete them " +
      "before voiding the invoice, so the cash and the receivable are both " +
      "taken back.";
    invoiceService.voidInvoice.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountEdit(invoiceWith({ status: "approved" }));
    await openMoreMenu();
    await clickMenuItem("Void Invoice");

    // The refusal is shown in the banner at the top of the form, not thrown at the
    // reader as a browser dialog.
    expect(wrapper.find('[role="alert"]').text()).toContain(message);
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });

  it("shows the API's message when a delete is refused", async () => {
    setDesktopViewport();
    const message =
      "Invoice INV-0001 is sent, so it cannot be deleted. Void it instead: " +
      "that keeps the document and its ledger entry and posts a reversal.";
    invoiceService.deleteInvoice.mockRejectedValue({
      response: { status: 400, data: { msg: message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountEdit(invoiceWith());
    await openMoreMenu();
    await clickMenuItem("Delete Invoice");

    expect(wrapper.find('[role="alert"]').text()).toContain(message);
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });

  // Currency support, and the per-line rounding that keeps the preview equal to
  // what the API posts.

  const rateInput = (wrapper) =>
    wrapper.find('input[placeholder="e.g. 1.0700"]');

  it("takes its currency from the customer and asks for a rate when it is foreign", async () => {
    customerService.getCustomers.mockResolvedValue({
      data: {
        customers: [
          { id: 1, name: "Euro Co", currency: "EUR" },
          { id: 2, name: "Local Co", currency: null },
        ],
      },
    });
    invoiceService.createInvoice.mockResolvedValue({ data: { id: 1 } });

    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();

    // A customer in the ledger's own currency keeps the invoice there, with no
    // rate to enter.
    await wrapper.find("select").setValue(2);
    await flushPromises();
    expect(wrapper.findAll("select")[1].element.value).toBe("USD");
    expect(rateInput(wrapper).exists()).toBe(false);

    // A customer billed in euros makes the invoice a foreign one.
    await wrapper.find("select").setValue(1);
    await flushPromises();
    expect(wrapper.findAll("select")[1].element.value).toBe("EUR");
    expect(wrapper.text()).toContain("Exchange Rate (EUR → USD)");
    expect(wrapper.text()).toContain("In USD");

    await rateInput(wrapper).setValue(1.085);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = invoiceService.createInvoice.mock.calls[0][0];
    expect(payload.currency).toBe("EUR");
    expect(payload.exchange_rate).toBe(1.085);
    // Blank means "the API dates the rate on the issue date".
    expect(payload.rate_date).toBeNull();
  });

  it("sends no rate on an invoice in the ledger's own currency", async () => {
    invoiceService.createInvoice.mockResolvedValue({ data: { id: 1 } });

    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();

    await wrapper.find("select").setValue(1);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = invoiceService.createInvoice.mock.calls[0][0];
    expect(payload.currency).toBe("USD");
    expect(payload.exchange_rate).toBeNull();
  });

  it("rounds each line to the invoice currency before taxing and summing it", async () => {
    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();

    // Yen has no minor unit: the cents of a line have to go before the tax is
    // computed, which is what the API posts.
    await wrapper.findAll("select")[1].setValue("JPY");
    await flushPromises();

    const row = () => wrapper.findAll("tbody tr")[0];
    const numbers = row().findAll('input[type="number"]');
    await numbers[0].setValue(1); // Quantity
    await numbers[1].setValue(100.6); // Unit price
    await row().find('input[type="checkbox"]').setValue(true); // VAT at 10 %
    await flushPromises();

    const text = wrapper.text();
    expect(text).toContain("¥101"); // the line total, rounded to whole yen
    expect(text).toContain("¥10"); // 10 % of the rounded line, not of 100.6
    expect(text).toContain("¥111");
  });

  it("shows the posted total in the ledger's currency once a rate is known", async () => {
    customerService.getCustomers.mockResolvedValue({
      data: { customers: [{ id: 1, name: "Euro Co", currency: "EUR" }] },
    });

    const wrapper = mountView({
      global: {
        stubs: ["RouterLink", "PaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();

    await wrapper.find("select").setValue(1); // Customer billed in euros
    const numbers = wrapper
      .findAll("tbody tr")[0]
      .findAll('input[type="number"]');
    await numbers[0].setValue(1); // Quantity
    await numbers[1].setValue(100); // Unit price
    await flushPromises();

    // A foreign draft may be saved before its rate is known, but the figure the
    // ledger will carry is only knowable once one is entered.
    expect(wrapper.text()).toContain("In USD");
    expect(wrapper.text()).toContain(
      "Enter an exchange rate to see the posted amount",
    );

    await rateInput(wrapper).setValue(1.5);
    await flushPromises();

    expect(wrapper.text()).toContain("$150.00");
    expect(wrapper.text()).not.toContain(
      "Enter an exchange rate to see the posted amount",
    );
  });
});
