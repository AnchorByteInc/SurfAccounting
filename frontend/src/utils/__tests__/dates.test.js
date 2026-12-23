import { describe, it, expect } from "vitest";
import { formatDate, formatDateTime } from "../dates";

// The output follows the machine's locale, so the assertions are about what the
// helpers promise — a readable date, a readable moment, and nothing at all when
// there is no value — rather than about a particular format.
describe("utils/dates", () => {
  it("renders a timestamp as a readable date", () => {
    const formatted = formatDate("2026-03-12T14:05:00");

    expect(formatted).toContain("2026");
    expect(formatted).toContain("12");
  });

  it("renders a timestamp as a readable date and time", () => {
    const formatted = formatDateTime("2026-03-12T14:05:00");

    expect(formatted).toContain("2026");
    // A time is present, whatever the locale's separator is.
    expect(formatted).toMatch(/\d{1,2}[:.]\d{2}/);
  });

  it("accepts a Date object", () => {
    expect(formatDate(new Date("2026-03-12T00:00:00"))).toContain("2026");
  });

  it("renders nothing for a missing value", () => {
    expect(formatDate(null)).toBe("");
    expect(formatDate(undefined)).toBe("");
    expect(formatDate("")).toBe("");
    expect(formatDateTime(null)).toBe("");
  });

  it("renders nothing for a value that is not a date", () => {
    expect(formatDate("not a date")).toBe("");
    expect(formatDateTime("not a date")).toBe("");
  });
});
