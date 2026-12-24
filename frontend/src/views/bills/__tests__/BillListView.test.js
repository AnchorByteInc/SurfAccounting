import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import BillListView from "../BillListView.vue";
import billService from "../../../services/billService";
import {
  clickNavbarMenuItem,
  openNavbarMenu,
} from "../../__tests__/navbarTargets";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../../services/billService");

const bills = [
  {
    id: 1,
    bill_number: "BILL-001",
    status: "draft",
    issue_date: "2026-01-01",
    due_date: "2026-01-31",
    total: "100.00",
    balance: "100.00",
    currency: "USD",
    base_currency: "USD",
    vendor: { name: "Vendor A" },
  },
  {
    id: 2,
    bill_number: "BILL-002",
    status: "approved",
    issue_date: "2026-01-02",
    due_date: "2026-02-01",
    total: "200.00",
    balance: "200.00",
    currency: "USD",
    base_currency: "USD",
    vendor: { name: "Vendor B" },
  },
  {
    id: 3,
    bill_number: "BILL-003",
    status: "cancelled",
    issue_date: "2026-01-03",
    due_date: "2026-02-02",
    total: "300.00",
    balance: "0.00",
    currency: "USD",
    base_currency: "USD",
    vendor: { name: "Vendor C" },
  },
];

// Wrappers mounted by the current test, unmounted again in `afterEach` so an
// open row menu cannot leak its document listeners into the next test.
let mountedWrappers = [];

const mountList = async () => {
  const wrapper = mount(BillListView, {
    global: {
      stubs: ["RouterLink", "VendorPaymentModal", "DateInput"],
    },
  });
  mountedWrappers.push(wrapper);
  await flushPromises();
  return wrapper;
};

// Labels in the row's "more" menu. The menu is teleported to the body, so it is
// read from the document rather than from the row element. The first span of an
// item is its icon, so the label is the text of the remaining span.
const moreMenuLabels = () =>
  Array.from(
    document.body.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).map((item) => item.querySelectorAll("span")[1].textContent.trim());

// Opens the row's "more" menu and returns the labels it offers.
const openRowMenu = async (wrapper, billNumber) => {
  const row = wrapper
    .findAll("tbody tr")
    .find((tr) => tr.text().includes(billNumber));
  await row.find('button[title="More Actions"]').trigger("click");
  return moreMenuLabels();
};

// Runs the entry with the given label out of the open row menu.
const clickMenuItem = async (label) => {
  const item = Array.from(
    document.body.querySelectorAll('[role="menu"] [role="menuitem"]'),
  ).find((entry) => entry.textContent.includes(label));
  expect(item).toBeTruthy();
  item.click();
  await flushPromises();
};

