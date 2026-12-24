import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import CreditNoteListView from "../credit_notes/CreditNoteListView.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import creditNoteService from "../../services/creditNoteService";
import invoiceService from "../../services/invoiceService";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { useRouter } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    props: ["to"],
    template: '<a :href="to"><slot /></a>',
  },
}));

vi.mock("../../services/creditNoteService");
vi.mock("../../services/invoiceService");

//: One note per state the lifecycle allows: a draft, an open credit, one that
//: has been spent on an invoice, and a voided one.
const creditNotes = [
  {
    id: 1,
    credit_note_number: "CN-0001",
    customer_id: 10,
    customer: { id: 10, name: "Acme Ltd" },
    invoice_id: 7,
    invoice_number: "INV-0003",
    issue_date: "2026-03-04",
    status: "draft",
    total: "110.00",
    balance: "0.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "110.00",
  },
  {
    id: 2,
    credit_note_number: "CN-0002",
    customer_id: 10,
    customer: { id: 10, name: "Acme Ltd" },
    invoice_id: null,
    invoice_number: null,
    issue_date: "2026-03-05",
    status: "approved",
    total: "50.00",
    balance: "50.00",
    currency: "EUR",
    base_currency: "USD",
    currency_total: "46.00",
  },
  {
    id: 3,
    credit_note_number: "CN-0003",
    customer_id: 11,
    customer: { id: 11, name: "Globex" },
    invoice_id: 8,
    invoice_number: "INV-0004",
    issue_date: "2026-03-06",
    status: "applied",
    total: "20.00",
    balance: "0.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "20.00",
  },
  {
    id: 4,
    credit_note_number: "CN-0004",
    customer_id: 11,
    customer: { id: 11, name: "Globex" },
    invoice_id: null,
    invoice_number: null,
    issue_date: "2026-03-07",
    status: "cancelled",
    total: "30.00",
    balance: "0.00",
    currency: "USD",
    base_currency: "USD",
    currency_total: "30.00",
  },
];

const push = vi.fn();

