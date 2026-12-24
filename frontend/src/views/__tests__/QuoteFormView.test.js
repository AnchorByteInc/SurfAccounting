import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import QuoteFormView from "../quotes/QuoteFormView.vue";
import quoteService from "../../services/quoteService";
import customerService from "../../services/customerService";
import accountService from "../../services/accountService";
import taxService from "../../services/taxService";
import itemService from "../../services/itemService";
import settingsService from "../../services/settingsService";
import { useRoute, useRouter } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn(), replace: vi.fn() })),
  useRoute: vi.fn(() => ({ params: {} })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../services/quoteService");
vi.mock("../../services/customerService");
vi.mock("../../services/accountService");
vi.mock("../../services/taxService");
vi.mock("../../services/itemService");
vi.mock("../../services/settingsService");

// `NavbarActions` keeps the primary action, one labelled secondary action and up to
// two icon-only ones in the bar on a wide screen; everything else folds into the
// overflow menu. The tests below pin the viewport to a desktop width and read the
// bar's actions off the DOM, opening the menu when they need a folded-away step.
const originalMatchMedia = window.matchMedia;

const setDesktopViewport = () => {
  window.matchMedia = vi.fn((query) => ({
    matches: true,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
};

const navbarTitles = () =>
  Array.from(
    document.querySelectorAll("#navbar-actions button, #navbar-actions a"),
  )
    .map((item) => item.getAttribute("title"))
    // The triple-dot trigger is the bar's own furniture, not one of the view's
    // actions, so it is not counted among them.
    .filter((title) => title && title !== "More Actions");

//: The labels of the actions folded into the triple-dot menu, which is teleported
//: to the body and only rendered once it is opened.
const openMoreMenu = async () => {
  const trigger = Array.from(
    document.querySelectorAll("#navbar-actions button"),
  ).find((button) => button.getAttribute("title") === "More Actions");
  trigger.click();
  await flushPromises();
  return Array.from(
    document.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).map((item) => item.querySelector("span:last-child")?.textContent.trim());
};

// A quote the API has already stored, built fresh for every test because the form
// assigns the payload it is given and then edits its lines in place.
const storedQuote = (overrides = {}) => ({
  id: 1,
  quote_number: "QUO-0001",
  customer_id: 1,
  issue_date: "2026-03-04",
  expiry_date: "2026-04-03",
  status: "draft",
  notes: "",
  terms: "",
  currency: "USD",
  base_currency: "USD",
  exchange_rate: null,
  rate_source: "manual",
  rate_date: null,
  subtotal: "100.00",
  tax: "10.00",
  total: "110.00",
  is_expired: false,
  invoice_id: null,
  invoice_number: null,
  lines: [
    {
      id: 9,
      quote_id: 1,
      description: "Consulting",
      quantity: "2.00",
      unit_price: "50.00",
      account_id: 1,
      taxes: [{ id: 1, name: "VAT", rate: "0.1" }],
    },
  ],
  ...overrides,
});

describe("QuoteFormView.vue", () => {
  let wrapper;

  beforeEach(() => {
    ["navbar-actions", "navbar-title"].forEach((id) => {
      if (document.getElementById(id)) return;
      const el = document.createElement("div");
      el.id = id;
      document.body.appendChild(el);
    });

    vi.resetAllMocks();
    setDesktopViewport();

    customerService.getCustomers.mockResolvedValue({
      data: { customers: [{ id: 1, name: "Acme Ltd", currency: "USD" }] },
    });
    accountService.getAccounts.mockResolvedValue({
      data: { accounts: [{ id: 1, code: "4000", name: "Sales" }] },
    });
    taxService.getTaxes.mockResolvedValue({
      data: { taxes: [{ id: 1, name: "VAT", rate: "0.1" }] },
    });
    itemService.getItems.mockResolvedValue({ data: { items: [] } });
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "USD" }] },
    });
  });

  afterEach(() => {
    // Unmount before the teleport targets go: a component still rendering into a
    // removed target patches a node that is no longer there.
    wrapper?.unmount();
    wrapper = null;
    window.matchMedia = originalMatchMedia;
    ["navbar-actions", "navbar-title"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) document.body.removeChild(el);
    });
    document.querySelectorAll('[role="menu"]').forEach((menu) => menu.remove());
  });

  const mountForm = async () => {
    wrapper = mount(QuoteFormView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();
    return wrapper;
  };

  //: Fills the one line of a new quote in, so the payload carries something.
  const fillFirstLine = async (wrapper) => {
    const row = wrapper.findAll("tbody tr")[0];
    const inputs = row.findAll("input");
    await inputs[0].setValue("Consulting");
    await inputs[1].setValue(2);
    await inputs[2].setValue(100);
  };

  it("posts a create payload and then stays on the quote it created", async () => {
    useRoute.mockReturnValue({ params: {} });
    const mockRouter = { push: vi.fn(), replace: vi.fn() };
    useRouter.mockReturnValue(mockRouter);
    quoteService.createQuote.mockResolvedValue({
      data: { id: 1, quote_number: "QUO-0001" },
    });

    const wrapper = await mountForm();
    await wrapper.findAll("select")[0].setValue(1); // Customer
    await flushPromises();
    await fillFirstLine(wrapper);

    const row = wrapper.findAll("tbody tr")[0];
    await row.find('input[type="checkbox"]').setValue(true);

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(quoteService.createQuote).toHaveBeenCalledWith(
      expect.objectContaining({
        customer_id: 1,
        // An expiry date the offer does not name is left to the API's default
        // validity rather than invented here.
        expiry_date: null,
        currency: "USD",
        lines: [
          expect.objectContaining({
            description: "Consulting",
            quantity: 2,
            unit_price: 100,
            account_id: 1,
            item_id: null,
            tax_ids: [1],
          }),
        ],
      }),
    );
    // The quote is not filed away: the screen moves to the stored quote, and the
    // browser's back button still leads to the list rather than an empty form.
    expect(mockRouter.replace).toHaveBeenCalledWith("/quotes/1/edit");
    expect(mockRouter.push).not.toHaveBeenCalledWith("/quotes");
    expect(wrapper.text()).toContain("Quote QUO-0001 was created.");
  });

  it("refuses to save a line that is not filled in", async () => {
    useRoute.mockReturnValue({ params: {} });

    const wrapper = await mountForm();
    await wrapper.findAll("select")[0].setValue(1);
    await flushPromises();

    // The description is missing, which the API would refuse as a line it cannot
    // price.
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(quoteService.createQuote).not.toHaveBeenCalled();
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "Every line needs a description",
    );
  });

  it("shows a field error next to the input the API named", async () => {
    useRoute.mockReturnValue({ params: {} });
    quoteService.createQuote.mockRejectedValue({
      response: {
        status: 400,
        data: { customer_id: ["Customer does not exist"] },
      },
    });

    const wrapper = await mountForm();
    await wrapper.findAll("select")[0].setValue(1);
    await flushPromises();
    await fillFirstLine(wrapper);

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(wrapper.text()).toContain("Customer does not exist");
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "Customer does not exist",
    );
  });

  it("leads a draft with Save and Cancel, both with their word", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    quoteService.getQuote.mockResolvedValue({ data: storedQuote() });

    await mountForm();

    // Save leads the bar, Cancel sits beside it with its label, and the print is an
    // icon of its own; the lifecycle steps wait behind the menu.
    expect(navbarTitles()).toEqual(["Save", "Cancel", "Print"]);
    const labels = await openMoreMenu();
    expect(labels).toContain("Send");
    expect(labels).toContain("Accept");
    expect(labels).toContain("Decline");
    expect(labels).toContain("Cancel Quote");
    expect(labels).toContain("Delete Quote");
  });

  it("is read-only once the quote has left draft", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    quoteService.getQuote.mockResolvedValue({
      data: storedQuote({ status: "sent" }),
    });

    const wrapper = await mountForm();

    expect(quoteService.getQuote).toHaveBeenCalledWith("1");
    expect(wrapper.find("fieldset").attributes()).toHaveProperty("disabled");
    // The API's own reason, said before the user fills in a form that would be
    // refused.
    expect(wrapper.text()).toContain(
      "Quote QUO-0001 cannot be edited because it is sent",
    );
    // Nothing to save, so the next step leads the bar instead, and the steps that
    // are not it wait behind the menu.
    expect(navbarTitles()).toEqual(["Accept", "Print"]);
    const labels = await openMoreMenu();
    expect(labels).toContain("Decline");
    expect(labels).toContain("Cancel Quote");
  });

  it("updates a draft without restating its status or number", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    quoteService.getQuote.mockResolvedValue({ data: storedQuote() });
    quoteService.updateQuote.mockResolvedValue({ data: storedQuote() });

    const wrapper = await mountForm();
    const save = Array.from(
      document.querySelectorAll("#navbar-actions button"),
    ).find((button) => button.getAttribute("title") === "Save");
    save.click();
    await flushPromises();

    const payload = quoteService.updateQuote.mock.calls[0][1];
    expect(quoteService.updateQuote).toHaveBeenCalledWith(
      "1",
      expect.objectContaining({ customer_id: 1, issue_date: "2026-03-04" }),
    );
    // The status belongs to the lifecycle endpoints and the number is assigned
    // once, so neither is sent back.
    expect(payload).not.toHaveProperty("status");
    expect(payload).not.toHaveProperty("quote_number");
    // The taxes loaded as objects are sent back as ids.
    expect(payload.lines[0].tax_ids).toEqual([1]);
  });

  it("converts an accepted quote into the draft invoice it becomes", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    const mockRouter = { push: vi.fn(), replace: vi.fn() };
    useRouter.mockReturnValue(mockRouter);
    quoteService.getQuote.mockResolvedValue({
      data: storedQuote({ status: "accepted" }),
    });
    quoteService.convertQuote.mockResolvedValue({
      data: {
        quote: storedQuote({ status: "converted" }),
        invoice: { id: 12, invoice_number: "INV-0012" },
      },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = await mountForm();
    // Converting is the furthest an accepted quote can go, so it leads the bar.
    const convertButton = Array.from(
      document.querySelectorAll("#navbar-actions button"),
    ).find((button) => button.getAttribute("title") === "Convert to invoice");
    await convertButton.click();
    await flushPromises();

    expect(quoteService.convertQuote).toHaveBeenCalledWith("1");
    expect(mockRouter.push).toHaveBeenCalledWith("/invoices/12/edit");
    confirmSpy.mockRestore();
  });
});
