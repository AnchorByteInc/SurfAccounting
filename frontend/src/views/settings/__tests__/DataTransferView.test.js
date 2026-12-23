import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import DataTransferView from "../DataTransferView.vue";
import { transferService } from "../../../services/transferService";

vi.mock("../../../services/transferService", () => ({
  transferService: {
    getSummary: vi.fn(),
    exportSnapshot: vi.fn(),
    previewSnapshot: vi.fn(),
    importSnapshot: vi.fn(),
  },
}));

const summary = {
  environment: "development",
  dialect: "sqlite",
  database: "data.sqlite",
  imports_allowed: true,
  alembic_revision: "c3a1f7b20d84",
  total_rows: 1234,
  counts: { accounts: 21, invoices: 4 },
};

const previewPayload = {
  mode: "replace",
  importable: true,
  errors: [],
  warnings: [
    "The snapshot comes from revision c3a1f7b20d84 but this database is at 6249994ba975.",
  ],
  bundle: {
    format_version: 1,
    generated_at: "2026-03-19T14:01:38+00:00",
    app_version: "0.1.5",
    environment: "production",
    dialect: "postgresql",
    database: "prod-db/surf",
    alembic_revision: "c3a1f7b20d84",
    tables: 21,
    total_rows: 1234,
    excluded_tables: [],
  },
  target: {
    dialect: "sqlite",
    database: "data.sqlite",
    alembic_revision: "c3a1f7b20d84",
    total_rows: 40,
  },
  changes: [
    { table: "accounts", bundle_rows: 21, current_rows: 21, action: "replace" },
  ],
};

const importPayload = {
  mode: "replace",
  duration_ms: 412,
  tables: [
    {
      table: "accounts",
      deleted: 21,
      inserted: 21,
      updated: 0,
      skipped: 0,
      rows: 21,
    },
  ],
  verification: {
    counts_match: true,
    foreign_key_violations: 0,
    journal_balanced: true,
    journal_difference: "0.0000",
  },
  warnings: [],
};

// jsdom has no file input driver, so the change handler is invoked the way the
// browser would.
const selectFile = async (wrapper, name = "snapshot.json") => {
  const input = wrapper.find('input[type="file"]');
  const file = new File(['{"format_version":1}'], name, {
    type: "application/json",
  });
  Object.defineProperty(input.element, "files", {
    value: [file],
    configurable: true,
  });
  await input.trigger("change");
  return file;
};

const button = (wrapper, label) =>
  wrapper.findAll("button").find((candidate) => candidate.text() === label);

const mountView = async (data = summary) => {
  transferService.getSummary.mockResolvedValue({ data });
  const wrapper = mount(DataTransferView);
  await flushPromises();
  return wrapper;
};

const preview = async (wrapper) => {
  const file = await selectFile(wrapper);
  await button(wrapper, "Preview").trigger("click");
  await flushPromises();
  return file;
};

