import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import RecurringListView from "../recurring/RecurringListView.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import recurringService from "../../services/recurringService";
import { useRouter } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    props: ["to"],
    template: '<a :href="to"><slot /></a>',
  },
}));

vi.mock("../../services/recurringService");

//: One template per state: a running retainer that is due, a paused one and one
//: that has reached its end date.
const templates = [
  {
    id: 1,
    name: "Office rent",
    kind: "bill",
    frequency: "monthly",
    status: "active",
    start_date: "2026-01-01",
    next_date: "2026-03-01",
    end_date: null,
    counterparty_id: 20,
    counterparty_name: "Landlord Ltd",
    total: "1200.00",
    currency: "USD",
    generated_count: 2,
    is_due: true,
    lines: [],
  },
  {
    id: 2,
    name: "Monthly retainer",
    kind: "invoice",
    frequency: "monthly",
    status: "paused",
    start_date: "2026-01-15",
    next_date: "2026-03-15",
    end_date: "2026-12-15",
    counterparty_id: 10,
    counterparty_name: "Acme Ltd",
    total: "500.00",
    currency: "USD",
    generated_count: 1,
    is_due: false,
    lines: [],
  },
  {
    id: 3,
    name: "Old subscription",
    kind: "bill",
    frequency: "yearly",
    status: "finished",
    start_date: "2024-01-01",
    next_date: "2027-01-01",
    end_date: "2026-01-01",
    counterparty_id: 21,
    counterparty_name: "Software Co",
    total: "99.00",
    currency: "USD",
    generated_count: 2,
    is_due: false,
    lines: [],
  },
];

const push = vi.fn();

const mountList = async (rows = templates) => {
  recurringService.getRecurringDocuments.mockResolvedValue({
    data: {
      recurring_documents: rows,
      total: rows.length,
      pages: 1,
      current_page: 1,
      per_page: 10,
    },
  });
  const wrapper = mount(RecurringListView, {
    global: { stubs: ["RouterLink", "DateInput"] },
  });
  await flushPromises();
  return wrapper;
};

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

// The navbar action is teleported into the layout header, so it is read from the
// document rather than from the wrapper.
const clickNavbarAction = async (title) => {
  const button = Array.from(
    document.querySelectorAll("#navbar-actions button"),
  ).find((candidate) => candidate.getAttribute("title") === title);
  expect(button).toBeTruthy();
  button.click();
  await flushPromises();
};

const modal = (wrapper) => wrapper.find(".modal-container");

const clickModalButton = async (wrapper, label) => {
  const button = modal(wrapper)
    .findAll("button")
    .find((candidate) => candidate.text().includes(label));
  expect(button).toBeTruthy();
  await button.trigger("click");
  await flushPromises();
};

