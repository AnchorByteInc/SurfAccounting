import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import StatementView from "../StatementView.vue";
import { reportService } from "../../../services/reportService";
import customerService from "../../../services/customerService";
import vendorService from "../../../services/vendorService";
import { PICKER_PAGE_SIZE } from "../../../utils/pagination";

vi.mock("../../../services/reportService", () => ({
  reportService: {
    getCustomerStatement: vi.fn(),
    getVendorStatement: vi.fn(),
    exportToPDF: vi.fn(),
  },
}));
vi.mock("../../../services/customerService", () => ({
  default: { getCustomers: vi.fn() },
}));
vi.mock("../../../services/vendorService", () => ({
  default: { getVendors: vi.fn() },
}));

const statement = {
  currency: "USD",
  counterparty: { id: 4, name: "Acme Ltd", email: "ap@acme.test" },
  start_date: "2026-01-01",
  end_date: "2026-12-31",
  opening_balance: "0.00",
  lines: [
    {
      date: "2026-02-01",
      description: "Invoice INV-001",
      reference: "INV-001",
      debit: "500.00",
      credit: "0.00",
      balance: "500.00",
    },
    {
      date: "2026-02-10",
      description: "Payment 7",
      reference: "7",
      debit: "0.00",
      credit: "200.00",
      balance: "300.00",
    },
  ],
  total_debit: "500.00",
  total_credit: "200.00",
  closing_balance: "300.00",
};

const mountView = async (props) => {
  const wrapper = mount(StatementView, {
    props,
    global: { stubs: ["NavbarActions", "DateInput"] },
  });
  await flushPromises();
  return wrapper;
};

let target;

beforeEach(() => {
  target = document.createElement("div");
  target.id = "navbar-actions";
  document.body.appendChild(target);

  customerService.getCustomers.mockResolvedValue({
    data: { customers: [{ id: 4, name: "Acme Ltd" }] },
  });
  vendorService.getVendors.mockResolvedValue({
    data: { vendors: [{ id: 9, name: "Supplier Co" }] },
  });
  reportService.getCustomerStatement.mockResolvedValue({ data: statement });
  reportService.getVendorStatement.mockResolvedValue({
    data: { ...statement, counterparty: { id: 9, name: "Supplier Co" } },
  });
});

afterEach(() => {
  target.remove();
  vi.clearAllMocks();
});

describe("StatementView.vue", () => {
  it("asks for the customer statement when the route says customer", async () => {
    const wrapper = await mountView({ kind: "customer" });

    expect(customerService.getCustomers).toHaveBeenCalledWith({
      per_page: PICKER_PAGE_SIZE,
    });
    expect(reportService.getCustomerStatement).toHaveBeenCalledWith({
      customer_id: 4,
      start_date: expect.any(String),
      end_date: expect.any(String),
    });
    expect(reportService.getVendorStatement).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("Customer Statement");
    expect(wrapper.text()).toContain("Acme Ltd");
  });

  it("asks for the vendor statement when the route says vendor", async () => {
    const wrapper = await mountView({ kind: "vendor" });

    expect(vendorService.getVendors).toHaveBeenCalledWith({
      per_page: PICKER_PAGE_SIZE,
    });
    expect(reportService.getVendorStatement).toHaveBeenCalledWith({
      vendor_id: 9,
      start_date: expect.any(String),
      end_date: expect.any(String),
    });
    expect(reportService.getCustomerStatement).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("Vendor Statement");
    expect(wrapper.text()).toContain("Supplier Co");
  });

  it("renders the running balance with the amounts formatted, not concatenated", async () => {
    const wrapper = await mountView({ kind: "customer" });
    const text = wrapper.text();

    expect(text).toContain("Invoice INV-001");
    expect(text).toContain("$500.00");
    expect(text).toContain("$300.00");
    expect(text).toContain("Opening balance");
    expect(text).toContain("Closing balance");
    expect(text).not.toContain("NaN");
  });
});
