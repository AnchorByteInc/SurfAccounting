import { describe, it, expect, vi, beforeEach } from "vitest";

// The service is a thin wrapper over axios, so the assertions are on the request
// it makes: a wrong query key or a missing parameter is the failure mode that
// silently returns an empty report.
const get = vi.fn(() => Promise.resolve({ data: {} }));
const post = vi.fn(() => Promise.resolve({ data: {} }));

vi.mock("../api", () => ({ default: { get, post } }));

const { reportService } = await import("../reportService");

beforeEach(() => {
  get.mockClear();
  post.mockClear();
});

describe("reportService report detail methods", () => {
  it("asks for a trial balance over the given range", () => {
    reportService.getTrialBalance({
      start_date: "2026-01-01",
      end_date: "2026-12-31",
    });

    expect(get).toHaveBeenCalledWith("/reports/trial-balance", {
      params: { start_date: "2026-01-01", end_date: "2026-12-31" },
    });
  });

  it("asks for a trial balance with no range when none is given", () => {
    reportService.getTrialBalance();

    expect(get).toHaveBeenCalledWith("/reports/trial-balance", { params: {} });
  });

  it("asks for one account's general ledger", () => {
    reportService.getGeneralLedger({
      account_id: 12,
      start_date: "2026-01-01",
      end_date: "2026-03-31",
    });

    expect(get).toHaveBeenCalledWith("/reports/general-ledger", {
      params: {
        account_id: 12,
        start_date: "2026-01-01",
        end_date: "2026-03-31",
      },
    });
  });

  it("asks for the tax return over the given range", () => {
    reportService.getTaxReturn({
      start_date: "2026-01-01",
      end_date: "2026-12-31",
    });

    expect(get).toHaveBeenCalledWith("/reports/tax-return", {
      params: { start_date: "2026-01-01", end_date: "2026-12-31" },
    });
  });

  it("asks for a customer statement", () => {
    reportService.getCustomerStatement({
      customer_id: 4,
      start_date: "2026-01-01",
      end_date: "2026-12-31",
    });

    expect(get).toHaveBeenCalledWith("/reports/customer-statement", {
      params: {
        customer_id: 4,
        start_date: "2026-01-01",
        end_date: "2026-12-31",
      },
    });
  });

  it("asks for a vendor statement", () => {
    reportService.getVendorStatement({
      vendor_id: 9,
      start_date: "2026-01-01",
      end_date: "2026-12-31",
    });

    expect(get).toHaveBeenCalledWith("/reports/vendor-statement", {
      params: {
        vendor_id: 9,
        start_date: "2026-01-01",
        end_date: "2026-12-31",
      },
    });
  });

  it("posts the fiscal year to close", () => {
    reportService.closeFiscalYear(2026);

    expect(post).toHaveBeenCalledWith("/reports/year-end-close", {
      year: 2026,
    });
  });
});

describe("reportService existing methods", () => {
  it("still asks for the statements by their original paths", () => {
    reportService.getIncomeStatement({
      start_date: "2026-01-01",
      end_date: "2026-01-31",
    });
    reportService.getBalanceSheet({ as_of_date: "2026-01-31" });
    reportService.getCashFlow({
      start_date: "2026-01-01",
      end_date: "2026-01-31",
    });
    reportService.getARAging({ as_of_date: "2026-01-31" });
    reportService.getAPAging({ as_of_date: "2026-01-31" });
    reportService.getIntegrityCheck();

    expect(get.mock.calls.map(([url]) => url)).toEqual([
      "/reports/income-statement",
      "/reports/balance-sheet",
      "/reports/cash-flow",
      "/reports/ar-aging",
      "/reports/ap-aging",
      "/reports/integrity-check",
    ]);
  });
});

describe("reportService exports", () => {
  it("asks the same endpoint for a file when the export's config is passed", () => {
    // The screen and its download must differ in one thing only: the format. The
    // filters travel unchanged, so the file cannot describe a different report.
    reportService.getBalanceSheet(
      { as_of_date: "2026-01-31", format: "csv" },
      { responseType: "blob" },
    );

    expect(get).toHaveBeenCalledWith("/reports/balance-sheet", {
      params: { as_of_date: "2026-01-31", format: "csv" },
      responseType: "blob",
    });
  });
});
