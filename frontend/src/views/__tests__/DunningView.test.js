import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import DunningView from "../dunning/DunningView.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import dunningService from "../../services/dunningService";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    props: ["to"],
    template: '<a :href="to"><slot /></a>',
  },
}));

vi.mock("../../services/dunningService");

//: Two overdue invoices: one that can be chased again today and one whose last
//: letter is too recent.
const rows = [
  {
    invoice_id: 7,
    invoice_number: "INV-0007",
    customer_name: "Acme Ltd",
    due_date: "2026-03-01",
    days_overdue: 12,
    balance: "120.00",
    currency: "USD",
    level: 1,
    next_level: 2,
    can_send: true,
    reason: null,
    last_sent_date: "2026-03-05",
    letters: [
      {
        level: 1,
        sent_date: "2026-03-05",
        amount: "120.00",
        recipient: "billing@acme.example",
        delivered: true,
        message: "Dear Acme Ltd, invoice INV-0007 is overdue.",
      },
    ],
  },
  {
    invoice_id: 8,
    invoice_number: "INV-0008",
    customer_name: "Globex",
    due_date: "2026-03-10",
    days_overdue: 3,
    balance: "40.00",
    currency: "USD",
    level: 1,
    next_level: 2,
    can_send: false,
    reason:
      "The last reminder for invoice INV-0008 was sent on 2026-03-11; the next one becomes possible on 2026-03-18.",
    last_sent_date: "2026-03-11",
    letters: [
      {
        level: 1,
        sent_date: "2026-03-11",
        amount: "40.00",
        recipient: "accounts@globex.example",
        delivered: false,
        message: "Dear Globex, invoice INV-0008 is overdue.",
      },
    ],
  },
];

const mountView = async (list = rows) => {
  dunningService.getDunning.mockResolvedValue({
    data: {
      as_of: "2026-03-13",
      invoices: list,
      total: list.length,
      pages: 1,
      current_page: 1,
      per_page: 10,
    },
  });
  const wrapper = mount(DunningView, {
    global: { stubs: ["RouterLink", "DateInput"] },
  });
  await flushPromises();
  return wrapper;
};

const rowActions = (wrapper) =>
  wrapper.findAllComponents(RowActionsMenu).map((menu) => menu.props("items"));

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

// The reminder dialog is a form, so its action is a submit rather than a click on
// a button jsdom does not submit for.
const submitReminderModal = async (wrapper) => {
  await modal(wrapper).find("form").trigger("submit.prevent");
  await flushPromises();
};