describe("BillListView.vue actions", () => {
  beforeEach(() => {
    // Teleport target used by the layout header actions.
    const el = document.createElement("div");
    el.id = "navbar-actions";
    document.body.appendChild(el);

    vi.resetAllMocks();
    billService.getBills.mockResolvedValue({
      data: { bills, pages: 1, current_page: 1 },
    });
  });

  afterEach(() => {
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];

    const el = document.getElementById("navbar-actions");
    if (el) {
      document.body.removeChild(el);
    }
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("lists the active bills by default, hiding paid and voided ones", async () => {
    await mountList();

    expect(billService.getBills).toHaveBeenCalledWith(
      expect.objectContaining({ status: "draft,approved,overdue" }),
    );
  });

  it("exports the bills the list is filtered to", async () => {
    const blob = new Blob(["bill_number\n"], { type: "text/csv" });
    // The list itself is unchanged; only the file request answers with a blob.
    billService.getBills.mockImplementation((params) =>
      params?.format === "csv"
        ? Promise.resolve({
            data: blob,
            headers: {
              "content-disposition": 'attachment; filename="bills.csv"',
            },
          })
        : Promise.resolve({ data: { bills, pages: 1, current_page: 1 } }),
    );
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});
    URL.createObjectURL = vi.fn(() => "blob:bills");
    URL.revokeObjectURL = vi.fn();

    await mountList();

    // The export is an entry in the bar's more menu, not a button of its own.
    expect(await openNavbarMenu()).toContain("Export CSV");
    await clickNavbarMenuItem("Export CSV");

    // The screen's own getter, with the filters it is showing and `format=csv`
    // added: the file is that list, not a second query that has to agree with it.
    expect(billService.getBills).toHaveBeenLastCalledWith(
      expect.objectContaining({
        status: "draft,approved,overdue",
        format: "csv",
      }),
      { responseType: "blob" },
    );
    expect(click).toHaveBeenCalled();
    click.mockRestore();
  });

  // A posted bill is frozen and cannot be deleted any more: it is voided, which
  // keeps it and posts a reversing entry (F-02, F-04, F-05, F-08).

  it("offers Delete, and no Void, for a draft bill", async () => {
    const wrapper = await mountList();

    expect(await openRowMenu(wrapper, "BILL-001")).toEqual([
      "Download PDF",
      "Print",
      "Delete",
    ]);
  });

  it("offers Void, and no Delete, for a posted bill", async () => {
    const wrapper = await mountList();

    expect(await openRowMenu(wrapper, "BILL-002")).toEqual([
      "Download PDF",
      "Print",
      "Void",
    ]);
  });

  it("offers only the copies for a voided bill", async () => {
    const wrapper = await mountList();

    // A voided bill is still the paper the vendor sent: it can be downloaded or
    // printed, but there is nothing left to void or delete.
    expect(await openRowMenu(wrapper, "BILL-003")).toEqual([
      "Download PDF",
      "Print",
    ]);
  });

  it("voids a posted bill and reloads the list", async () => {
    billService.voidBill.mockResolvedValue({ data: { id: 2 } });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const wrapper = await mountList();
    await openRowMenu(wrapper, "BILL-002");
    await clickMenuItem("Void");

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("reversing entry"),
    );
    expect(billService.voidBill).toHaveBeenCalledWith(2);
    expect(billService.deleteBill).not.toHaveBeenCalled();
    // Initial load plus the refresh after voiding.
    expect(billService.getBills).toHaveBeenCalledTimes(2);
    confirmSpy.mockRestore();
  });

  it("shows the API's message when a void is refused", async () => {
    const message =
      "Bill BILL-002 has 1 payment(s) recorded against it. Delete them before " +
      "voiding the bill, so the cash and the payable are both taken back.";
    billService.voidBill.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountList();
    await openRowMenu(wrapper, "BILL-002");
    await clickMenuItem("Void");

    expect(alertSpy).toHaveBeenCalledWith(message);
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });

  it("shows the API's message when a delete is refused", async () => {
    const message =
      "Bill BILL-001 is approved, so it cannot be deleted. Void it instead: " +
      "that keeps the document and its ledger entry and posts a reversal.";
    billService.deleteBill.mockRejectedValue({
      response: { status: 400, data: { message } },
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountList();
    await openRowMenu(wrapper, "BILL-001");
    await clickMenuItem("Delete");

    expect(alertSpy).toHaveBeenCalledWith(message);
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });

  // M-07: the API renders the bill as a PDF, so the row can download it.

  it("downloads the row's PDF under the name the API gives it", async () => {
    const blob = new Blob(["%PDF-1.4"], { type: "application/pdf" });
    billService.getBillPdf.mockResolvedValue({
      data: blob,
      headers: {
        "content-disposition": 'inline; filename="BILL-002.pdf"',
      },
    });
    URL.createObjectURL = vi.fn(() => "blob:bill");
    URL.revokeObjectURL = vi.fn();
    let downloadedName = "";
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
      function () {
        downloadedName = this.download;
      },
    );

    const wrapper = await mountList();
    await openRowMenu(wrapper, "BILL-002");
    await clickMenuItem("Download PDF");

    expect(billService.getBillPdf).toHaveBeenCalledWith(2);
    expect(URL.createObjectURL).toHaveBeenCalledWith(blob);
    expect(downloadedName).toBe("BILL-002.pdf");
  });

  it("shows the API's message when a PDF is refused", async () => {
    billService.getBillPdf.mockRejectedValue({
      response: {
        status: 404,
        data: new Blob([JSON.stringify({ message: "Bill not found." })]),
      },
    });
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountList();
    await openRowMenu(wrapper, "BILL-001");
    await clickMenuItem("Download PDF");

    expect(alertSpy).toHaveBeenCalledWith("Bill not found.");
    alertSpy.mockRestore();
  });
});
