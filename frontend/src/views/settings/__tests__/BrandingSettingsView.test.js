import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import BrandingSettingsView from "../BrandingSettingsView.vue";
import settingsService from "../../../services/settingsService";
import { DEFAULT_CURRENCY } from "../../../utils/currencies";
import {
  clickNavbarAction,
  installNavbarTargets,
  navbarActionTitles,
  removeNavbarTargets,
} from "../../__tests__/navbarTargets";

const { push, back } = vi.hoisted(() => ({
  push: vi.fn(),
  back: vi.fn(),
}));

vi.mock("vue-router", () => ({ useRouter: () => ({ push, back }) }));
vi.mock("../../../services/settingsService");

const existingSettings = {
  id: 1,
  business_name: "Acme",
  address: null,
  city: null,
  state: null,
  zip: null,
  email: "owner@example.com",
  default_currency: "USD",
  app_logo_url: null,
  invoice_logo_url: null,
};

let mountedWrappers = [];

const mountView = async (settings = []) => {
  settingsService.getSettingsList.mockResolvedValue({ data: { settings } });
  const wrapper = mount(BrandingSettingsView);
  mountedWrappers.push(wrapper);
  await flushPromises();
  return wrapper;
};

// One view teleports into the bar at a time, so a test that mounts two of them
// takes the first one down (and off the list `afterEach` clears) in between.
const unmountView = (wrapper) => {
  mountedWrappers = mountedWrappers.filter((mounted) => mounted !== wrapper);
  wrapper.unmount();
};

const submit = async (wrapper) => {
  await wrapper.find("form").trigger("submit");
  await flushPromises();
};

