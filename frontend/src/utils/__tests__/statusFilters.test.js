import { describe, it, expect } from "vitest";
import {
  ACTIVE_STATUS_FILTER,
  ALL_STATUS_FILTER,
  activeStatuses,
  billStatuses,
  invoiceStatuses,
  resolveStatusFilter,
  statusFilterOptions,
} from "../statusFilters";

describe("statusFilters", () => {
  it("treats everything except paid and cancelled as active", () => {
    expect(activeStatuses(invoiceStatuses)).toEqual([
      "draft",
      "approved",
      "sent",
      "overdue",
    ]);
    expect(activeStatuses(billStatuses)).toEqual([
      "draft",
      "approved",
      "overdue",
    ]);
  });

  it("offers Active and All Statuses ahead of the individual statuses", () => {
    const options = statusFilterOptions(billStatuses);

    expect(options[0]).toEqual({
      value: ACTIVE_STATUS_FILTER,
      label: "Active",
    });
    expect(options[1]).toEqual({
      value: ALL_STATUS_FILTER,
      label: "All Statuses",
    });
    expect(options.map((option) => option.label)).toContain("Cancelled");
  });

  it("resolves the selected filter into the API status parameter", () => {
    expect(resolveStatusFilter(ACTIVE_STATUS_FILTER, invoiceStatuses)).toBe(
      "draft,approved,sent,overdue",
    );
    // A single status and "all statuses" are passed straight through.
    expect(resolveStatusFilter("paid", invoiceStatuses)).toBe("paid");
    expect(resolveStatusFilter(ALL_STATUS_FILTER, invoiceStatuses)).toBe("");
  });
});
