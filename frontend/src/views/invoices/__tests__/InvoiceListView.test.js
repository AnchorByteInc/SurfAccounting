import { mount, flushPromises } from "@vue/test-utils";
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
];

const mountList = async () => {
  const wrapper = mount(InvoiceListView, {
    global: {
      stubs: ["RouterLink", "PaymentModal", "DateInput"],
    },
  });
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

  it("keeps print and delete behind the row's more menu", async () => {
    const wrapper = await mountList();
    const row = wrapper.findAll("tbody tr")[0];

    // The row already opens the invoice, so neither action is in the row itself.
    expect(rowActionTitles(wrapper, "INV-001")).not.toContain("Print");
    expect(rowActionTitles(wrapper, "INV-001")).not.toContain("Delete");

    await row.find('button[title="More Actions"]').trigger("click");

    expect(moreMenuLabels()).toEqual(["Print", "Delete"]);
  });
});
