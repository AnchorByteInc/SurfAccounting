import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import BrandingSettingsView from "../BrandingSettingsView.vue";
import settingsService from "../../../services/settingsService";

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

const mountView = async (settings = []) => {
  settingsService.getSettingsList.mockResolvedValue({ data: { settings } });
  const wrapper = mount(BrandingSettingsView);
  await flushPromises();
  return wrapper;
};

const submit = async (wrapper) => {
  await wrapper.find("form").trigger("submit");
  await flushPromises();
};

describe("BrandingSettingsView.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("labels the button 'Save Changes' whether or not settings exist", async () => {
    const empty = await mountView([]);
    expect(empty.find('button[type="submit"]').text()).toBe("Save Changes");

    const existing = await mountView([existingSettings]);
    expect(existing.find('button[type="submit"]').text()).toBe("Save Changes");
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

    expect(wrapper.find('[role="alert"]').text()).toBe(
      "An unexpected error occurred",
    );
    expect(push).not.toHaveBeenCalled();
  });
});
