import { describe, it, expect, vi, beforeEach } from "vitest";
import { downloadCsv } from "../export";
import { saveBlob } from "../download";

// The header reader is the real one — it is what names the file — and only the
// click-to-save is mocked, so these tests say what would have been downloaded.
vi.mock("../download", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, saveBlob: vi.fn() };
});

const blob = () => new Blob(["account_code,balance\n"], { type: "text/csv" });

describe("downloadCsv", () => {
  beforeEach(() => {
    saveBlob.mockClear();
  });

  it("asks the screen's own endpoint for the file, with the filters it was given", async () => {
    const request = vi.fn().mockResolvedValue({
      data: blob(),
      headers: {
        "content-disposition": 'attachment; filename="trial-balance.csv"',
      },
    });

    await downloadCsv(
      request,
      { start_date: "2026-01-01", end_date: "2026-01-31" },
      "fallback.csv",
    );

    // `format=csv` is added to the filters rather than replacing them: the export
    // is the list the screen is filtered to, and a blob is what a file arrives as.
    expect(request).toHaveBeenCalledWith(
      {
        start_date: "2026-01-01",
        end_date: "2026-01-31",
        format: "csv",
      },
      { responseType: "blob" },
    );
  });

  it("saves the body under the name the API gave it", async () => {
    const body = blob();
    const request = vi.fn().mockResolvedValue({
      data: body,
      headers: { "content-disposition": 'attachment; filename="invoices.csv"' },
    });

    const saved = await downloadCsv(request, {}, "fallback.csv");

    expect(saved).toBe("invoices.csv");
    expect(saveBlob).toHaveBeenCalledWith(body, "invoices.csv");
  });

  it("uses the caller's name when the header was stripped on the way", async () => {
    const request = vi.fn().mockResolvedValue({ data: blob(), headers: {} });

    await downloadCsv(request, {}, "bills.csv");

    expect(saveBlob).toHaveBeenCalledWith(expect.any(Blob), "bills.csv");
  });

  it("passes a refusal on to the caller, which is where it is read", async () => {
    const refusal = new Error("Request failed with status code 400");
    const request = vi.fn().mockRejectedValue(refusal);

    await expect(downloadCsv(request, {}, "customers.csv")).rejects.toBe(
      refusal,
    );
    expect(saveBlob).not.toHaveBeenCalled();
  });
});
