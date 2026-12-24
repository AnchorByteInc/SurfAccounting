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

// Titles of the actions in the navbar bar.
const navbarTitles = () =>
  Array.from(document.querySelectorAll("#navbar-actions button")).map(
    (button) => button.getAttribute("title"),
  );

const clickNavbarAction = async (title) => {
  const button = Array.from(
    document.querySelectorAll("#navbar-actions button"),
  ).find((candidate) => candidate.getAttribute("title") === title);
  expect(button).toBeTruthy();
  button.click();
  await flushPromises();
};

describe("BillFormView.vue", () => {
  const teleportTargets = ["navbar-actions", "navbar-title"];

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
    window.matchMedia = originalMatchMedia;
    teleportTargets.forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        document.body.removeChild(el);
      }
    });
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
    await flushPromises();
    return wrapper;
  };

  it("keeps the save button and offers no Void while the bill is a draft", async () => {
    setDesktopViewport();
    const wrapper = await mountEdit(billWith());

    expect(wrapper.find('button[type="submit"]').text()).toBe("Update Bill");
    expect(navbarTitles()).toContain("Approve");
    expect(navbarTitles()).not.toContain("Void Bill");

    // A draft is the only status the form may still edit.
    expect(wrapper.find("fieldset").element.disabled).toBe(false);
    expect(wrapper.text()).not.toContain("can no longer be edited");
  });

  it("offers Void Bill and no save once the bill is approved", async () => {
    setDesktopViewport();
    const wrapper = await mountEdit(billWith({ status: "approved" }));

    expect(navbarTitles()).toContain("Void Bill");
    // Paying a posted bill stays available; saving it does not.
    expect(navbarTitles()).toContain("Pay");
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
    await clickNavbarAction("Void Bill");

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

    await mountEdit(billWith({ status: "approved" }));
    await clickNavbarAction("Void Bill");

    expect(alertSpy).toHaveBeenCalledWith(message);
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });
});
