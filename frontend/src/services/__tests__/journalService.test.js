import { describe, it, expect, vi, beforeEach } from "vitest";

// The service is a thin wrapper over axios, so the assertions are on the URLs and
// bodies it builds: a reversal that posts to the wrong path, or forgets its date,
// is refused by the API and reported as a failure the user cannot act on.
const get = vi.fn(() => Promise.resolve({ data: {} }));
const post = vi.fn(() => Promise.resolve({ data: {} }));
const put = vi.fn(() => Promise.resolve({ data: {} }));
const del = vi.fn(() => Promise.resolve({ data: {} }));

vi.mock("../api", () => ({ default: { get, post, put, delete: del } }));

const { journalService } = await import("../journalService");

beforeEach(() => {
  get.mockClear();
  post.mockClear();
  put.mockClear();
  del.mockClear();
});

describe("journalService", () => {
  it("keeps the whole-entry edit and delete endpoints", () => {
    journalService.updateJournalEntry(7, { memo: "Fixed" });
    journalService.deleteJournalEntry(7);

    expect(put).toHaveBeenCalledWith("/journal_entries/7", { memo: "Fixed" });
    expect(del).toHaveBeenCalledWith("/journal_entries/7");
  });

  it("reverses an entry without a date, letting the API date it today", () => {
    journalService.reverseJournalEntry(7);

    expect(post).toHaveBeenCalledWith("/journal_entries/7/reverse", {});
  });

  it("reverses an entry on a given date", () => {
    journalService.reverseJournalEntry(7, "2026-02-01");

    expect(post).toHaveBeenCalledWith("/journal_entries/7/reverse", {
      date: "2026-02-01",
    });
  });
});
