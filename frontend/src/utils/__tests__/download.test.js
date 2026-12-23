import { describe, it, expect, vi, beforeEach } from "vitest";
import { filenameFromDisposition, saveBlob } from "../download";

describe("filenameFromDisposition", () => {
  it("reads the plain filename the API sends", () => {
    expect(
      filenameFromDisposition(
        'attachment; filename="surf-accounting-export-20260319T140138Z.json"',
      ),
    ).toBe("surf-accounting-export-20260319T140138Z.json");
  });

  it("prefers the encoded form, which survives a non-ASCII name", () => {
    expect(
      filenameFromDisposition(
        "attachment; filename=\"fallback.json\"; filename*=UTF-8''surf%20export.json",
      ),
    ).toBe("surf export.json");
  });

  it("returns nothing when the header is missing or names no file", () => {
    expect(filenameFromDisposition(undefined)).toBe("");
    expect(filenameFromDisposition("attachment")).toBe("");
  });
});

describe("saveBlob", () => {
  beforeEach(() => {
    URL.createObjectURL = vi.fn(() => "blob:snapshot");
    URL.revokeObjectURL = vi.fn();
  });

  it("downloads the blob under the given name and releases the URL", () => {
    let downloadedName = "";
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function () {
        downloadedName = this.download;
      });

    const blob = new Blob(["{}"], { type: "application/json" });
    saveBlob(blob, "snapshot.json");

    expect(URL.createObjectURL).toHaveBeenCalledWith(blob);
    expect(downloadedName).toBe("snapshot.json");
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:snapshot");
    // The anchor is only there for the click; nothing is left in the document.
    expect(document.querySelectorAll("a[download]")).toHaveLength(0);

    click.mockRestore();
  });
});
