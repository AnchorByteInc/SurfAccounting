import { describe, it, expect, vi, beforeEach } from "vitest";

// The service is a thin wrapper over axios, so the assertions are on the paths,
// the query it passes and the multipart body it builds: a preview that forgets
// the mode, or an import whose `confirm` does not repeat it, is refused by the
// API and reported as a failure the user cannot act on.
const get = vi.fn(() => Promise.resolve({ data: {} }));
const post = vi.fn(() => Promise.resolve({ data: {} }));

vi.mock("../api", () => ({ default: { get, post } }));

const { transferService } = await import("../transferService");

const file = () =>
  new File(['{"format_version":1}'], "snapshot.json", {
    type: "application/json",
  });

beforeEach(() => {
  get.mockClear();
  post.mockClear();
});

describe("transferService", () => {
  it("asks for the summary of the current database", () => {
    transferService.getSummary();

    expect(get).toHaveBeenCalledWith("/transfer/summary");
  });

  it("downloads the snapshot as a blob", () => {
    transferService.exportSnapshot();

    expect(get).toHaveBeenCalledWith("/transfer/export", {
      params: undefined,
      responseType: "blob",
    });
  });

  it("passes the tables to leave out of the export", () => {
    transferService.exportSnapshot({ exclude: "audit_log,api_keys" });

    expect(get).toHaveBeenCalledWith("/transfer/export", {
      params: { exclude: "audit_log,api_keys" },
      responseType: "blob",
    });
  });

  it("posts the file and the mode when previewing", () => {
    const snapshot = file();
    transferService.previewSnapshot(snapshot, "merge");

    const [url, body, config] = post.mock.calls[0];
    expect(url).toBe("/transfer/preview");
    expect(body).toBeInstanceOf(FormData);
    expect(body.get("file")).toBe(snapshot);
    expect(body.get("mode")).toBe("merge");
    expect(body.get("confirm")).toBeNull();
    expect(config).toEqual({
      headers: { "Content-Type": "multipart/form-data" },
    });
  });

  it("repeats the mode as the confirmation when importing", () => {
    const snapshot = file();
    transferService.importSnapshot(snapshot, "replace");

    const [url, body, config] = post.mock.calls[0];
    expect(url).toBe("/transfer/import");
    expect(body).toBeInstanceOf(FormData);
    expect(body.get("file")).toBe(snapshot);
    expect(body.get("mode")).toBe("replace");
    expect(body.get("confirm")).toBe("replace");
    expect(config).toEqual({
      headers: { "Content-Type": "multipart/form-data" },
    });
  });
});
