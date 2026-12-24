import api from "./api";

/**
 * The reporting endpoints (F-18), and their files (M-22).
 *
 * Every report is a `GET` whose entire input is a set of query parameters, and
 * every one of them answers `?format=csv` with the same figures built from the
 * same parameters. So each function takes `(params, config)` and hands both
 * straight to axios: the screen's filters are one object, whether it is asking
 * for the JSON or for the export, and `config` is where the export says it wants
 * a blob. Nothing here builds a query string by hand, which is how a report and
 * its file could otherwise drift apart.
 *
 * A parameter that is `undefined` is left out of the request by axios, so a
 * report whose filter is empty asks the API for its own default rather than for
 * `?start_date=`.
 */
function report(path, params = {}, config = {}) {
  return api.get(path, { params, ...config });
}

export const reportService = {
  getIncomeStatement(params, config) {
    return report("/reports/income-statement", params, config);
  },

  getBalanceSheet(params, config) {
    return report("/reports/balance-sheet", params, config);
  },

  getCashFlow(params, config) {
    return report("/reports/cash-flow", params, config);
  },

  getARAging(params, config) {
    return report("/reports/ar-aging", params, config);
  },

  getAPAging(params, config) {
    return report("/reports/ap-aging", params, config);
  },

  getTrialBalance(params, config) {
    return report("/reports/trial-balance", params, config);
  },

  getGeneralLedger(params, config) {
    return report("/reports/general-ledger", params, config);
  },

  getTaxReturn(params, config) {
    return report("/reports/tax-return", params, config);
  },

  getCustomerStatement(params, config) {
    return report("/reports/customer-statement", params, config);
  },

  getVendorStatement(params, config) {
    return report("/reports/vendor-statement", params, config);
  },

  getIntegrityCheck(params, config) {
    return report("/reports/integrity-check", params, config);
  },

  closeFiscalYear(year) {
    return api.post("/reports/year-end-close", { year });
  },

  exportToPDF(elementId, filename) {
    // Simple PDF export using browser print functionality
    // In a real app, this might use libraries like jspdf or html2canvas
    // but for now, we'll trigger the print dialog which allows saving as PDF.
    const originalTitle = document.title;
    document.title = filename;
    window.print();
    document.title = originalTitle;
  },
};
