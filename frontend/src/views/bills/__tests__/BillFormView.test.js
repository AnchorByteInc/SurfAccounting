import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import BillFormView from "../BillFormView.vue";
import billService from "../../../services/billService";
import vendorService from "../../../services/vendorService";
import accountService from "../../../services/accountService";
import taxService from "../../../services/taxService";
import itemService from "../../../services/itemService";
import settingsService from "../../../services/settingsService";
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
  });

  afterEach(() => {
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
      },
    });
    await flushPromises();

    const titleSlot = document.getElementById("navbar-title");
    expect(titleSlot.textContent.trim()).toBe("draft");
    expect(titleSlot.querySelector(".badge").className).toContain(
      "bg-on-surface/20",
    );
  });
});
