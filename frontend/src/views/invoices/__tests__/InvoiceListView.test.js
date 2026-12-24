import { mount, flushPromises } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import InvoiceListView from "../InvoiceListView.vue";
import invoiceService from "../../../services/invoiceService";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../../services/invoiceService");

const invoices = [
  {
    id: 1,
    invoice_number: "INV-001",
    status: "draft",
    issue_date: "2026-01-01",
    due_date: "2026-01-31",
    total: "100.00",
    balance: "100.00",
    customer: { name: "Customer A" },
  },
  {
    id: 2,
    invoice_number: "INV-002",
    status: "approved",
    issue_date: "2026-01-02",
    due_date: "2026-02-01",
    total: "200.00",
    balance: "200.00",
    customer: { name: "Customer B" },
  },
  {
    id: 3,
    invoice_number: "INV-003",
    status: "sent",
    issue_date: "2026-01-03",
    due_date: "2026-02-02",
    total: "300.00",
    balance: "300.00",
    customer: { name: "Customer C" },
  },
  {
    id: 4,
    invoice_number: "INV-004",
    status: "paid",
    issue_date: "2026-01-04",
    due_date: "2026-02-03",
    total: "400.00",
    balance: "0.00",
    customer: { name: "Customer D" },
  },
  {
    id: 5,
    invoice_number: "INV-005",
    status: "cancelled",
    issue_date: "2026-01-05",
    due_date: "2026-02-04",
    total: "500.00",
    balance: "0.00",
    customer: { name: "Customer E" },
  },
];

// Wrappers mounted by the current test, unmounted again in `afterEach` so an
// open row menu cannot leak its document listeners into the next test.
let mountedWrappers = [];

// The e-mail dialog is covered by its own test; the list only hands it an
// invoice and takes the result back, so it is stubbed down to its props.
const EmailModalStub = {
  name: "EmailDocumentModal",
  props: ["isOpen", "invoice"],
  emits: ["close", "sent"],
  template: '<div class="email-stub"></div>',
};

const mountList = async () => {
  const wrapper = mount(InvoiceListView, {
    global: {
      // `InvoiceActionButton` reads who is signed in to decide whether it may
      // offer an administrator the credit-limit override (M-16).
      plugins: [createTestingPinia()],
      stubs: {
        RouterLink: true,
        PaymentModal: true,
        DateInput: true,
        EmailDocumentModal: EmailModalStub,
      },
    },
  });
  mountedWrappers.push(wrapper);
  await flushPromises();
  return wrapper;
};

// Action titles rendered in the row of the invoice with the given number.
const rowActionTitles = (wrapper, invoiceNumber) => {
  const row = wrapper
    .findAll("tbody tr")
    .find((tr) => tr.text().includes(invoiceNumber));
  return row.findAll("button").map((button) => button.attributes("title"));
};

// Labels in the row's "more" menu. The menu is teleported to the body, so it is
// read from the document rather than from the row element. The first span of an
// item is its icon, so the label is the text of the remaining span.
const moreMenuLabels = () =>
  Array.from(
    document.body.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).map((item) => item.querySelectorAll("span")[1].textContent.trim());

// Opens the row's "more" menu and returns the labels it offers.
const openRowMenu = async (wrapper, invoiceNumber) => {
  const row = wrapper
    .findAll("tbody tr")
    .find((tr) => tr.text().includes(invoiceNumber));
  await row.find('button[title="More Actions"]').trigger("click");
  return moreMenuLabels();
};

// Runs the entry with the given label out of the open row menu.
const clickMenuItem = async (label) => {
  const item = Array.from(
    document.body.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).find((entry) => entry.textContent.includes(label));
  expect(item).toBeTruthy();
  item.click();
  await flushPromises();
};

