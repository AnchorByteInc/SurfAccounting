import { mount, flushPromises } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import BillFormView from "../BillFormView.vue";
import billService from "../../../services/billService";
import vendorService from "../../../services/vendorService";
import accountService from "../../../services/accountService";
import taxService from "../../../services/taxService";
import itemService from "../../../services/itemService";
import settingsService from "../../../services/settingsService";
import attachmentService from "../../../services/attachmentService";
import { useRouter, useRoute } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({
    push: vi.fn(),
  })),
  useRoute: vi.fn(() => ({
    params: {},
  })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../../services/billService");
vi.mock("../../../services/vendorService");
vi.mock("../../../services/accountService");
vi.mock("../../../services/taxService");
vi.mock("../../../services/itemService");
vi.mock("../../../services/settingsService");
vi.mock("../../../services/attachmentService");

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

// Titles of the actions in the navbar bar. The triple-dot trigger is the bar's
// own furniture rather than one of the view's actions, so it is left out; a
// "Print" action is a link to the document's printable page, so anchors count too.
const navbarTitles = () =>
  Array.from(
    document.querySelectorAll("#navbar-actions button, #navbar-actions a"),
  )
    .map((item) => item.getAttribute("title"))
    .filter((title) => title && title !== "More Actions");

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

const clickMenuItem = async (label) => {
  const item = Array.from(
    document.body.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).find((entry) => entry.textContent.includes(label));
  expect(item).toBeTruthy();
  item.click();
  await flushPromises();
};

describe("BillFormView.vue", () => {
  const teleportTargets = ["navbar-actions", "navbar-title"];
  let mountedWrappers = [];

  beforeEach(() => {
    // Create the teleport targets used by the layout header
    teleportTargets.forEach((id) => {
      const el = document.createElement("div");
      el.id = id;
      document.body.appendChild(el);
    });

    vi.resetAllMocks();
    useRoute.mockReturnValue({ params: {} });
    useRouter.mockReturnValue({ push: vi.fn() });
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "USD" }] },
    });
    vendorService.getVendors.mockResolvedValue({
      data: { vendors: [{ id: 1, name: "Vendor A", currency: "USD" }] },
    });
    accountService.getAccounts.mockResolvedValue({
      data: {
        accounts: [{ id: 1, code: "5000", name: "Expenses", type: "expense" }],
      },
    });
    taxService.getTaxes.mockResolvedValue({ data: { taxes: [] } });
    itemService.getItems.mockResolvedValue({ data: { items: [] } });
    // The attachment panel on a saved bill lists what the API holds; there is
    // nothing filed in these tests.
    attachmentService.getAttachments.mockResolvedValue({
      data: { attachments: [], total: 0 },
    });
  });

  afterEach(() => {
    // Unmount before the teleport targets go: a component still rendering into a
    // removed target patches a node that is no longer there.
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];
    window.matchMedia = originalMatchMedia;
    teleportTargets.forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        document.body.removeChild(el);
      }
    });
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("shows the status pill next to the page title, not in the bill form", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    billService.getBill.mockResolvedValue({
      data: {
        id: 1,
        bill_number: "BILL-0001",
        status: "approved",
        currency: "USD",
        issue_date: "2026-01-01",
        due_date: "2026-01-31",
        lines: [],
      },
    });

    const wrapper = mount(BillFormView, {
      global: {
        stubs: ["RouterLink", "VendorPaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();

    const titleSlot = document.getElementById("navbar-title");
    expect(titleSlot.textContent.trim()).toBe("approved");
    expect(titleSlot.querySelector(".badge").className).toContain(
      "bg-blue-100",
    );

    // The bill form no longer carries a status field of its own.
    expect(wrapper.text()).not.toContain("Status");
  });

  it("shows the draft pill on a new bill", async () => {
    mount(BillFormView, {
      global: {
        stubs: ["RouterLink", "VendorPaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    await flushPromises();

    const titleSlot = document.getElementById("navbar-title");
    expect(titleSlot.textContent.trim()).toBe("draft");
    expect(titleSlot.querySelector(".badge").className).toContain(
      "bg-on-surface/20",
    );
  });

  // The API owns the lifecycle: a posted bill is frozen, and voiding is the only
  // way to take it back (F-02, F-04, F-05, F-08).

  const billWith = (overrides = {}) => ({
    id: 1,
    bill_number: "BILL-0001",
    status: "draft",
    currency: "USD",
    base_currency: "USD",
    issue_date: "2026-01-01",
    due_date: "2026-01-31",
    total: "100.00",
    balance: "100.00",
    lines: [
      {
        id: 1,
        description: "Hosting",
        quantity: 1,
        unit_cost: 100,
        line_total: 100,
        account_id: 1,
        taxes: [],
      },
    ],
    ...overrides,
  });

  const mountEdit = async (billData) => {
    useRoute.mockReturnValue({ params: { id: String(billData.id) } });
    billService.getBill.mockResolvedValue({ data: billData });
    const wrapper = mount(BillFormView, {
      global: {
        stubs: ["RouterLink", "VendorPaymentModal"],
        plugins: [createTestingPinia()],
      },
    });
    mountedWrappers.push(wrapper);
    await flushPromises();
    return wrapper;
  };

  it("leads a draft with Save and Cancel, and folds Approve away", async () => {
    setDesktopViewport();
    const wrapper = await mountEdit(billWith());

    // Save leads the bar with its word, Cancel sits beside it, and the print is an
    // icon of its own.
    expect(navbarTitles()).toEqual(["Save", "Cancel", "Print"]);
    // Approving the draft is a real choice, but not the one this screen is for
    // while it is being edited, so it waits behind the menu.
    const folded = await openMoreMenu();
    expect(folded).toContain("Approve");
    expect(folded).not.toContain("Void Bill");

    // A draft is the only status the form may still edit.
    expect(wrapper.find("fieldset").element.disabled).toBe(false);
    expect(wrapper.text()).not.toContain("can no longer be edited");
  });

  it("leads a posted bill with Pay and folds Void Bill away", async () => {
    setDesktopViewport();
    const wrapper = await mountEdit(billWith({ status: "approved" }));

    // Paying a posted bill is what is left to do; saving it is not offered at all.
    expect(navbarTitles()).toEqual(["Pay", "Print"]);
    expect(await openMoreMenu()).toContain("Void Bill");
    expect(wrapper.find('button[type="submit"]').exists()).toBe(false);

    // The form is read-only: the API refuses a rewrite of a posted bill.
    expect(wrapper.find("fieldset").element.disabled).toBe(true);
    expect(wrapper.text()).toContain("can no longer be edited");
  });

  it("voids a posted bill instead of rewriting its status", async () => {
    setDesktopViewport();
    billService.voidBill.mockResolvedValue({
      data: billWith({ status: "cancelled" }),
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    await mountEdit(billWith({ status: "approved" }));
    await openMoreMenu();
    await clickMenuItem("Void Bill");

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("reversing entry"),
    );
    expect(billService.voidBill).toHaveBeenCalledWith(1);
    expect(billService.updateBill).not.toHaveBeenCalled();
    // Initial load plus the reload after voiding.
    expect(billService.getBill).toHaveBeenCalledTimes(2);
    confirmSpy.mockRestore();
  });

  it("shows the API's message when a void is refused", async () => {
    setDesktopViewport();
    const message =
      "Bill BILL-0001 has 1 payment(s) recorded against it. Delete them " +
      "before voiding the bill, so the cash and the payable are both taken back.";
    billService.voidBill.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountEdit(billWith({ status: "approved" }));
    await openMoreMenu();
    await clickMenuItem("Void Bill");

    // The refusal is shown in the banner at the top of the form, not thrown at the
    // reader as a browser dialog.
    expect(wrapper.find('[role="alert"]').text()).toContain(message);
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });
});
