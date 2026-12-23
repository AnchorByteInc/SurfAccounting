import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import BulkImportModal from "../BulkImportModal.vue";
import api from "../../services/api";

vi.mock("../../services/api");

// A file picked in the drop zone. jsdom has no file input driver, so the change
// handler is invoked the way the browser would.
const selectFile = async (wrapper, name = "journals.csv") => {
  const input = wrapper.find('input[type="file"]');
  const file = new File(["date,account_code,debit\n"], name, {
    type: "text/csv",
  });
  Object.defineProperty(input.element, "files", {
    value: [file],
    configurable: true,
  });
  await input.trigger("change");
};

const mountModal = (props = {}) =>
  mount(BulkImportModal, {
    props: {
      isOpen: true,
      title: "Bulk Import Journal Entries",
      uploadUrl: "/journal_entries/bulk-import",
      templateFields: ["date", "account_code", "debit"],
      ...props,
    },
  });

describe("BulkImportModal.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("checks the file without importing it when a dry run is asked for", async () => {
    api.post.mockResolvedValue({
      data: {
        message: "Validated 1 journal entry; 0 could not be validated.",
        count: 1,
        failed: 0,
        dry_run: true,
        results: [
          {
            row: 2,
            reference: "JE-0007",
            status: "valid",
            message: null,
          },
        ],
        errors: [],
      },
    });

    const wrapper = mountModal({ allowDryRun: true });
    await selectFile(wrapper);

    const checkButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "Check File");
    expect(checkButton).toBeTruthy();
    await checkButton.trigger("click");
    await flushPromises();

    expect(api.post).toHaveBeenCalledWith(
      "/journal_entries/bulk-import",
      expect.any(FormData),
      expect.objectContaining({ params: { dry_run: 1 } }),
    );
    // Nothing was written, so the list behind the dialog has nothing to reload.
    expect(wrapper.emitted("success")).toBeUndefined();
    // The per-row outcome is shown, and the file can then be imported for real.
    expect(wrapper.text()).toContain("Rows (1)");
    expect(wrapper.text()).toContain("JE-0007");
    expect(wrapper.text()).toContain("valid");
    expect(
      wrapper
        .findAll("button")
        .some((button) => button.text() === "Import Now"),
    ).toBe(true);
  });

  it("shows which row failed and why", async () => {
    api.post.mockResolvedValue({
      data: {
        message: "Imported 0 journal entries; 1 could not be imported.",
        count: 0,
        failed: 1,
        dry_run: false,
        results: [
          {
            row: 4,
            reference: null,
            status: "error",
            message: "row 4 'debit' must be an amount, not 'twelve'",
          },
        ],
        errors: ["Row 4: 'debit' must be an amount, not 'twelve'"],
      },
    });

    const wrapper = mountModal({ allowDryRun: true });
    await selectFile(wrapper);
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "Import Now")
      .trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("Rows (1)");
    expect(wrapper.text()).toContain("error");
    expect(wrapper.text()).toContain("must be an amount");
  });

  it("imports for real and tells the list to reload", async () => {
    api.post.mockResolvedValue({
      data: {
        message: "Imported 2 journal entries; 0 could not be imported.",
        count: 2,
        failed: 0,
        dry_run: false,
        results: [],
        errors: [],
      },
    });

    const wrapper = mountModal({ allowDryRun: true });
    await selectFile(wrapper);
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "Import Now")
      .trigger("click");
    await flushPromises();

    expect(api.post).toHaveBeenCalledWith(
      "/journal_entries/bulk-import",
      expect.any(FormData),
      expect.objectContaining({ params: undefined }),
    );
    expect(wrapper.emitted("success")).toHaveLength(1);
  });

  it("offers no dry run to an endpoint that does not support one", async () => {
    const wrapper = mountModal({ uploadUrl: "/accounts/bulk-import" });

    expect(
      wrapper
        .findAll("button")
        .some((button) => button.text() === "Check File"),
    ).toBe(false);
  });
});
