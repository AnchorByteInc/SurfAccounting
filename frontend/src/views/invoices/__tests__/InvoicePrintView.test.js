import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import InvoicePrintView from "../InvoicePrintView.vue";
import invoiceService from "../../../services/invoiceService";
import settingsService from "../../../services/settingsService";

vi.mock("vue-router", () => ({
  useRoute: vi.fn(() => ({ params: { id: "1" } })),
}));

vi.mock("../../../services/invoiceService");
vi.mock("../../../services/settingsService");

describe("InvoicePrintView.vue", () => {
  const baseInvoice = {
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

  beforeEach(() => {
    vi.resetAllMocks();
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [] },
    });
  });

  it("renders the invoice notes when they are filled out", async () => {
    invoiceService.getInvoice.mockResolvedValue({
      data: { ...baseInvoice, notes: "Thanks for your business!\nNet 30." },
    });

    const wrapper = mount(InvoicePrintView);
    await flushPromises();

    expect(wrapper.text()).toContain("Notes:");
    expect(wrapper.text()).toContain("Thanks for your business!");
    expect(wrapper.text()).toContain("Net 30.");
  });

  it("hides the notes block when the notes are empty or whitespace", async () => {
    invoiceService.getInvoice.mockResolvedValue({
      data: { ...baseInvoice, notes: "   " },
    });

    const wrapper = mount(InvoicePrintView);
    await flushPromises();

    expect(wrapper.text()).not.toContain("Notes:");
  });

  it("prints a foreign invoice entirely in the customer's currency", async () => {
    // 100.00 EUR plus 10 % tax, posted at 1.25: the ledger's figures are
    // 137.50 total and 137.50 outstanding. The customer was billed 110.00, so
    // the document must not show dollars anywhere.
    invoiceService.getInvoice.mockResolvedValue({
      data: {
        ...baseInvoice,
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

    const wrapper = mount(InvoicePrintView);
    await flushPromises();

    const text = wrapper.text();
    expect(text).toContain("€100.00");
    expect(text).toContain("€110.00");
    expect(text).toContain("€110.00");
    // Nothing on the customer's document is stated in the ledger's currency.
    expect(text).not.toContain("$");
    expect(text).not.toContain("125.00");
    expect(text).not.toContain("137.50");
  });
});
