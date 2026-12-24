import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import DocumentPrintView from "../DocumentPrintView.vue";
import invoiceService from "../../../services/invoiceService";
import quoteService from "../../../services/quoteService";
import billService from "../../../services/billService";
import settingsService from "../../../services/settingsService";

vi.mock("vue-router", () => ({
  useRoute: vi.fn(() => ({ params: { id: "1" } })),
  useRouter: vi.fn(() => ({ back: vi.fn() })),
}));

vi.mock("../../../services/invoiceService");
vi.mock("../../../services/quoteService");
vi.mock("../../../services/billService");
vi.mock("../../../services/settingsService");

// The dialog itself is covered by `EmailDocumentModal.test.js`; here only the
// hand-over matters, so it is stubbed down to its props.
const EmailModalStub = {
  name: "EmailDocumentModal",
  props: ["isOpen", "invoice"],
  emits: ["close", "sent"],
  template: '<div class="email-stub"></div>',
};

const button = (wrapper, label) =>
  wrapper
    .findAll("button")
    .find((candidate) => candidate.text().includes(label));

const baseDocument = {
  id: 1,
  invoice_number: "INV-0001",
  issue_date: "2026-01-01",
  due_date: "2026-01-31",
  status: "sent",
  subtotal: "100.00",
  tax: "10.00",
  total: "110.00",
  balance: "110.00",
  tax_breakdown: [],
  customer: { name: "Test Customer" },
  lines: [
    {
      id: 1,
      description: "Consulting",
      quantity: "1.00",
      unit_price: "100.00",
      line_total: "100.00",
    },
  ],
};

const mountPrint = async (kind = "invoice", overrides = {}) => {
  invoiceService.getInvoice.mockResolvedValue({
    data: { ...baseDocument, ...overrides },
  });
  const wrapper = mount(DocumentPrintView, {
    props: { kind },
    global: { stubs: { EmailDocumentModal: EmailModalStub } },
  });
  await flushPromises();
  return wrapper;
};