describe("DunningView.vue", () => {
  beforeEach(() => {
    if (!document.getElementById("navbar-actions")) {
      const el = document.createElement("div");
      el.id = "navbar-actions";
      document.body.appendChild(el);
    }

    vi.resetAllMocks();
  });

  afterEach(() => {
    const el = document.getElementById("navbar-actions");
    if (el) document.body.removeChild(el);
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("lists the overdue invoices with how late and how much", async () => {
    const wrapper = await mountView();
    const text = wrapper.text();

    expect(dunningService.getDunning).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, per_page: 10 }),
    );
    expect(text).toContain("INV-0007");
    expect(text).toContain("Acme Ltd");
    expect(text).toContain("12 days");
    expect(text).toContain("$120.00");
    expect(text).toContain("2026-03-05");
    // The next step names the letter that is due, and the reason a letter cannot
    // go out is the API's own sentence.
    expect(text).toContain("Reminder 2 is due");
    expect(text).toContain("becomes possible on 2026-03-18");
  });

  it("shows the reminder history of the selected invoice", async () => {
    const wrapper = await mountView();

    await wrapper.findAll("tbody tr")[0].trigger("click");
    await flushPromises();

    const panel = wrapper.text();
    expect(panel).toContain("Reminder history — INV-0007");
    expect(panel).toContain("Reminder 1 · 2026-03-05");
    expect(panel).toContain("billing@acme.example");
    expect(panel).toContain("Dear Acme Ltd, invoice INV-0007 is overdue.");
    expect(panel).toContain("E-mailed");
  });

  it("says which letters were recorded but not delivered", async () => {
    const wrapper = await mountView();

    await wrapper.findAll("tbody tr")[1].trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("Not delivered");
    expect(wrapper.text()).toContain("accounts@globex.example");
  });

  it("offers a reminder only for an invoice that can be reminded", async () => {
    const wrapper = await mountView();

    expect(rowActions(wrapper)[0].map((action) => action.label)).toEqual([
      "Open invoice",
      "Send reminder",
    ]);
    // Too soon after the last letter: the reason is shown in the row instead.
    expect(rowActions(wrapper)[1].map((action) => action.label)).toEqual([
      "Open invoice",
    ]);
  });

  it("sends a reminder with the message that was written, and shows the answer", async () => {
    const wrapper = await mountView();
    dunningService.sendReminder.mockResolvedValue({
      data: {
        message:
          "Reminder 2 for invoice INV-0007 was e-mailed to billing@acme.example.",
        delivered: true,
        letter: { level: 2, sent_date: "2026-03-13" },
        invoice: {
          ...rows[0],
          level: 2,
          next_level: 3,
          last_sent_date: "2026-03-13",
        },
      },
    });

    await rowActions(wrapper)[0]
      .find((action) => action.label === "Send reminder")
      .onClick();
    await flushPromises();

    await wrapper
      .find("#dunning_message")
      .setValue("Please settle invoice INV-0007 this week.");
    await submitReminderModal(wrapper);

    expect(dunningService.sendReminder).toHaveBeenCalledWith(7, {
      message: "Please settle invoice INV-0007 this week.",
    });
    expect(wrapper.text()).toContain(
      "Reminder 2 for invoice INV-0007 was e-mailed",
    );
    // A sent letter changes whether the invoice can be reminded again, so the list
    // is reloaded rather than assumed.
    expect(dunningService.getDunning).toHaveBeenCalledTimes(2);
  });

  it("surfaces the API's refusal to send a reminder", async () => {
    const refusal =
      "The last reminder for invoice INV-0007 was sent on 2026-03-05; the next one becomes possible on 2026-03-12.";
    const wrapper = await mountView();
    dunningService.sendReminder.mockRejectedValue({
      response: { status: 400, data: { message: refusal } },
    });

    await rowActions(wrapper)[0]
      .find((action) => action.label === "Send reminder")
      .onClick();
    await flushPromises();
    await submitReminderModal(wrapper);

    // The dialog stays open with the API's sentence, which names the date the next
    // letter becomes possible.
    expect(modal(wrapper).find('[role="alert"]').text()).toContain(
      "becomes possible on 2026-03-12",
    );
  });

  it("runs a dry run of every due reminder before sending any", async () => {
    const wrapper = await mountView();
    dunningService.runReminders.mockResolvedValueOnce({
      data: {
        as_of: "2026-03-13",
        dry_run: true,
        sent: [
          {
            invoice_id: 7,
            invoice_number: "INV-0007",
            level: 2,
            recipient: "billing@acme.example",
            amount: "120.00",
            days_overdue: 12,
            letter_id: null,
            delivered: null,
            note: null,
          },
        ],
        skipped: [
          {
            invoice_id: 8,
            invoice_number: "INV-0008",
            reason: rows[1].reason,
          },
        ],
      },
    });

    await clickNavbarAction("Send all due reminders");

    expect(dunningService.runReminders).toHaveBeenCalledTimes(1);
    expect(dunningService.runReminders).toHaveBeenCalledWith({ dryRun: true });
    const dialog = modal(wrapper).text();
    expect(dialog).toContain("INV-0007");
    expect(dialog).toContain("Reminder 2");
    expect(dialog).toContain("billing@acme.example");
    expect(dialog).toContain("INV-0008");
    expect(dialog).toContain("becomes possible on 2026-03-18");

    dunningService.runReminders.mockResolvedValueOnce({
      data: {
        as_of: "2026-03-13",
        dry_run: false,
        sent: [{ invoice_id: 7, invoice_number: "INV-0007", level: 2 }],
        skipped: [],
      },
    });

    await clickModalButton(wrapper, "Send these reminders");

    expect(dunningService.runReminders).toHaveBeenCalledTimes(2);
    expect(dunningService.runReminders).toHaveBeenLastCalledWith({});
    expect(modal(wrapper).exists()).toBe(false);
    expect(wrapper.text()).toContain("Sent 1 reminder.");
  });

  it("links an overdue invoice to the invoice itself", async () => {
    const wrapper = await mountView();

    await wrapper.findAll("tbody tr")[0].trigger("click");
    await flushPromises();

    const link = wrapper
      .findAll("a")
      .find((anchor) => anchor.text() === "Open invoice");
    expect(link.attributes("href")).toBe("/invoices/7/edit");
  });

  it("explains what the screen is for when nothing is overdue", async () => {
    const wrapper = await mountView([]);

    expect(wrapper.text()).toContain("Nothing is overdue");
    expect(wrapper.text()).toContain("A letter is never a ledger entry");
  });
});
