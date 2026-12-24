import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import QuoteListView from "../quotes/QuoteListView.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import quoteService from "../../services/quoteService";
import { useRouter } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    props: ["to"],
    template: '<a :href="to"><slot /></a>',
  },
}));

vi.mock("../../services/quoteService");

//: One quote per state the lifecycle allows: a draft, one the customer holds, one
//: they accepted, one that ran out of time and one that became an invoice.
const quotes = [
  {
    id: 1,
    quote_number: "QUO-0001",
    customer: { id: 10, name: "Acme Ltd" },
    issue_date: "2026-03-01",
    expiry_date: "2026-03-31",
    status: "draft",
    total: "100.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "100.00",
    is_expired: false,
    invoice_id: null,
    invoice_number: null,
  },
  {
    id: 2,
    quote_number: "QUO-0002",
    customer: { id: 10, name: "Acme Ltd" },
    issue_date: "2026-03-02",
    expiry_date: "2026-04-01",
    status: "sent",
    total: "250.00",
    currency: "EUR",
    base_currency: "USD",
    currency_total: "230.00",
    is_expired: false,
    invoice_id: null,
    invoice_number: null,
  },
  {
    id: 3,
    quote_number: "QUO-0003",
    customer: { id: 11, name: "Globex" },
    issue_date: "2026-03-03",
    expiry_date: "2026-04-02",
    status: "accepted",
    total: "75.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "75.00",
    is_expired: false,
    invoice_id: null,
    invoice_number: null,
  },
  {
    id: 4,
    quote_number: "QUO-0004",
    customer: { id: 11, name: "Globex" },
    issue_date: "2026-01-03",
    expiry_date: "2026-02-02",
    status: "sent",
    total: "40.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "40.00",
    is_expired: true,
    invoice_id: null,
    invoice_number: null,
  },
  {
    id: 5,
    quote_number: "QUO-0005",
    customer: { id: 10, name: "Acme Ltd" },
    issue_date: "2026-03-05",
    expiry_date: "2026-04-04",
    status: "converted",
    total: "500.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "500.00",
    is_expired: false,
    invoice_id: 12,
    invoice_number: "INV-0012",
  },
];

const push = vi.fn();

const mountList = async (rows = quotes) => {
  quoteService.getQuotes.mockResolvedValue({
    data: {
      quotes: rows,
      total: rows.length,
      pages: 1,
      current_page: 1,
      per_page: 10,
    },
  });
  const wrapper = mount(QuoteListView, {
    global: { stubs: ["RouterLink", "DateInput"] },
  });
  await flushPromises();
  return wrapper;
};

// The action list of each row, in the order the rows are rendered.
const rowActions = (wrapper) =>
  wrapper.findAllComponents(RowActionsMenu).map((menu) => menu.props("items"));

const actionLabels = (wrapper, rowIndex) =>
  rowActions(wrapper)[rowIndex].map((action) => action.label);

const runRowAction = async (wrapper, rowIndex, label) => {
  const action = rowActions(wrapper)[rowIndex].find(
    (entry) => entry.label === label,
  );
  expect(action).toBeTruthy();
  action.onClick();
  await flushPromises();
};