const mountList = async (notes = creditNotes) => {
  creditNoteService.getCreditNotes.mockResolvedValue({
    data: {
      credit_notes: notes,
      total: notes.length,
      pages: 1,
      current_page: 1,
      per_page: 10,
    },
  });
  const wrapper = mount(CreditNoteListView, {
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

describe("CreditNoteListView.vue", () => {
  beforeEach(() => {
    // Teleport target used by the layout header actions.
    if (!document.getElementById("navbar-actions")) {
      const el = document.createElement("div");
      el.id = "navbar-actions";
      document.body.appendChild(el);
    }

    vi.resetAllMocks();
    useRouter.mockReturnValue({ push });
    URL.createObjectURL = vi.fn(() => "blob:credit-note");
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    const el = document.getElementById("navbar-actions");
    if (el) document.body.removeChild(el);
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("lists the API's credit notes with the customer and the invoice they correct", async () => {
    const wrapper = await mountList();
    const text = wrapper.text();

    expect(creditNoteService.getCreditNotes).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, per_page: 10 }),
    );
    expect(text).toContain("CN-0001");
    expect(text).toContain("Acme Ltd");
    expect(text).toContain("INV-0003");
    // A note that names no invoice is an open credit, not a missing document.
    expect(text).toContain("Open credit");
    // The total is posted in the ledger's currency, with the document's own
    // amount underneath when the two differ.
    expect(text).toContain("$110.00");
    expect(text).toContain("€46.00");
  });

  it("lists the notes that still say something about the ledger by default", async () => {
    await mountList();

    // A voided note is finished business, so "Active" leaves it out.
    expect(creditNoteService.getCreditNotes).toHaveBeenCalledWith(
      expect.objectContaining({ status: "draft,approved,applied" }),
    );
  });

  it("opens the note when its row is clicked", async () => {
    const wrapper = await mountList();

    await wrapper.findAll("tbody tr")[0].trigger("click");

    expect(push).toHaveBeenCalledWith("/credit-notes/1/edit");
  });

  it("offers the actions each status allows", async () => {
    const wrapper = await mountList();

    // A draft never reached the ledger: it can be posted or deleted, and either
    // copy — the API's PDF or the printed page — is always available.
    expect(actionLabels(wrapper, 0)).toEqual([
      "Download PDF",
      "Print",
      "Post",
      "Delete",
    ]);
    // An open credit can be spent on an invoice or voided.
    expect(actionLabels(wrapper, 1)).toEqual([
      "Download PDF",
      "Print",
      "Apply to invoice",
      "Void",
    ]);
    // An applied note has no credit left to apply; it can only be voided.
    expect(actionLabels(wrapper, 2)).toEqual(["Download PDF", "Print", "Void"]);
    // A voided note is part of the record and offers nothing but its copies.
    expect(actionLabels(wrapper, 3)).toEqual(["Download PDF", "Print"]);
  });

  it("downloads the note as a PDF", async () => {
    let downloadedName = "";
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function () {
        downloadedName = this.download;
      });
    creditNoteService.getCreditNotePdf.mockResolvedValue({
      data: new Blob(["%PDF-1.4"], { type: "application/pdf" }),
      headers: { "content-disposition": 'attachment; filename="CN-0001.pdf"' },
    });

    const wrapper = await mountList();
    await runRowAction(wrapper, 0, "Download PDF");

    expect(creditNoteService.getCreditNotePdf).toHaveBeenCalledWith(1);
    expect(downloadedName).toBe("CN-0001.pdf");
    click.mockRestore();
  });

  it("posts a draft note after confirming it, and reloads the list", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    creditNoteService.postCreditNote.mockResolvedValue({ data: { id: 1 } });

    const wrapper = await mountList();
    await runRowAction(wrapper, 0, "Post");

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("credits Accounts Receivable"),
    );
    expect(creditNoteService.postCreditNote).toHaveBeenCalledWith(1);
    // Initial load plus the refresh after posting.
    expect(creditNoteService.getCreditNotes).toHaveBeenCalledTimes(2);
    confirmSpy.mockRestore();
  });

  it("applies an open credit to the invoice picked in the dialog", async () => {
    invoiceService.getInvoices.mockResolvedValue({
      data: {
        invoices: [
          {
            id: 9,
            invoice_number: "INV-0009",
            issue_date: "2026-02-01",
            balance: "120.00",
            base_currency: "USD",
            status: "approved",
          },
        ],
      },
    });
    creditNoteService.applyCreditNote.mockResolvedValue({ data: { id: 2 } });

    const wrapper = await mountList();
    await runRowAction(wrapper, 1, "Apply to invoice");

    // The customer's documents come from the shared lookup; only the posted ones
    // that still owe something are offered, and the dialog shows them.
    expect(invoiceService.getInvoices).toHaveBeenCalledWith({
      customer_id: 10,
      per_page: PICKER_PAGE_SIZE,
    });
    expect(wrapper.find(".modal-container").text()).toContain("INV-0009");

    const applyButton = wrapper
      .find(".modal-container")
      .findAll("button")
      .find((button) => button.text() === "Apply");
    await applyButton.trigger("click");
    await flushPromises();

    expect(creditNoteService.applyCreditNote).toHaveBeenCalledWith(2, 9);
  });

  it("shows the API's refusal when the credit is larger than the invoice owes", async () => {
    const message =
      "Credit note CN-0002 is for 50.00, which is more than the 20.00 still " +
      "outstanding on invoice INV-0009.";
    invoiceService.getInvoices.mockResolvedValue({
      data: {
        invoices: [
          {
            id: 9,
            invoice_number: "INV-0009",
            issue_date: "2026-02-01",
            balance: "20.00",
            base_currency: "USD",
            status: "approved",
          },
        ],
      },
    });
    creditNoteService.applyCreditNote.mockRejectedValue({
      response: { status: 400, data: { message } },
    });

    const wrapper = await mountList();
    await runRowAction(wrapper, 1, "Apply to invoice");

    const applyButton = wrapper
      .find(".modal-container")
      .findAll("button")
      .find((button) => button.text() === "Apply");
    await applyButton.trigger("click");
    await flushPromises();

    expect(wrapper.find(".modal-container [role='alert']").text()).toContain(
      "more than the 20.00",
    );
  });

  it("shows the API's message when a delete is refused", async () => {
    const message =
      "Credit note CN-0001 is approved, so it cannot be deleted. Void it " +
      "instead: that keeps the document and its ledger entry and posts a " +
      "reversal.";
    creditNoteService.deleteCreditNote.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountList();
    await runRowAction(wrapper, 0, "Delete");

    expect(creditNoteService.deleteCreditNote).toHaveBeenCalledWith(1);
    expect(alertSpy).toHaveBeenCalledWith(message);

    confirmSpy.mockRestore();
    alertSpy.mockRestore();
  });

  it("explains what a credit note is for when there are none", async () => {
    const wrapper = await mountList([]);

    expect(wrapper.text()).toContain("No credit notes yet");
    expect(wrapper.text()).toContain("posts the mirror image");
    const link = wrapper
      .findAll("a")
      .find((anchor) => anchor.text() === "Issue a credit note");
    expect(link.attributes("href")).toBe("/credit-notes/new");
  });
});
