import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import ExportButton from "../ExportButton.vue";
import { saveBlob } from "../../utils/download";

// The click-to-save is mocked: what a download *is* is `utils/download`'s test,
// and this one is about which request is made and under what name it is saved.
vi.mock("../../utils/download", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, saveBlob: vi.fn() };
});

const csvResponse = (filename) => ({
  data: new Blob(["customer_name,balance\n"], { type: "text/csv" }),
  headers: { "content-disposition": `attachment; filename="${filename}"` },
});

const mountButton = (props = {}) =>
  mount(ExportButton, {
    props: {
      request: vi.fn().mockResolvedValue(csvResponse("customers.csv")),
      params: { name: "acme", email: "" },
      filename: "customers.csv",
      ...props,
    },
  });

describe("ExportButton.vue", () => {
  beforeEach(() => {
    saveBlob.mockClear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("asks for the CSV of the filters on screen and saves it under the API's name", async () => {
    const request = vi.fn().mockResolvedValue(csvResponse("customers.csv"));
    const wrapper = mountButton({ request });

    await wrapper.find("button").trigger("click");
    await flushPromises();

    // The filters travel as they are, with `format=csv` added: the file is the
    // list the screen is filtered to, not a second query that has to agree.
    expect(request).toHaveBeenCalledWith(
      { name: "acme", email: "", format: "csv" },
      { responseType: "blob" },
    );
    expect(saveBlob).toHaveBeenCalledWith(expect.any(Blob), "customers.csv");
  });

  it("is unavailable while the file is being built", async () => {
    let finish;
    const request = vi.fn(
      () =>
        new Promise(
          (resolve) => (finish = () => resolve(csvResponse("customers.csv"))),
        ),
    );
    const wrapper = mountButton({ request });

    await wrapper.find("button").trigger("click");
    expect(wrapper.find("button").attributes("disabled")).toBeDefined();

    finish();
    await flushPromises();
    expect(wrapper.find("button").attributes("disabled")).toBeUndefined();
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

    const wrapper = mountButton({ request });
    await wrapper.find("button").trigger("click");
    await flushPromises();

    expect(alert).toHaveBeenCalledWith(message);
    expect(saveBlob).not.toHaveBeenCalled();
  });

  it("draws its label when a card header has room for one", () => {
    const wrapper = mountButton({ showLabel: true });

    expect(wrapper.text()).toContain("Export CSV");
    expect(wrapper.find("button").attributes("title")).toBe("Export CSV");
  });
});
