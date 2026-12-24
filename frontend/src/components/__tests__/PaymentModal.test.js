import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import PaymentModal from "../PaymentModal.vue";
import paymentService from "../../services/paymentService";
import accountService from "../../services/accountService";
import customerService from "../../services/customerService";
import invoiceService from "../../services/invoiceService";
import settingsService from "../../services/settingsService";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";

vi.mock("../../services/paymentService");
vi.mock("../../services/accountService");
vi.mock("../../services/customerService");
vi.mock("../../services/invoiceService");
vi.mock("../../services/settingsService");

describe("PaymentModal.vue", () => {
  const mockInvoice = {
    id: 1,
    invoice_number: "INV-001",
    balance: 500.5,
    customer_id: 10,
  };

  //: The same invoice, issued in euros and posted at 1.085 to a USD ledger.
  const mockForeignInvoice = {
    id: 2,
    invoice_number: "INV-002",
    currency: "EUR",
    base_currency: "USD",
    currency_total: "460.00",
    exchange_rate: "1.0850",
    balance: 500.5,
    customer_id: 10,
  };

  const mockAccounts = [
    { id: 1, code: "1000", name: "Cash" },
    { id: 2, code: "1001", name: "Bank" },
  ];

  //: The customer's posted invoices that still owe something, as the dialog lists
  //: them in its unapplied mode.
  const openInvoices = [
    {
      id: 7,
      invoice_number: "INV-0003",
      issue_date: "2026-01-20",
      balance: "120.00",
      base_currency: "USD",
      currency: "USD",
      status: "approved",
    },
  ];

  beforeEach(() => {
    vi.resetAllMocks();
    accountService.getAccounts.mockResolvedValue({
      data: { accounts: mockAccounts },
    });
    customerService.getCustomers.mockResolvedValue({
      data: { customers: [{ id: 10, name: "Acme Ltd" }] },
    });
    invoiceService.getInvoices.mockResolvedValue({
      data: { invoices: openInvoices },
    });
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "USD" }] },
    });
  });

  it("should not render when isOpen is false", () => {
    const wrapper = mount(PaymentModal, {
      props: {
        isOpen: false,
        invoice: mockInvoice,
      },
    });
    expect(wrapper.find(".modal-backdrop").exists()).toBe(false);
  });

  it("should render and pre-fill data when isOpen is true", async () => {
    const wrapper = mount(PaymentModal, {
      props: {
        isOpen: true,
        invoice: mockInvoice,
      },
    });

    expect(wrapper.find(".modal-backdrop").exists()).toBe(true);
    expect(wrapper.find("h2").text()).toContain("INV-001");

    const amountInput = wrapper.find('input[type="number"]');
    expect(amountInput.element.value).toBe("500.5");
  });

  it("should emit close when cancel is clicked", async () => {
    const wrapper = mount(PaymentModal, {
      props: {
        isOpen: true,
        invoice: mockInvoice,
      },
    });

    await wrapper.find('button[type="button"]').trigger("click");
    expect(wrapper.emitted()).toHaveProperty("close");
  });

  it("should submit payment and emit saved/close", async () => {
    paymentService.createPayment.mockResolvedValue({ data: { id: 1 } });

    const wrapper = mount(PaymentModal, {
      props: {
        isOpen: true,
        invoice: mockInvoice,
      },
    });

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(paymentService.createPayment).toHaveBeenCalledWith(
      expect.objectContaining({
        invoice_id: 1,
        amount: 500.5,
        customer_id: 10,
      }),
    );
    expect(wrapper.emitted()).toHaveProperty("saved");
    expect(wrapper.emitted()).toHaveProperty("close");
  });

  it("shows why the API refused the payment", async () => {
    paymentService.createPayment.mockRejectedValue({
      response: {
        status: 400,
        data: {
          message:
            "Payment of 500.00 exceeds the 100.00 still outstanding on invoice INV-001.",
        },
      },
    });

    const wrapper = mount(PaymentModal, {
      props: {
        isOpen: true,
        invoice: mockInvoice,
      },
    });

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const alert = wrapper.find('[role="alert"]');
    expect(alert.exists()).toBe(true);
    expect(alert.text()).toContain("exceeds the 100.00");
    expect(wrapper.emitted()).not.toHaveProperty("saved");
  });

  // The realised exchange difference on a receipt. A foreign invoice is cleared
  // at the rate it was posted at and settled at whatever the bank converted it
  // at; the two amounts are what lets the difference be booked.

  const settlementInput = (wrapper) =>
    wrapper.find("#payment_settlement_amount");

  it("asks for the amount received on a foreign invoice, defaulting to the amount", async () => {
    const wrapper = mount(PaymentModal, {
      props: { isOpen: true, invoice: mockForeignInvoice },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("Amount received (USD)");
    expect(settlementInput(wrapper).element.value).toBe("500.5");
    // Equal amounts mean the receipt settled at the posted rate: no difference.
    expect(wrapper.text()).not.toContain("Exchange gain");
    expect(wrapper.text()).not.toContain("Exchange loss");
  });

  it("sends the amount received when the user changed it", async () => {
    paymentService.createPayment.mockResolvedValue({ data: { id: 1 } });

    const wrapper = mount(PaymentModal, {
      props: { isOpen: true, invoice: mockForeignInvoice },
    });
    await flushPromises();

    await settlementInput(wrapper).setValue(510);
    await flushPromises();
    expect(wrapper.text()).toContain("Exchange gain");
    expect(wrapper.text()).toContain("$9.50");

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = paymentService.createPayment.mock.calls[0][0];
    expect(payload.settlement_amount).toBe(510);
    expect(payload.amount).toBe(500.5);
  });

  it("shows a loss when less arrived than the payment clears", async () => {
    const wrapper = mount(PaymentModal, {
      props: { isOpen: true, invoice: mockForeignInvoice },
    });
    await flushPromises();

    await settlementInput(wrapper).setValue(495.25);
    await flushPromises();

    expect(wrapper.text()).toContain("Exchange loss");
    expect(wrapper.text()).toContain("$5.25");
  });

  it("sends no settlement amount when the receipt arrived at the posted rate", async () => {
    paymentService.createPayment.mockResolvedValue({ data: { id: 1 } });

    const wrapper = mount(PaymentModal, {
      props: { isOpen: true, invoice: mockForeignInvoice },
    });
    await flushPromises();

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    // `null`, not the amount: the API then books no realised difference at all.
    expect(
      paymentService.createPayment.mock.calls[0][0].settlement_amount,
    ).toBe(null);
  });

  it("offers no amount received on an invoice in the ledger's currency", async () => {
    paymentService.createPayment.mockResolvedValue({ data: { id: 1 } });

    const wrapper = mount(PaymentModal, {
      props: {
        isOpen: true,
        invoice: { ...mockInvoice, currency: "USD", base_currency: "USD" },
      },
    });
    await flushPromises();

    expect(settlementInput(wrapper).exists()).toBe(false);

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(
      paymentService.createPayment.mock.calls[0][0].settlement_amount,
    ).toBe(null);
  });

  // Opened without an invoice the dialog records money that settles nothing yet
  // — a deposit or a prepayment (M-05).

  it("records a receipt that settles no invoice when it is opened without one", async () => {
    paymentService.createPayment.mockResolvedValue({ data: { id: 3 } });

    const wrapper = mount(PaymentModal, { props: { isOpen: true } });
    await flushPromises();

    expect(wrapper.find("h2").text()).toBe("Record Receipt");

    await wrapper.find("#payment_customer").setValue(10);
    await flushPromises();
    await wrapper.find("#payment_amount").setValue(250);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(paymentService.createPayment).toHaveBeenCalledWith(
      expect.objectContaining({
        customer_id: 10,
        // No invoice: the money is a credit the customer holds.
        invoice_id: null,
        amount: 250,
      }),
    );
    expect(wrapper.emitted()).toHaveProperty("saved");
  });

  it("offers the customer's open invoices and settles the one that is picked", async () => {
    paymentService.createPayment.mockResolvedValue({ data: { id: 3 } });

    const wrapper = mount(PaymentModal, { props: { isOpen: true } });
    await flushPromises();

    await wrapper.find("#payment_customer").setValue(10);
    await flushPromises();

    // Only a posted invoice that still owes something can take the receipt; the
    // shared lookup fetches the customer's documents and narrows them.
    expect(invoiceService.getInvoices).toHaveBeenCalledWith({
      customer_id: 10,
      per_page: PICKER_PAGE_SIZE,
    });
    expect(wrapper.find("#payment_invoice").text()).toContain("INV-0003");

    await wrapper.find("#payment_invoice").setValue(7);
    await wrapper.find("#payment_amount").setValue(120);
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(paymentService.createPayment.mock.calls[0][0].invoice_id).toBe(7);
  });

  it("shows the ledger's currency when no invoice names one", async () => {
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "EUR" }] },
    });

    const wrapper = mount(PaymentModal, { props: { isOpen: true } });
    await flushPromises();

    expect(wrapper.text()).toContain("Amount (EUR)");
  });

  it("keeps the invoice it was opened for, with no customer to choose", async () => {
    paymentService.createPayment.mockResolvedValue({ data: { id: 1 } });

    const wrapper = mount(PaymentModal, {
      props: { isOpen: true, invoice: mockInvoice },
    });
    await flushPromises();

    // The invoice already names the customer, so there is nothing to pick.
    expect(wrapper.find("#payment_customer").exists()).toBe(false);
    expect(wrapper.find("#payment_invoice").exists()).toBe(false);

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(paymentService.createPayment).toHaveBeenCalledWith(
      expect.objectContaining({ invoice_id: 1, customer_id: 10 }),
    );
  });
});
