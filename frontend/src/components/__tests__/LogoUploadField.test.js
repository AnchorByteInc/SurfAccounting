import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import LogoUploadField from "../LogoUploadField.vue";
import settingsService from "../../services/settingsService";

vi.mock("../../services/settingsService");

const makeFile = (name = "logo.png") =>
  new File(["fake-image"], name, { type: "image/png" });

const selectFile = async (wrapper, file = makeFile()) => {
  const input = wrapper.find('input[type="file"]');
  Object.defineProperty(input.element, "files", { value: [file] });
  await input.trigger("change");
  await flushPromises();
};

describe("LogoUploadField.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("uploads the selected file for its kind and emits the returned url", async () => {
    settingsService.uploadLogo.mockResolvedValue({
      data: { url: "/api/settings/logo/app?v=abc123" },
    });

    const wrapper = mount(LogoUploadField, {
      props: { kind: "app", label: "App Logo" },
    });

    await selectFile(wrapper);

    expect(settingsService.uploadLogo).toHaveBeenCalledWith(
      expect.any(File),
      "app",
    );
    expect(wrapper.emitted("update:modelValue")[0]).toEqual([
      "/api/settings/logo/app?v=abc123",
    ]);
  });

  it("uploads into the invoice slot when asked to", async () => {
    settingsService.uploadLogo.mockResolvedValue({
      data: { url: "/api/settings/logo/invoice?v=def456" },
    });

    const wrapper = mount(LogoUploadField, {
      props: { kind: "invoice", label: "Invoice Logo" },
    });

    await selectFile(wrapper);

    expect(settingsService.uploadLogo).toHaveBeenCalledWith(
      expect.any(File),
      "invoice",
    );
  });

  it("renders no preview until a logo is set", () => {
    const wrapper = mount(LogoUploadField, {
      props: { kind: "app", label: "App Logo" },
    });

    expect(wrapper.find("img").exists()).toBe(false);
  });

  it("previews the current logo and clears it on remove", async () => {
    const wrapper = mount(LogoUploadField, {
      props: {
        kind: "app",
        label: "App Logo",
        modelValue: "/api/settings/logo/app?v=abc123",
      },
    });

    expect(wrapper.find("img").attributes("src")).toContain(
      "/api/settings/logo/app?v=abc123",
    );

    await wrapper.find('button[title="Remove Logo"]').trigger("click");

    expect(wrapper.emitted("update:modelValue")[0]).toEqual([""]);
  });

  it("does not upload when the file picker is dismissed", async () => {
    const wrapper = mount(LogoUploadField, {
      props: { kind: "app", label: "App Logo" },
    });

    const input = wrapper.find('input[type="file"]');
    Object.defineProperty(input.element, "files", { value: [] });
    await input.trigger("change");
    await flushPromises();

    expect(settingsService.uploadLogo).not.toHaveBeenCalled();
    expect(wrapper.emitted("update:modelValue")).toBeUndefined();
  });

  it("surfaces the server message when the upload is rejected", async () => {
    settingsService.uploadLogo.mockRejectedValue({
      response: { data: { message: "File type not allowed" } },
    });
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});
    vi.spyOn(console, "error").mockImplementation(() => {});

    const wrapper = mount(LogoUploadField, {
      props: { kind: "app", label: "App Logo" },
    });

    await selectFile(wrapper, makeFile("logo.txt"));

    expect(alertSpy).toHaveBeenCalledWith("File type not allowed");
    expect(wrapper.emitted("update:modelValue")).toBeUndefined();
  });
});