describe("DocumentPrintView.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [] },
    });
  });

  it("renders the document notes when they are filled out", async () => {
    invoiceService.getInvoice.mockResolvedValue({
      data: { ...baseDocument, notes: "Thanks for your business!\nNet 30." },
    });

    const wrapper = mount(DocumentPrintView, { props: { kind: "invoice" } });
    await flushPromises();

    expect(wrapper.text()).toContain("Notes:");
    expect(wrapper.text()).toContain("Thanks for your business!");
    expect(wrapper.text()).toContain("Net 30.");
  });

  it("hides the notes block when the notes are empty or whitespace", async () => {
    invoiceService.getInvoice.mockResolvedValue({
      data: { ...baseDocument, notes: "   " },
    });

    const wrapper = mount(DocumentPrintView, { props: { kind: "invoice" } });
    await flushPromises();

    expect(wrapper.text()).not.toContain("Notes:");
  });

  it("prints a foreign invoice entirely in the customer's currency", async () => {
    // 100.00 EUR plus 10 % tax, posted at 1.25: the ledger's figures are
    // 137.50 total and 137.50 outstanding. The customer was billed 110.00, so
    // the document must not show dollars anywhere.
    invoiceService.getInvoice.mockResolvedValue({
      data: {
        ...baseDocument,
        currency: "EUR",
        base_currency: "USD",
        exchange_rate: "1.2500000000",
        subtotal: "125.00",
        tax: "12.50",
        total: "137.50",
        balance: "137.50",
        currency_subtotal: "100.00",
        currency_tax: "10.00",
        currency_total: "110.00",
        tax_breakdown: [{ id: 1, name: "VAT", amount: "12.50" }],
        currency_tax_breakdown: [{ id: 1, name: "VAT", amount: "10.00" }],
      },
    });

    const wrapper = mount(DocumentPrintView, { props: { kind: "invoice" } });
    await flushPromises();

    const text = wrapper.text();
    expect(text).toContain("€100.00");
    expect(text).toContain("€110.00");
    // Nothing on the customer's document is stated in the ledger's currency.
    expect(text).not.toContain("$");
    expect(text).not.toContain("125.00");
    expect(text).not.toContain("137.50");
  });

  // M-07: the API renders the PDF and can e-mail it, so the screen offers both
  // next to the browser's own print dialog.

  it("offers Print, Download PDF and E-mail on an invoice", async () => {
    const wrapper = await mountPrint();

    expect(button(wrapper, "Print")).toBeTruthy();
    expect(button(wrapper, "Download PDF")).toBeTruthy();
    expect(button(wrapper, "E-mail")).toBeTruthy();
  });

  it("saves the API's PDF under the name the API gives it", async () => {
    const blob = new Blob(["%PDF-1.4"], { type: "application/pdf" });
    invoiceService.getInvoicePdf.mockResolvedValue({
      data: blob,
      headers: {
        "content-disposition": 'inline; filename="INV-0001.pdf"',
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

    const wrapper = await mountPrint();
    await button(wrapper, "Download PDF").trigger("click");
    await flushPromises();

    expect(invoiceService.getInvoicePdf).toHaveBeenCalledWith(1);
    expect(URL.createObjectURL).toHaveBeenCalledWith(blob);
    expect(downloadedName).toBe("INV-0001.pdf");
    expect(wrapper.text()).toContain("Downloaded INV-0001.pdf.");
  });

  it("falls back to the document number when the header names no file", async () => {
    invoiceService.getInvoicePdf.mockResolvedValue({
      data: new Blob(["%PDF-1.4"]),
      headers: {},
    });
    URL.createObjectURL = vi.fn(() => "blob:invoice");
    URL.revokeObjectURL = vi.fn();
    let downloadedName = "";
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
      function () {
        downloadedName = this.download;
      },
    );

    const wrapper = await mountPrint();
    await button(wrapper, "Download PDF").trigger("click");
    await flushPromises();

    expect(downloadedName).toBe("INV-0001.pdf");
  });

  it("reports why a PDF could not be downloaded", async () => {
    invoiceService.getInvoicePdf.mockRejectedValue({
      response: {
        status: 404,
        data: new Blob([JSON.stringify({ message: "Invoice not found." })]),
      },
    });

    const wrapper = await mountPrint();
    await button(wrapper, "Download PDF").trigger("click");
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "Invoice not found.",
    );
  });

  it("opens the e-mail dialog for the invoice it is showing", async () => {
    const wrapper = await mountPrint();

    await button(wrapper, "E-mail").trigger("click");

    const dialog = wrapper.findComponent(EmailModalStub);
    expect(dialog.props("isOpen")).toBe(true);
    expect(dialog.props("invoice").invoice_number).toBe("INV-0001");
  });

  it("shows the API's message after an e-mail and reloads the invoice", async () => {
    const message = "Invoice INV-0001 was e-mailed to buyer@example.com.";
    const wrapper = await mountPrint();
    expect(invoiceService.getInvoice).toHaveBeenCalledTimes(1);

    wrapper.findComponent(EmailModalStub).vm.$emit("sent", { message });
    await flushPromises();

    expect(wrapper.text()).toContain(message);
    // The delivery is what advanced an approved invoice to `sent`.
    expect(invoiceService.getInvoice).toHaveBeenCalledTimes(2);
  });

  // ---- The other documents share the same screen --------------------------

  it("prints a quote from its own endpoint, with its own heading and dates", async () => {
    quoteService.getQuote.mockResolvedValue({
      data: {
        id: 7,
        quote_number: "QUO-0007",
        issue_date: "2026-03-04",
        expiry_date: "2026-04-03",
        status: "sent",
        currency: "USD",
        currency_total: "110.00",
        total: "110.00",
        notes: "Included: delivery.",
        terms: "Valid for 30 days.",
        customer: { name: "Acme Ltd" },
        lines: [
          {
            id: 9,
            description: "Consulting",
            quantity: "2.00",
            unit_price: "55.00",
            line_total: "110.00",
          },
        ],
      },
    });

    const wrapper = mount(DocumentPrintView, { props: { kind: "quote" } });
    await flushPromises();

    expect(quoteService.getQuote).toHaveBeenCalledWith("1");
    const text = wrapper.text();
    expect(text).toContain("QUO-0007");
    expect(text).toContain("Prepared For");
    expect(text).toContain("Acme Ltd");
    expect(text).toContain("Valid until 2026-04-03");
    expect(text).toContain("Valid for 30 days.");
    // A quote is not e-mailed from this screen, so no button offers it.
    expect(button(wrapper, "E-mail")).toBeUndefined();
  });

  it("prints a bill's lines at their unit cost", async () => {
    billService.getBill.mockResolvedValue({
      data: {
        id: 3,
        bill_number: "BILL-0003",
        issue_date: "2026-02-01",
        due_date: "2026-03-01",
        status: "approved",
        currency: "USD",
        currency_total: "40.00",
        total: "40.00",
        balance: "40.00",
        vendor: { name: "Paper Co", email: "accounts@paper.example" },
        lines: [
          {
            id: 4,
            description: "Paper",
            quantity: "2.00",
            unit_cost: "20.00",
            line_total: "40.00",
          },
        ],
      },
    });

    const wrapper = mount(DocumentPrintView, { props: { kind: "bill" } });
    await flushPromises();

    const text = wrapper.text();
    expect(text).toContain("BILL-0003");
    expect(text).toContain("From:");
    expect(text).toContain("Paper Co");
    expect(text).toContain("$20.00");
    expect(text).toContain("Balance Due:");
  });
});
