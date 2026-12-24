import { describe, it, expect } from "vitest";

import { MAX_PER_PAGE, PICKER_PAGE_SIZE } from "../pagination";

describe("the page sizes the SPA asks for", () => {
  it("mirrors the ceiling the API clamps every page to", () => {
    // `MAX_PER_PAGE` in `backend/utils/query.py`; a request for more is answered
    // with this many rows, so asking for more would be a lie the SPA tells itself.
    expect(MAX_PER_PAGE).toBe(200);
  });

  it("has a picker ask for the ceiling rather than for everything", () => {
    // `?per_page=0` used to mean "all of them" and now means the default page, so
    // a dropdown that needs the whole list says how many it means (Q-01).
    expect(PICKER_PAGE_SIZE).toBe(MAX_PER_PAGE);
  });
});