describe("BrandingSettingsView.vue", () => {
  beforeEach(() => {
    // The view puts its Save and Cancel in the header, which is a teleport target
    // rather than part of the view's own markup.
    installNavbarTargets();
    vi.resetAllMocks();
  });

  afterEach(() => {
    // Unmount before the targets go: a component still teleporting into a removed
    // target patches a node that is no longer there.
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];
    removeNavbarTargets();
  });

  it("labels the save action 'Save' whether or not settings exist", async () => {
    const empty = await mountView([]);
    expect(navbarActionTitles()).toEqual(["Save", "Cancel"]);

    unmountView(empty);

    await mountView([existingSettings]);
    expect(navbarActionTitles()).toEqual(["Save", "Cancel"]);
  });

  it("saves from the header, leaving no button at the foot of the form", async () => {
    settingsService.updateSettings.mockResolvedValue({
      data: existingSettings,
    });
    const wrapper = await mountView([existingSettings]);

    expect(wrapper.find('form button[type="submit"]').exists()).toBe(false);

    await clickNavbarAction("Save");
    expect(settingsService.updateSettings).toHaveBeenCalled();

    await clickNavbarAction("Cancel");
    expect(push).toHaveBeenCalledWith("/settings");
  });

  it("creates the settings row when none exists yet", async () => {
    settingsService.createSettings.mockResolvedValue({
      data: { ...existingSettings, id: 7 },
    });

    const wrapper = await mountView([]);
    await submit(wrapper);

    expect(settingsService.createSettings).toHaveBeenCalledTimes(1);
    expect(settingsService.updateSettings).not.toHaveBeenCalled();
    expect(push).toHaveBeenCalledWith("/settings");
  });

  it("updates the existing settings row", async () => {
    settingsService.updateSettings.mockResolvedValue({
      data: existingSettings,
    });

    const wrapper = await mountView([existingSettings]);
    await submit(wrapper);

    expect(settingsService.updateSettings).toHaveBeenCalledWith(
      1,
      expect.objectContaining({ business_name: "Acme" }),
    );
    expect(settingsService.createSettings).not.toHaveBeenCalled();
  });

  // A row saved before the currency was set still has to offer a valid code, and
  // the one it offers is the SPA's own default rather than a literal spelled out
  // here (Q-09).
  it("falls back to the SPA's default currency when the row has none", async () => {
    const wrapper = await mountView([
      { ...existingSettings, default_currency: null },
    ]);

    const field = wrapper.find("#default_currency");
    expect(field.element.value).toBe(DEFAULT_CURRENCY);
    expect(field.attributes("placeholder")).toBe(DEFAULT_CURRENCY);
  });

  it("shows the API's message next to the field it belongs to", async () => {
    settingsService.createSettings.mockRejectedValue({
      response: {
        status: 400,
        data: { email: ["Not a valid email address."] },
      },
    });

    const wrapper = await mountView([]);
    await submit(wrapper);

    expect(wrapper.text()).toContain("Not a valid email address.");
    expect(push).not.toHaveBeenCalled();
  });

  it("shows a message of its own when the failure names no field", async () => {
    settingsService.createSettings.mockRejectedValue({
      response: { status: 500, data: { msg: "An unexpected error occurred" } },
    });

    const wrapper = await mountView([]);
    await submit(wrapper);

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "An unexpected error occurred",
    );
    expect(push).not.toHaveBeenCalled();
  });

  // ---- Documents & compliance (M-15) --------------------------------------

  const complianceSettings = {
    ...existingSettings,
    tax_registration_number: "GB123456789",
    payment_terms_days: 14,
    invoice_terms: "Payment is due within 14 days.",
    invoice_footer: "Thank you for your business.",
    fiscal_year_start_month: 4,
    invoice_number_prefix: "INV",
    credit_note_number_prefix: "CN",
    quote_number_prefix: "QUO",
    purchase_order_number_prefix: "PO",
  };

  it("carries the compliance fields back to the API", async () => {
    settingsService.updateSettings.mockResolvedValue({
      data: complianceSettings,
    });

    const wrapper = await mountView([complianceSettings]);
    await submit(wrapper);

    expect(settingsService.updateSettings).toHaveBeenCalledWith(
      1,
      expect.objectContaining({
        tax_registration_number: "GB123456789",
        payment_terms_days: 14,
        invoice_terms: "Payment is due within 14 days.",
        invoice_footer: "Thank you for your business.",
        fiscal_year_start_month: 4,
        invoice_number_prefix: "INV",
        credit_note_number_prefix: "CN",
        quote_number_prefix: "QUO",
        purchase_order_number_prefix: "PO",
      }),
    );
  });

  it("starts a new settings row from a valid document configuration", async () => {
    settingsService.createSettings.mockResolvedValue({
      data: { ...existingSettings, id: 7 },
    });

    const wrapper = await mountView([]);
    await submit(wrapper);

    // A prefix is printed on the document and parsed back off it, so a blank one
    // would be refused: the form starts from the model's own defaults.
    expect(settingsService.createSettings).toHaveBeenCalledWith(
      expect.objectContaining({
        payment_terms_days: 30,
        fiscal_year_start_month: 1,
        invoice_number_prefix: "INV",
        credit_note_number_prefix: "CN",
        quote_number_prefix: "QUO",
        purchase_order_number_prefix: "PO",
      }),
    );
  });

  it("explains what the compliance fields do", async () => {
    const wrapper = await mountView([complianceSettings]);

    expect(wrapper.text()).toContain("Documents & compliance");
    expect(wrapper.text()).toContain("VAT");
    expect(wrapper.text()).toContain("every page");
    expect(wrapper.text()).toContain("only documents numbered from now on");

    [
      "tax_registration_number",
      "payment_terms_days",
      "fiscal_year_start_month",
      "invoice_terms",
      "invoice_footer",
      "invoice_number_prefix",
      "credit_note_number_prefix",
      "quote_number_prefix",
      "purchase_order_number_prefix",
    ].forEach((id) => {
      expect(wrapper.find(`#${id}`).exists()).toBe(true);
    });

    expect(wrapper.find("#fiscal_year_start_month").element.value).toBe("4");
  });
});
