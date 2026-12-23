import { describe, it, expect, vi, beforeEach } from "vitest";

// The service is a thin wrapper over axios, so the assertions are on the URLs it
// builds: a wrong query key or a missing parameter is the failure mode that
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
    reportService.getTrialBalance("2026-01-01", "2026-12-31");

    expect(get).toHaveBeenCalledWith(
      "/reports/trial-balance?start_date=2026-01-01&end_date=2026-12-31",
    );
  });

  it("leaves the dates out of a trial balance when they are not given", () => {
    reportService.getTrialBalance();

    expect(get).toHaveBeenCalledWith("/reports/trial-balance");
  });

  it("asks for one account's general ledger", () => {
    reportService.getGeneralLedger(12, "2026-01-01", "2026-03-31");

    expect(get).toHaveBeenCalledWith(
      "/reports/general-ledger?account_id=12&start_date=2026-01-01&end_date=2026-03-31",
    );
  });

  it("asks for the tax return over the given range", () => {
    reportService.getTaxReturn("2026-01-01", "2026-12-31");

    expect(get).toHaveBeenCalledWith(
      "/reports/tax-return?start_date=2026-01-01&end_date=2026-12-31",
    );
  });

  it("asks for a customer statement", () => {
    reportService.getCustomerStatement(4, "2026-01-01", "2026-12-31");

    expect(get).toHaveBeenCalledWith(
      "/reports/customer-statement?customer_id=4&start_date=2026-01-01&end_date=2026-12-31",
    );
  });

  it("asks for a vendor statement", () => {
    reportService.getVendorStatement(9, "2026-01-01", "2026-12-31");

    expect(get).toHaveBeenCalledWith(
      "/reports/vendor-statement?vendor_id=9&start_date=2026-01-01&end_date=2026-12-31",
    );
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
    reportService.getIncomeStatement("2026-01-01", "2026-01-31");
    reportService.getBalanceSheet("2026-01-31");
    reportService.getCashFlow("2026-01-01", "2026-01-31");
    reportService.getARAging("2026-01-31");
    reportService.getAPAging("2026-01-31");
    reportService.getIntegrityCheck();

    expect(get.mock.calls.map(([url]) => url)).toEqual([
      "/reports/income-statement?start_date=2026-01-01&end_date=2026-01-31",
      "/reports/balance-sheet?as_of_date=2026-01-31",
      "/reports/cash-flow?start_date=2026-01-01&end_date=2026-01-31",
      "/reports/ar-aging?as_of_date=2026-01-31",
      "/reports/ap-aging?as_of_date=2026-01-31",
      "/reports/integrity-check",
    ]);
  });
});