describe("QuoteListView.vue", () => {
  beforeEach(() => {
    // Teleport target used by the layout header actions.
    if (!document.getElementById("navbar-actions")) {
      const el = document.createElement("div");
      el.id = "navbar-actions";
      document.body.appendChild(el);
    }

    vi.resetAllMocks();
    useRouter.mockReturnValue({ push });
    URL.createObjectURL = vi.fn(() => "blob:quote");
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    const el = document.getElementById("navbar-actions");
    if (el) document.body.removeChild(el);
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("lists the API's quotes with their customer, dates and total", async () => {
    const wrapper = await mountList();
    const text = wrapper.text();

    expect(quoteService.getQuotes).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, per_page: 10 }),
    );
    expect(text).toContain("QUO-0001");
    expect(text).toContain("Acme Ltd");
    expect(text).toContain("2026-03-31");
    expect(text).toContain("$100.00");
    // A foreign quote shows what it would post, with the offered amount under it.
    expect(text).toContain("€230.00");
  });

  it("asks the API for the quotes still in play by default", async () => {
    await mountList();

    // A converted, declined, expired or cancelled quote is finished business.
    expect(quoteService.getQuotes).toHaveBeenCalledWith(
      expect.objectContaining({ status: "draft,sent,accepted" }),
    );
  });

  it("passes the search box and the chosen status to the API", async () => {
    const wrapper = await mountList();

    await wrapper.find('input[type="search"]').setValue("Globex");
    await flushPromises();
    expect(quoteService.getQuotes).toHaveBeenLastCalledWith(
      expect.objectContaining({ q: "Globex", page: 1 }),
    );

    await wrapper.find("select").setValue("accepted");
    await flushPromises();
    expect(quoteService.getQuotes).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: "accepted" }),
    );
  });

  it("marks an offer whose validity has run out", async () => {
    const wrapper = await mountList();

    expect(wrapper.text()).toContain("Expired");
  });

  it("links a converted quote to the invoice it became", async () => {
    const wrapper = await mountList();

    const link = wrapper
      .findAll("a")
      .find((anchor) => anchor.text() === "INV-0012");
    expect(link.attributes("href")).toBe("/invoices/12/edit");
  });

  it("opens the quote when its row is clicked", async () => {
    const wrapper = await mountList();

    await wrapper.findAll("tbody tr")[0].trigger("click");

    expect(push).toHaveBeenCalledWith("/quotes/1/edit");
  });

  it("offers the actions each status allows", async () => {
    const wrapper = await mountList();

    // A draft never left the office: it can be edited, sent, decided on and
    // deleted, and the PDF or the printed page is always available.
    expect(actionLabels(wrapper, 0)).toEqual([
      "Download PDF",
      "Print",
      "Edit",
      "Send",
      "Accept",
      "Decline",
      "Cancel Quote",
      "Delete",
    ]);
    // A sent quote is the record of what was offered: no edit, no send.
    expect(actionLabels(wrapper, 1)).toEqual([
      "Download PDF",
      "Print",
      "Accept",
      "Decline",
      "Cancel Quote",
    ]);
    // An accepted quote is the one that becomes an invoice.
    expect(actionLabels(wrapper, 2)).toEqual([
      "Download PDF",
      "Print",
      "Cancel Quote",
      "Convert to invoice",
    ]);
    // A converted quote has nothing left to do; its invoice is the document.
    expect(actionLabels(wrapper, 4)).toEqual(["Download PDF", "Print"]);
  });

  it("sends a draft quote after confirming it, and reloads the list", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    quoteService.sendQuote.mockResolvedValue({ data: { id: 1 } });

    const wrapper = await mountList();
    await runRowAction(wrapper, 0, "Send");

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("QUO-0001"),
    );
    expect(quoteService.sendQuote).toHaveBeenCalledWith(1);
    // Initial load plus the refresh after the step.
    expect(quoteService.getQuotes).toHaveBeenCalledTimes(2);
    confirmSpy.mockRestore();
  });

  it("converts an accepted quote into the invoice it becomes", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    quoteService.convertQuote.mockResolvedValue({
      data: {
        quote: { ...quotes[2], status: "converted", invoice_id: 12 },
        invoice: { id: 12, invoice_number: "INV-0012" },
      },
    });

    const wrapper = await mountList();
    await runRowAction(wrapper, 2, "Convert to invoice");

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("draft invoice"),
    );
    expect(quoteService.convertQuote).toHaveBeenCalledWith(3);
    // The invoice is where the work continues, so the screen goes there and says
    // which invoice the quote became.
    expect(push).toHaveBeenCalledWith("/invoices/12/edit");
    expect(wrapper.text()).toContain("INV-0012");
    confirmSpy.mockRestore();
  });

  it("shows the API's refusal when a step is not allowed", async () => {
    const message =
      "Quote QUO-0002 is sent, so it cannot be sent. Only a draft quote can be " +
      "sent: a quote is sent once, and what the customer was sent is the record.";
    quoteService.acceptQuote.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountList();
    await runRowAction(wrapper, 1, "Accept");

    expect(alertSpy).toHaveBeenCalledWith(message);
    confirmSpy.mockRestore();
    alertSpy.mockRestore();
  });

  it("explains what a quote is for when there are none", async () => {
    const wrapper = await mountList([]);

    expect(wrapper.text()).toContain("No quotes yet");
    expect(wrapper.text()).toContain(
      "An accepted quote becomes a draft invoice",
    );
    const link = wrapper
      .findAll("a")
      .find((anchor) => anchor.text() === "Write a quote");
    expect(link.attributes("href")).toBe("/quotes/new");
  });
});