describe("DataTransferView.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    // jsdom implements neither, and a download would try to navigate.
    URL.createObjectURL = vi.fn(() => "blob:snapshot");
    URL.revokeObjectURL = vi.fn();
  });

  it("shows what the current database holds", async () => {
    const wrapper = await mountView();

    expect(transferService.getSummary).toHaveBeenCalledTimes(1);
    expect(wrapper.text()).toContain("development");
    expect(wrapper.text()).toContain("sqlite");
    expect(wrapper.text()).toContain("data.sqlite");
    expect(wrapper.text()).toContain("1,234");
  });

  it("disables importing where the API does not allow it", async () => {
    const wrapper = await mountView({ ...summary, imports_allowed: false });

    expect(wrapper.text()).toContain(
      "Importing is disabled in this environment.",
    );
    expect(
      wrapper.find('input[type="file"]').attributes("disabled"),
    ).toBeDefined();
    expect(button(wrapper, "Preview").attributes("disabled")).toBeDefined();
  });

  it("previews a file and only offers the import once it is confirmed", async () => {
    transferService.previewSnapshot.mockResolvedValue({ data: previewPayload });

    const wrapper = await mountView();
    const file = await preview(wrapper);

    expect(transferService.previewSnapshot).toHaveBeenCalledWith(
      file,
      "replace",
    );
    expect(wrapper.text()).toContain("production");
    expect(wrapper.text()).toContain("accounts");
    expect(wrapper.text()).toContain(
      "The snapshot comes from revision c3a1f7b20d84",
    );

    expect(
      button(wrapper, "Import Snapshot").attributes("disabled"),
    ).toBeDefined();

    await wrapper.find('input[type="checkbox"]').setValue(true);
    expect(
      button(wrapper, "Import Snapshot").attributes("disabled"),
    ).toBeUndefined();
  });

  it("shows why a snapshot cannot be applied instead of importing it", async () => {
    transferService.previewSnapshot.mockResolvedValue({
      data: {
        ...previewPayload,
        importable: false,
        errors: ["The snapshot is missing the table journal_entries."],
      },
    });

    const wrapper = await mountView();
    await preview(wrapper);

    expect(wrapper.text()).toContain(
      "The snapshot is missing the table journal_entries.",
    );
    expect(
      button(wrapper, "Import Snapshot").attributes("disabled"),
    ).toBeDefined();
    expect(transferService.importSnapshot).not.toHaveBeenCalled();
  });

  it("imports a confirmed snapshot and refreshes the summary", async () => {
    transferService.previewSnapshot.mockResolvedValue({ data: previewPayload });
    transferService.importSnapshot.mockResolvedValue({ data: importPayload });

    const wrapper = await mountView();
    await preview(wrapper);
    await wrapper.find('input[type="checkbox"]').setValue(true);
    await button(wrapper, "Import Snapshot").trigger("click");
    await flushPromises();

    expect(transferService.importSnapshot).toHaveBeenCalledWith(
      expect.any(File),
      "replace",
    );
    expect(wrapper.text()).toContain("Import Result");
    expect(wrapper.text()).toContain("412 ms");
    expect(wrapper.text()).toContain("Match the snapshot");
    expect(wrapper.text()).toContain("0 violations");
    // The database the summary card describes has changed under it.
    expect(transferService.getSummary).toHaveBeenCalledTimes(2);
    // The plan was spent on the import, so its button is gone.
    expect(button(wrapper, "Import Snapshot")).toBeUndefined();
  });

  it("shows the API's message when an import is refused", async () => {
    transferService.previewSnapshot.mockResolvedValue({ data: previewPayload });
    transferService.importSnapshot.mockRejectedValue({
      response: {
        status: 403,
        data: { message: "Only administrators can import a snapshot." },
      },
    });

    const wrapper = await mountView();
    await preview(wrapper);
    await wrapper.find('input[type="checkbox"]').setValue(true);
    await button(wrapper, "Import Snapshot").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain(
      "Only administrators can import a snapshot.",
    );
  });

  it("saves the download under the filename the API gives it", async () => {
    const blob = new Blob(["{}"], { type: "application/json" });
    transferService.exportSnapshot.mockResolvedValue({
      data: blob,
      headers: {
        "content-disposition":
          'attachment; filename="surf-accounting-export-20260319T140138Z.json"',
      },
    });

    // The anchor is never attached long enough to be found in the document, so
    // the click is where its `download` name can be read.
    let downloadedName = "";
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
      function () {
        downloadedName = this.download;
      },
    );

    const wrapper = await mountView();
    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(transferService.exportSnapshot).toHaveBeenCalledWith(undefined);
    expect(URL.createObjectURL).toHaveBeenCalledWith(blob);
    expect(downloadedName).toBe("surf-accounting-export-20260319T140138Z.json");
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:snapshot");
    expect(wrapper.text()).toContain(
      "Downloaded surf-accounting-export-20260319T140138Z.json.",
    );
  });

  it("asks the export to leave out the tables that were typed in", async () => {
    transferService.exportSnapshot.mockResolvedValue({
      data: new Blob(["{}"]),
      headers: {},
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    const wrapper = await mountView();
    await wrapper.find("#exclude-tables").setValue("audit_log, api_keys");
    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(transferService.exportSnapshot).toHaveBeenCalledWith({
      exclude: "audit_log,api_keys",
    });
  });

  it("reads the message out of a refused download", async () => {
    transferService.exportSnapshot.mockRejectedValue({
      response: {
        status: 403,
        data: new Blob([
          JSON.stringify({ message: "Only administrators can export." }),
        ]),
      },
    });

    const wrapper = await mountView();
    await wrapper.find("form").trigger("submit");
    await flushPromises();

    expect(wrapper.text()).toContain("Only administrators can export.");
  });
});