describe("RecurringListView.vue", () => {
  // `NavbarActions` keeps the primary action, a labelled secondary and up to two
  // icon-only ones in the bar on a wide screen. "New Recurring Document" leads;
  // "Run what is due" sits beside it as an icon, which is where this test finds it.
  const originalMatchMedia = window.matchMedia;

  beforeEach(() => {
    if (!document.getElementById("navbar-actions")) {
      const el = document.createElement("div");
      el.id = "navbar-actions";
      document.body.appendChild(el);
    }

    window.matchMedia = vi.fn((query) => ({
      matches: true,
      media: query,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));

    vi.resetAllMocks();
    useRouter.mockReturnValue({ push });
  });

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    const el = document.getElementById("navbar-actions");
    if (el) document.body.removeChild(el);
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("lists the templates with their kind, frequency and next date", async () => {
    const wrapper = await mountList();
    const text = wrapper.text();

    expect(recurringService.getRecurringDocuments).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, per_page: 10 }),
    );
    expect(text).toContain("Office rent");
    expect(text).toContain("Landlord Ltd");
    expect(text).toContain("Monthly");
    expect(text).toContain("2026-03-01");
    expect(text).toContain("$1,200.00");
    // A template with no end date runs until it is paused.
    expect(text).toContain("No end date");
    // A template a run would act on today is flagged in the row.
    expect(text).toContain("Due");
  });

  it("passes the kind, status and due-only filters to the API", async () => {
    const wrapper = await mountList();

    expect(recurringService.getRecurringDocuments).toHaveBeenCalledWith(
      expect.objectContaining({ status: "active,paused" }),
    );

    const selects = wrapper.findAll("select");
    await selects[0].setValue("bill");
    await flushPromises();
    expect(recurringService.getRecurringDocuments).toHaveBeenLastCalledWith(
      expect.objectContaining({ kind: "bill" }),
    );

    await wrapper.find('input[type="checkbox"]').setValue(true);
    await flushPromises();
    expect(recurringService.getRecurringDocuments).toHaveBeenLastCalledWith(
      expect.objectContaining({ due: 1 }),
    );
  });

  it("opens the template when its row is clicked", async () => {
    const wrapper = await mountList();

    await wrapper.findAll("tbody tr")[0].trigger("click");

    expect(push).toHaveBeenCalledWith("/recurring/1/edit");
  });

  it("offers the actions each status allows", async () => {
    const wrapper = await mountList();

    expect(actionLabels(wrapper, 0)).toEqual([
      "Edit",
      "Pause",
      "Generate now",
      "Delete",
    ]);
    // A paused template is resumed rather than paused again.
    expect(actionLabels(wrapper, 1)).toEqual([
      "Edit",
      "Resume",
      "Generate now",
      "Delete",
    ]);
  });

  it("pauses a running template and reloads the list", async () => {
    recurringService.pauseRecurringDocument.mockResolvedValue({ data: {} });

    const wrapper = await mountList();
    await runRowAction(wrapper, 0, "Pause");

    expect(recurringService.pauseRecurringDocument).toHaveBeenCalledWith(1);
    expect(recurringService.getRecurringDocuments).toHaveBeenCalledTimes(2);
  });

  it("runs a dry run first, and only generates once it is confirmed", async () => {
    recurringService.runDueRecurringDocuments.mockResolvedValueOnce({
      data: {
        as_of: "2026-03-20",
        dry_run: true,
        generated: [
          {
            recurring_document_id: 1,
            name: "Office rent",
            document_type: "bill",
            document_id: null,
            document_number: "BILL-0016",
          },
        ],
        skipped: [
          {
            recurring_document_id: 2,
            name: "Monthly retainer",
            reason: "Monthly retainer is paused, so it generates nothing.",
          },
        ],
      },
    });

    const wrapper = await mountList();
    await clickNavbarAction("Run what is due");

    // Nothing has been written: the first call was the dry run.
    expect(recurringService.runDueRecurringDocuments).toHaveBeenCalledTimes(1);
    expect(recurringService.runDueRecurringDocuments).toHaveBeenCalledWith({
      dryRun: true,
    });

    // The dialog lists what the run would generate, and what it would skip.
    const dialog = modal(wrapper).text();
    expect(dialog).toContain("Office rent");
    expect(dialog).toContain("BILL-0016");
    expect(dialog).toContain("Monthly retainer");
    expect(dialog).toContain("is paused");

    recurringService.runDueRecurringDocuments.mockResolvedValueOnce({
      data: {
        as_of: "2026-03-20",
        dry_run: false,
        generated: [
          {
            recurring_document_id: 1,
            name: "Office rent",
            document_type: "bill",
            document_id: 16,
            document_number: "BILL-0016",
          },
        ],
        skipped: [],
      },
    });

    await clickModalButton(wrapper, "Generate these drafts");

    // The real run is the second call, and it asks for no dry run.
    expect(recurringService.runDueRecurringDocuments).toHaveBeenCalledTimes(2);
    expect(recurringService.runDueRecurringDocuments).toHaveBeenLastCalledWith(
      {},
    );
    expect(modal(wrapper).exists()).toBe(false);
    expect(wrapper.text()).toContain("Generated 1 draft document.");
    // The generated document is linked, so it can be reviewed and posted.
    const link = wrapper
      .findAll("a")
      .find((anchor) => anchor.text().includes("BILL-0016"));
    expect(link.attributes("href")).toBe("/bills/16/edit");
    // Initial load plus the refresh after the run.
    expect(recurringService.getRecurringDocuments).toHaveBeenCalledTimes(2);
  });

  it("generates one template's next document and links it", async () => {
    recurringService.runRecurringDocument.mockResolvedValue({
      data: {
        as_of: "2026-03-20",
        dry_run: false,
        generated: {
          recurring_document_id: 1,
          name: "Office rent",
          document_type: "bill",
          document_id: 16,
          document_number: "BILL-0016",
        },
        skipped: null,
      },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = await mountList();
    await runRowAction(wrapper, 0, "Generate now");

    expect(recurringService.runRecurringDocument).toHaveBeenCalledWith(1);
    expect(wrapper.text()).toContain("BILL-0016 was generated as a draft.");
    const link = wrapper
      .findAll("a")
      .find((anchor) => anchor.text().includes("BILL-0016"));
    expect(link.attributes("href")).toBe("/bills/16/edit");
    confirmSpy.mockRestore();
  });

  it("shows the API's reason when a template generates nothing", async () => {
    const message =
      "Monthly retainer is paused, so it generates nothing. Resume it to pick " +
      "the series up again.";
    recurringService.runRecurringDocument.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = await mountList();
    await runRowAction(wrapper, 1, "Generate now");

    expect(wrapper.find('[role="alert"]').text()).toContain("is paused");
    confirmSpy.mockRestore();
  });

  it("explains what a recurring document is for when there are none", async () => {
    const wrapper = await mountList([]);

    expect(wrapper.text()).toContain("No recurring documents yet");
    expect(wrapper.text()).toContain("posts nothing until you review");
    const link = wrapper
      .findAll("a")
      .find((anchor) => anchor.text() === "Set up a recurring document");
    expect(link.attributes("href")).toBe("/recurring/new");
  });
});
