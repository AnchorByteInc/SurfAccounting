import { describe, it, expect, vi, beforeEach } from "vitest";
import { useCsvExport } from "../useCsvExport";
import { saveBlob } from "../../utils/download";

// The click-to-save is mocked: what a download *is* is `utils/download`'s test,
// and this one is about which request is made, under what name it is saved, and
// what the screen sees while the file is being built.
vi.mock("../../utils/download", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, saveBlob: vi.fn() };
});

const csvResponse = (filename) => ({
  data: new Blob(["customer_name,balance\n"], { type: "text/csv" }),
  headers: { "content-disposition": `attachment; filename="${filename}"` },
});

describe("useCsvExport", () => {
  beforeEach(() => {
    saveBlob.mockClear();
  });

  it("asks for the CSV of the filters it was given and saves it under the API's name", async () => {
    const request = vi.fn().mockResolvedValue(csvResponse("customers.csv"));
    const { exportCsv } = useCsvExport({
      request,
      params: { name: "acme", email: "" },
      filename: "customers.csv",
    });

    await exportCsv();

    // The filters travel as they are, with `format=csv` added: the file is the
    // list the screen is filtered to, not a second query that has to agree.
    expect(request).toHaveBeenCalledWith(
      { name: "acme", email: "", format: "csv" },
      { responseType: "blob" },
    );
    expect(saveBlob).toHaveBeenCalledWith(expect.any(Blob), "customers.csv");
  });

  it("reads a getter's params and filename when it is pressed, not when it was set up", async () => {
    const request = vi.fn().mockResolvedValue(csvResponse("invoices.csv"));
    const filters = { status: "draft" };
    const { exportCsv } = useCsvExport({
      request,
      params: () => ({ ...filters }),
      filename: () => `${filters.status}-invoices.csv`,
    });

    await exportCsv();
    // The screen changed its filter after the entry was set up; the second press
    // asks for the list as it is now, which is the whole point of a getter.
    filters.status = "overdue";
    await exportCsv();

    expect(request).toHaveBeenNthCalledWith(
      1,
      { status: "draft", format: "csv" },
      { responseType: "blob" },
    );
    expect(request).toHaveBeenNthCalledWith(
      2,
      { status: "overdue", format: "csv" },
      { responseType: "blob" },
    );
    // A stripped `Content-Disposition` falls back to the caller's name, which is
    // also read at press time.
    expect(saveBlob).toHaveBeenLastCalledWith(expect.any(Blob), "invoices.csv");
  });

  it("is busy while the file is being built", async () => {
    let finish;
    const request = vi.fn(
      () =>
        new Promise(
          (resolve) => (finish = () => resolve(csvResponse("bills.csv"))),
        ),
    );
    const { busy, exportCsv } = useCsvExport({
      request,
      filename: "bills.csv",
    });

    expect(busy.value).toBe(false);
    const running = exportCsv();
    expect(busy.value).toBe(true);

    finish();
    await running;
    expect(busy.value).toBe(false);
  });

  it("refuses a second press while the first file is still being built", async () => {
    let finish;
    const request = vi.fn(
      () =>
        new Promise(
          (resolve) => (finish = () => resolve(csvResponse("items.csv"))),
        ),
    );
    const { exportCsv } = useCsvExport({ request, filename: "items.csv" });

    const first = exportCsv();
    await exportCsv();
    finish();
    await first;

    // One file, not two downloads of the same figures.
    expect(request).toHaveBeenCalledTimes(1);
    expect(saveBlob).toHaveBeenCalledTimes(1);
  });

  it("shows the API's own sentence when it refuses the export", async () => {
    const message =
      "That export would write 60,000 rows, and the limit for one file is " +
      "50,000. Narrow the filters — a date range, a status or a counterparty — " +
      "and export again.";
    // A refused download arrives as a Blob too, so the sentence has to be read
    // back out of the body rather than off `response.data.message`.
    const request = vi.fn().mockRejectedValue({
      response: {
        status: 400,
        data: new Blob([JSON.stringify({ message })], {
          type: "application/json",
        }),
      },
    });
    const alert = vi.spyOn(window, "alert").mockImplementation(() => {});
    const consoleError = vi
      .spyOn(console, "error")
      .mockImplementation(() => {});

    const { busy, exportCsv } = useCsvExport({
      request,
      filename: "accounts.csv",
    });
    await exportCsv();

    expect(alert).toHaveBeenCalledWith(message);
    expect(saveBlob).not.toHaveBeenCalled();
    // A refusal is not a stuck export: the entry can be pressed again.
    expect(busy.value).toBe(false);

    alert.mockRestore();
    consoleError.mockRestore();
  });
});
