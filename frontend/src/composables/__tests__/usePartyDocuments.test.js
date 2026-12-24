import { describe, it, expect, vi, beforeEach } from "vitest";
import { usePartyDocuments, PAYABLE_STATUSES } from "../usePartyDocuments";
import invoiceService from "../../services/invoiceService";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import billService from "../../services/billService";

vi.mock("../../services/invoiceService");
vi.mock("../../services/billService");

describe("usePartyDocuments", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("asks for a customer's invoices once, however often it is called", async () => {
    invoiceService.getInvoices.mockResolvedValue({
      data: { invoices: [{ id: 1 }] },
    });

    const { documentsOf } = usePartyDocuments();
    const first = await documentsOf("customer", 7);
    const second = await documentsOf("customer", 7);

    expect(invoiceService.getInvoices).toHaveBeenCalledTimes(1);
    expect(invoiceService.getInvoices).toHaveBeenCalledWith({
      customer_id: 7,
      per_page: PICKER_PAGE_SIZE,
    });
    expect(second).toBe(first);
  });

  it("asks for a vendor's bills on the other side", async () => {
    billService.getBills.mockResolvedValue({ data: { bills: [{ id: 3 }] } });

    const { documentsOf } = usePartyDocuments();

    await expect(documentsOf("vendor", 4)).resolves.toEqual([{ id: 3 }]);
    expect(billService.getBills).toHaveBeenCalledWith({
      vendor_id: 4,
      per_page: PICKER_PAGE_SIZE,
    });
  });

  it("asks for nothing when there is no party", async () => {
    const { documentsOf } = usePartyDocuments();

    await expect(documentsOf("customer", null)).resolves.toEqual([]);
    expect(invoiceService.getInvoices).not.toHaveBeenCalled();
  });

  it("offers only the documents that are posted and still owe something", () => {
    const { openDocuments } = usePartyDocuments();
    const documents = [
      { id: 1, status: "approved", balance: "10.00" },
      { id: 2, status: "sent", balance: "10.00" },
      { id: 3, status: "draft", balance: "10.00" },
      { id: 4, status: "paid", balance: "0.00" },
      { id: 5, status: "overdue", balance: "5.00" },
    ];

    expect(openDocuments(documents, "customer").map((d) => d.id)).toEqual([
      1, 2, 5,
    ]);
    // A bill has no "sent" step, so a sent bill is not a payable one.
    expect(PAYABLE_STATUSES.vendor).not.toContain("sent");
    expect(openDocuments(documents, "vendor").map((d) => d.id)).toEqual([1, 5]);
  });

  it("fetches again after the cache is forgotten", async () => {
    invoiceService.getInvoices.mockResolvedValue({ data: { invoices: [] } });

    const { documentsOf, forget } = usePartyDocuments();
    await documentsOf("customer", 7);
    forget();
    await documentsOf("customer", 7);

    expect(invoiceService.getInvoices).toHaveBeenCalledTimes(2);
  });
});
