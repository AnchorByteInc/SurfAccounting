import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import CreditNoteFormView from "../credit_notes/CreditNoteFormView.vue";
import creditNoteService from "../../services/creditNoteService";
import invoiceService from "../../services/invoiceService";
import customerService from "../../services/customerService";
import accountService from "../../services/accountService";
import taxService from "../../services/taxService";
import settingsService from "../../services/settingsService";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { useRouter, useRoute } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  useRoute: vi.fn(() => ({ params: {} })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../services/creditNoteService");
vi.mock("../../services/invoiceService");
vi.mock("../../services/customerService");
vi.mock("../../services/accountService");
vi.mock("../../services/taxService");
vi.mock("../../services/settingsService");

// `NavbarActions` collapses every action but the primary one into the overflow
// menu on phones, so the tests below pin the viewport to a desktop width and
// read the actions straight off the bar.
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
    // actions.
    .filter((title) => title && title !== "More Actions");

const clickNavbarAction = async (title) => {
  const button = Array.from(
    document.querySelectorAll("#navbar-actions button, #navbar-actions a"),
  ).find((candidate) => candidate.getAttribute("title") === title);
  expect(button).toBeTruthy();
  button.click();
  await flushPromises();
};

//: Opens the bar's triple-dot menu and returns the labels it holds.
const openMoreMenu = async () => {
  const trigger = Array.from(
    document.querySelectorAll("#navbar-actions button"),
  ).find((button) => button.getAttribute("title") === "More Actions");
  expect(trigger).toBeTruthy();
  trigger.click();
  await flushPromises();
  return Array.from(
    document.body.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).map((item) => item.querySelector("span:last-child")?.textContent.trim());
};

// A note the API has already stored: a draft that names no invoice, with one
// line on it. Built fresh for every test, because the form assigns the payload it
// is given and then edits its lines in place.
const draftNote = () => ({
  id: 1,
  credit_note_number: "CN-0001",
  customer_id: 1,
  invoice_id: null,
  invoice_number: null,
  issue_date: "2026-03-04",
  status: "draft",
  reason: "Returned goods",
  currency: "USD",
  base_currency: "USD",
  exchange_rate: null,
  rate_source: "manual",
  rate_date: null,
  subtotal: "100.00",
  tax: "0.00",
  total: "100.00",
  balance: "0.00",
  lines: [
    {
      id: 9,
      credit_note_id: 1,
      description: "Widgets",
      quantity: "2.00",
      unit_price: "50.00",
      account_id: 1,
      taxes: [],
    },
  ],
});

//: The same note once it is posted and still unspent: an open credit.
const approvedNote = () => ({
  ...draftNote(),
  status: "approved",
  balance: "100.00",
});

const openInvoices = [
  {
    id: 9,
    invoice_number: "INV-0009",
    issue_date: "2026-02-01",
    balance: "120.00",
    base_currency: "USD",
    status: "approved",
  },
];

describe("CreditNoteFormView.vue", () => {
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
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "USD" }] },
    });
    invoiceService.getInvoices.mockResolvedValue({
      data: { invoices: openInvoices },
    });
  });

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    ["navbar-actions", "navbar-title"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) document.body.removeChild(el);
    });
  });

  const mountForm = async () => {
    const wrapper = mount(CreditNoteFormView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();
    return wrapper;
  };

  //: Fills the one line of a new note in, so the payload carries something.
  const fillFirstLine = async (wrapper) => {
    const row = wrapper.findAll("tbody tr")[0];
    const inputs = row.findAll("input");
    await inputs[0].setValue("Widgets");
    await inputs[1].setValue(2);
    await inputs[2].setValue(50);
  };

  it("posts a create payload with the note's lines", async () => {
    useRoute.mockReturnValue({ params: {} });
    const mockRouter = { push: vi.fn() };
    useRouter.mockReturnValue(mockRouter);
    creditNoteService.createCreditNote.mockResolvedValue({
      data: { id: 1 },
    });

    const wrapper = await mountForm();
    await wrapper.findAll("select")[0].setValue(1); // Customer
    await flushPromises();
    await fillFirstLine(wrapper);

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(creditNoteService.createCreditNote).toHaveBeenCalledWith(
      expect.objectContaining({
        customer_id: 1,
        // Naming no invoice is an open credit, which is the default.
        invoice_id: null,
        issue_date: expect.any(String),
        lines: [
          expect.objectContaining({
            description: "Widgets",
            quantity: 2,
            unit_price: 50,
            account_id: 1,
            tax_ids: [],
          }),
        ],
      }),
    );
    expect(mockRouter.push).toHaveBeenCalledWith("/credit-notes");
  });

  it("reloads the customer's invoices when the customer changes", async () => {
    useRoute.mockReturnValue({ params: {} });

    const wrapper = await mountForm();
    await wrapper.findAll("select")[0].setValue(1);
    await flushPromises();

    // The customer's documents come from the shared lookup, which asks for all
    // of them: a payment register needs the number of a settled invoice too, and
    // the note narrows the list to the posted ones itself.
    expect(invoiceService.getInvoices).toHaveBeenCalledWith({
      customer_id: 1,
      per_page: PICKER_PAGE_SIZE,
    });
    // The invoice the note corrects is chosen from the customer's own documents.
    expect(wrapper.findAll("select")[1].text()).toContain("INV-0009");
  });

  it("shows a field error next to the input the API named", async () => {
    useRoute.mockReturnValue({ params: {} });
    creditNoteService.createCreditNote.mockRejectedValue({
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

  it("is read-only when the note has been posted", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    creditNoteService.getCreditNote.mockResolvedValue({ data: approvedNote() });

    const wrapper = await mountForm();

    expect(creditNoteService.getCreditNote).toHaveBeenCalledWith("1");
    expect(wrapper.find("fieldset").attributes()).toHaveProperty("disabled");
    expect(wrapper.text()).toContain("can no longer be edited");
    // Nothing to save: the API refuses a rewrite, so the bar offers the print and
    // folds the void away.
    expect(navbarTitles()).not.toContain("Save");
    expect(navbarTitles()).toEqual(["Print"]);
    expect(await openMoreMenu()).toContain("Void Credit Note");
  });

  it("applies an open credit to the invoice picked in its own panel", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    creditNoteService.getCreditNote.mockResolvedValue({ data: approvedNote() });
    creditNoteService.applyCreditNote.mockResolvedValue({
      data: approvedNote(),
    });

    const wrapper = await mountForm();

    await wrapper.find("#credit_note_apply_invoice").setValue(9);
    const applyButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "Apply Credit");
    await applyButton.trigger("click");
    await flushPromises();

    expect(creditNoteService.applyCreditNote).toHaveBeenCalledWith("1", 9);
  });

  it("updates a draft's header without restating its status or number", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    creditNoteService.getCreditNote.mockResolvedValue({ data: draftNote() });
    creditNoteService.updateCreditNote.mockResolvedValue({ data: draftNote() });

    await mountForm();
    await clickNavbarAction("Save");

    const payload = creditNoteService.updateCreditNote.mock.calls[0][1];
    expect(creditNoteService.updateCreditNote).toHaveBeenCalledWith(
      "1",
      expect.objectContaining({ customer_id: 1, issue_date: "2026-03-04" }),
    );
    // The status is owned by /post, /apply and /void, and the number is assigned
    // once, so neither is sent back.
    expect(payload).not.toHaveProperty("status");
    expect(payload).not.toHaveProperty("credit_note_number");
  });

  it("adds a line of an existing draft through the line service", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    creditNoteService.getCreditNote.mockResolvedValue({ data: draftNote() });
    creditNoteService.createCreditNoteLine.mockResolvedValue({
      data: { id: 12 },
    });

    const wrapper = await mountForm();

    const addButton = wrapper
      .findAll("button")
      .find((button) => button.text().includes("Add Line Item"));
    await addButton.trigger("click");

    const newRow = wrapper.findAll("tbody tr")[1];
    await newRow.findAll("input")[0].setValue("Freight");
    await newRow.findAll("input")[0].trigger("change");
    await flushPromises();

    expect(creditNoteService.createCreditNoteLine).toHaveBeenCalledWith(
      expect.objectContaining({
        credit_note_id: 1,
        description: "Freight",
        account_id: 1,
      }),
    );
  });

  it("removes a line of an existing draft through the line service", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    creditNoteService.getCreditNote.mockResolvedValue({
      data: {
        ...draftNote(),
        // Two lines, because the last one cannot be removed: a note with no lines
        // corrects nothing.
        lines: [
          ...draftNote().lines,
          {
            id: 10,
            credit_note_id: 1,
            description: "Freight",
            quantity: "1.00",
            unit_price: "20.00",
            account_id: 1,
            taxes: [],
          },
        ],
      },
    });
    creditNoteService.deleteCreditNoteLine.mockResolvedValue({ data: {} });

    const wrapper = await mountForm();
    const removeButton = wrapper.find('button[title="Remove"]');
    await removeButton.trigger("click");
    await flushPromises();

    expect(creditNoteService.deleteCreditNoteLine).toHaveBeenCalledWith(9);
    expect(wrapper.findAll("tbody tr")).toHaveLength(1);
  });
});
