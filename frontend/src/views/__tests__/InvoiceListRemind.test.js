import { mount, flushPromises } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import InvoiceListView from "../invoices/InvoiceListView.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import invoiceService from "../../services/invoiceService";
import dunningService from "../../services/dunningService";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../services/invoiceService");
vi.mock("../../services/dunningService");

//: An invoice that is past its due date with something left on it — which is what
//: "overdue" means to the API — and one that is not.
const invoices = [
  {
    id: 7,
    invoice_number: "INV-0007",
    status: "sent",
    issue_date: "2026-01-01",
    due_date: "2026-02-01",
    total: "120.00",
    balance: "120.00",
    customer: { name: "Acme Ltd" },
  },
  {
    id: 8,
    invoice_number: "INV-0008",
    status: "paid",
    issue_date: "2026-01-02",
    due_date: "2026-02-02",
    total: "40.00",
    balance: "0.00",
    customer: { name: "Globex" },
  },
];

let wrapper;

const mountList = async () => {
  invoiceService.getInvoices.mockResolvedValue({
    data: { invoices, pages: 1, current_page: 1 },
  });
  wrapper = mount(InvoiceListView, {
    global: {
      // The row's lifecycle button reads who is signed in (M-16).
      plugins: [createTestingPinia()],
      stubs: ["RouterLink", "DateInput", "PaymentModal", "EmailDocumentModal"],
    },
  });
  await flushPromises();
  return wrapper;
};

const rowActions = (index) =>
  wrapper.findAllComponents(RowActionsMenu)[index].props("items");

const runRowAction = async (index, label) => {
  const action = rowActions(index).find((entry) => entry.label === label);
  expect(action).toBeTruthy();
  await action.onClick();
  await flushPromises();
};

describe("InvoiceListView.vue reminders", () => {
  beforeEach(() => {
    if (!document.getElementById("navbar-actions")) {
      const el = document.createElement("div");
      el.id = "navbar-actions";
      document.body.appendChild(el);
    }

    vi.resetAllMocks();
  });

  afterEach(() => {
    if (wrapper) wrapper.unmount();
    wrapper = null;

    const el = document.getElementById("navbar-actions");
    if (el) document.body.removeChild(el);
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("offers Remind for an overdue invoice, and only for one", async () => {
    await mountList();

    expect(rowActions(0).map((action) => action.label)).toContain("Remind");
    // A paid invoice owes nothing, so there is nothing to chase.
    expect(rowActions(1).map((action) => action.label)).not.toContain("Remind");
  });

  it("sends the reminder and shows the API's answer", async () => {
    const message =
      "Reminder 1 for invoice INV-0007 was e-mailed to billing@acme.example.";
    dunningService.sendReminder.mockResolvedValue({
      data: { message, delivered: true },
    });

    await mountList();
    await runRowAction(0, "Remind");

    expect(dunningService.sendReminder).toHaveBeenCalledWith(7);
    expect(wrapper.text()).toContain(message);
    // The reminder may have been the last one allowed, so the list is reloaded.
    expect(invoiceService.getInvoices).toHaveBeenCalledTimes(2);
  });

  it("surfaces the API's refusal, which names the date the next letter is possible", async () => {
    const refusal =
      "The last reminder for invoice INV-0007 was sent on 2026-03-05; the next one becomes possible on 2026-03-12.";
    dunningService.sendReminder.mockRejectedValue({
      response: { status: 400, data: { message: refusal } },
    });

    await mountList();
    await runRowAction(0, "Remind");

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "becomes possible on 2026-03-12",
    );
  });
});
