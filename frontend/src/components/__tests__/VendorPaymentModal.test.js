import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import VendorPaymentModal from "../VendorPaymentModal.vue";
import billService from "../../services/billService";
import accountService from "../../services/accountService";

vi.mock("../../services/billService");
vi.mock("../../services/accountService");

describe("VendorPaymentModal.vue", () => {
  const foreignBill = {
    id: 7,
    bill_number: "BILL-007",
    vendor_id: 3,
    currency: "EUR",
    base_currency: "USD",
    currency_total: "1000.00",
    exchange_rate: "1.0700000000",
    balance: "1070.00",
  };

  const domesticBill = {
    id: 8,
    bill_number: "BILL-008",
    vendor_id: 3,
    currency: "USD",
    base_currency: "USD",
    currency_total: "500.00",
    exchange_rate: "1.0000000000",
    balance: "500.00",
  };

  beforeEach(() => {
    vi.resetAllMocks();
    accountService.getAccounts.mockResolvedValue({
      data: { accounts: [{ id: 4, code: "2300", name: "Credit Card" }] },
    });
    billService.createVendorPayment.mockResolvedValue({ data: {} });
  });

  const open = async (bill) => {
    // The dialog is mounted closed and opened by the parent, which is what fills
    // the amounts in.
    const wrapper = mount(VendorPaymentModal, {
      props: { isOpen: false, bill },
    });
    await wrapper.setProps({ isOpen: true });
    await flushPromises();
    return wrapper;
  };

  it("shows the amount the statement settled on a foreign bill", async () => {
    const wrapper = await open(foreignBill);

    const numbers = wrapper.findAll('input[type="number"]');
    expect(numbers).toHaveLength(2);
    // Both amounts start at the outstanding balance, so nothing is booked as an
    // exchange difference until the statement says otherwise.
    expect(numbers[0].element.value).toBe("1070.00");
    expect(numbers[1].element.value).toBe("1070.00");
    expect(wrapper.text()).toContain("Amount Charged to the Account (USD)");
  });

  it("explains the exchange difference before it is posted", async () => {
    const wrapper = await open(foreignBill);

    const settlement = wrapper.findAll('input[type="number"]')[1];
    await settlement.setValue(1085);

    expect(wrapper.text()).toContain("Exchange loss");
    expect(wrapper.text()).toContain("$15.00");
  });

  it("sends both amounts so the difference can be booked", async () => {
    const wrapper = await open(foreignBill);

    await wrapper.findAll('input[type="number"]')[1].setValue(1085);
    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(billService.createVendorPayment).toHaveBeenCalledWith(
      expect.objectContaining({
        amount: "1070.00",
        settlement_amount: 1085,
        bill_id: 7,
        vendor_id: 3,
      }),
    );
  });

  it("asks for one amount when the bill is in the ledger's currency", async () => {
    const wrapper = await open(domesticBill);

    expect(wrapper.findAll('input[type="number"]')).toHaveLength(1);

    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(billService.createVendorPayment).toHaveBeenCalledWith(
      expect.objectContaining({ settlement_amount: null }),
    );
  });

  it("shows why the API refused the payment", async () => {
    billService.createVendorPayment.mockRejectedValue({
      response: {
        status: 400,
        data: { message: "Bill must be approved before payment." },
      },
    });
    const wrapper = await open(domesticBill);

    await wrapper.find("form").trigger("submit");
    await flushPromises();

    const alert = wrapper.find('[role="alert"]');
    expect(alert.exists()).toBe(true);
    expect(alert.text()).toContain("Bill must be approved before payment.");
    expect(wrapper.emitted()).not.toHaveProperty("saved");
  });
});