describe("InvoiceListView.vue actions", () => {
  beforeEach(() => {
    // Teleport target used by the layout header actions.
    const el = document.createElement("div");
    el.id = "navbar-actions";
    document.body.appendChild(el);

    vi.resetAllMocks();
    invoiceService.getInvoices.mockResolvedValue({
      data: { invoices, pages: 1, current_page: 1 },
    });
  });

  afterEach(() => {
    // Unmounting closes any open row menu and drops its document listeners; a
    // menu left open would answer the next test's clicks with a stale `close()`.
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];

    const el = document.getElementById("navbar-actions");
    if (el) {
      document.body.removeChild(el);
    }
    // Drop any menu left teleported to the body by an open row action menu.
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("offers Approve instead of Pay for a draft invoice", async () => {
    const wrapper = await mountList();

    const titles = rowActionTitles(wrapper, "INV-001");
    expect(titles).toContain("Approve Invoice");
    expect(titles).not.toContain("Record Payment");
  });

  it("offers Send once the invoice is approved", async () => {
    const wrapper = await mountList();

    const titles = rowActionTitles(wrapper, "INV-002");
    expect(titles).toContain("Mark as Sent");
    expect(titles).not.toContain("Record Payment");
  });

  it("offers Pay once the invoice is sent with an outstanding balance", async () => {
    const wrapper = await mountList();

    const titles = rowActionTitles(wrapper, "INV-003");
    expect(titles).toContain("Record Payment");
    expect(titles).not.toContain("Mark as Sent");
  });

  it("offers no lifecycle action for a paid invoice", async () => {
    const wrapper = await mountList();

    const titles = rowActionTitles(wrapper, "INV-004");
    expect(titles).not.toContain("Approve Invoice");
    expect(titles).not.toContain("Mark as Sent");
    expect(titles).not.toContain("Record Payment");
  });

  it("approves a draft and reloads the list", async () => {
    invoiceService.approveInvoice.mockResolvedValue({ data: { id: 1 } });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = await mountList();
    const approveButton = wrapper
      .findAll("tbody tr")[0]
      .findAll("button")
      .find((button) => button.attributes("title") === "Approve Invoice");

    await approveButton.trigger("click");
    await flushPromises();

    expect(invoiceService.approveInvoice).toHaveBeenCalledWith(1);
    // Initial load plus the refresh after approving.
    expect(invoiceService.getInvoices).toHaveBeenCalledTimes(2);
    confirmSpy.mockRestore();
  });

  it("sends an approved invoice and reloads the list", async () => {
    invoiceService.sendInvoice.mockResolvedValue({ data: { id: 2 } });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = await mountList();
    const sendButton = wrapper
      .findAll("tbody tr")[1]
      .findAll("button")
      .find((button) => button.attributes("title") === "Mark as Sent");

    await sendButton.trigger("click");
    await flushPromises();

    expect(invoiceService.sendInvoice).toHaveBeenCalledWith(2);
    expect(invoiceService.getInvoices).toHaveBeenCalledTimes(2);
    confirmSpy.mockRestore();
  });

  it("lists the active invoices by default, hiding paid and cancelled ones", async () => {
    await mountList();

    expect(invoiceService.getInvoices).toHaveBeenCalledWith(
      expect.objectContaining({ status: "draft,approved,sent,overdue" }),
    );
  });

  it("keeps print, PDF and delete behind the row's more menu", async () => {
    const wrapper = await mountList();
    const row = wrapper.findAll("tbody tr")[0];

    // The row already opens the invoice, so none of these is in the row itself.
    expect(rowActionTitles(wrapper, "INV-001")).not.toContain("Print");
    expect(rowActionTitles(wrapper, "INV-001")).not.toContain("Delete");

    await row.find('button[title="More Actions"]').trigger("click");

    expect(moreMenuLabels()).toEqual([
      "Download PDF",
      "E-mail",
      "Print",
      "Delete",
    ]);
  });

  // A posted invoice is frozen and cannot be deleted any more: it is voided,
  // which keeps it and posts a reversing entry (F-02, F-04, F-08).

  it("offers Void, and no Delete, for a posted invoice", async () => {
    const wrapper = await mountList();

    // A posted invoice with something left on it and a due date in the past is
    // overdue, so chasing it belongs in the same menu.
    expect(await openRowMenu(wrapper, "INV-002")).toEqual([
      "Download PDF",
      "E-mail",
      "Print",
      "Remind",
      "Void",
    ]);
  });

  it("offers Void, and no Delete, for a paid invoice", async () => {
    const wrapper = await mountList();

    // Voiding is the only way to take a paid invoice back; a paid invoice has
    // payments the API refuses to void until they are deleted, so the menu
    // keeps offering it and the refusal explains itself.
    expect(await openRowMenu(wrapper, "INV-004")).toEqual([
      "Download PDF",
      "E-mail",
      "Print",
      "Void",
    ]);
  });

  it("offers nothing but the document's own actions for a voided invoice", async () => {
    const wrapper = await mountList();

    // A voided invoice is still a document: its PDF can be downloaded and it can
    // be e-mailed, but there is nothing left to void or delete.
    expect(await openRowMenu(wrapper, "INV-005")).toEqual([
      "Download PDF",
      "E-mail",
      "Print",
    ]);
  });

  it("voids a posted invoice and reloads the list", async () => {
    invoiceService.voidInvoice.mockResolvedValue({ data: { id: 2 } });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = await mountList();
    await openRowMenu(wrapper, "INV-002");
    await clickMenuItem("Void");

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("reversing entry"),
    );
    expect(invoiceService.voidInvoice).toHaveBeenCalledWith(2);
    expect(invoiceService.deleteInvoice).not.toHaveBeenCalled();
    // Initial load plus the refresh after voiding.
    expect(invoiceService.getInvoices).toHaveBeenCalledTimes(2);
    confirmSpy.mockRestore();
  });

  it("shows the API's message when a void is refused", async () => {
    const message =
      "Invoice INV-002 has 1 payment(s) recorded against it. Delete them " +
      "before voiding the invoice, so the cash and the receivable are both " +
      "taken back.";
    invoiceService.voidInvoice.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountList();
    await openRowMenu(wrapper, "INV-002");
    await clickMenuItem("Void");

    expect(alertSpy).toHaveBeenCalledWith(message);
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });

  it("shows the API's message when a delete is refused", async () => {
    const message =
      "Invoice INV-001 is approved, so it cannot be deleted. Void it instead: " +
      "that keeps the document and its ledger entry and posts a reversal.";
    invoiceService.deleteInvoice.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountList();
    await openRowMenu(wrapper, "INV-001");
    await clickMenuItem("Delete");

    expect(alertSpy).toHaveBeenCalledWith(message);
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });

  // M-07: the API renders the PDF and e-mails it, so both are row actions.

  it("downloads the row's PDF under the name the API gives it", async () => {
    const blob = new Blob(["%PDF-1.4"], { type: "application/pdf" });
    invoiceService.getInvoicePdf.mockResolvedValue({
      data: blob,
      headers: {
        "content-disposition": 'inline; filename="INV-002.pdf"',
      },
    });
    URL.createObjectURL = vi.fn(() => "blob:invoice");
    URL.revokeObjectURL = vi.fn();
    let downloadedName = "";
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
      function () {
        downloadedName = this.download;
      },
    );

    const wrapper = await mountList();
    await openRowMenu(wrapper, "INV-002");
    await clickMenuItem("Download PDF");

    expect(invoiceService.getInvoicePdf).toHaveBeenCalledWith(2);
    expect(URL.createObjectURL).toHaveBeenCalledWith(blob);
    expect(downloadedName).toBe("INV-002.pdf");
  });

  it("shows the API's message when a PDF is refused", async () => {
    invoiceService.getInvoicePdf.mockRejectedValue({
      response: {
        status: 403,
        data: new Blob([JSON.stringify({ message: "Invoice not found." })]),
      },
    });
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountList();
    await openRowMenu(wrapper, "INV-001");
    await clickMenuItem("Download PDF");

    expect(alertSpy).toHaveBeenCalledWith("Invoice not found.");
    alertSpy.mockRestore();
  });

  it("opens the e-mail dialog for the row's invoice", async () => {
    const wrapper = await mountList();
    await openRowMenu(wrapper, "INV-003");
    await clickMenuItem("E-mail");

    const dialog = wrapper.findComponent(EmailModalStub);
    expect(dialog.props("isOpen")).toBe(true);
    expect(dialog.props("invoice").invoice_number).toBe("INV-003");
  });

  it("shows the API's message after an e-mail and reloads the list", async () => {
    const message = "Invoice INV-003 was e-mailed to customer-c@example.com.";

    const wrapper = await mountList();
    await openRowMenu(wrapper, "INV-003");
    await clickMenuItem("E-mail");
    wrapper.findComponent(EmailModalStub).vm.$emit("sent", { message });
    await flushPromises();

    expect(wrapper.text()).toContain(message);
    // Initial load plus the refresh after the delivery.
    expect(invoiceService.getInvoices).toHaveBeenCalledTimes(2);
  });
});
