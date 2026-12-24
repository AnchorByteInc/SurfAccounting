import { mount, flushPromises } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import InvoiceActionButton from "../InvoiceActionButton.vue";
import invoiceService from "../../services/invoiceService";

vi.mock("../../services/invoiceService");

// A draft: the button's next step is approval, which is the posting step a
// customer's credit limit can refuse (M-16).
const draftInvoice = {
  id: 7,
  invoice_number: "INV-0007",
  status: "draft",
  total: "1500.00",
  balance: "1500.00",
};

// What the API answers a posting that would take the customer past their limit.
const creditLimitError = () =>
  Object.assign(new Error("Request failed with status code 400"), {
    response: {
      status: 400,
      data: {
        message:
          "Posting INV-0007 would take Limited Co to 1,500.00, above their credit limit of 1,000.00. An administrator can post it anyway.",
        error: "credit_limit_exceeded",
        credit_limit: {
          limit: "1000.00",
          outstanding: "0.00",
          projected: "1500.00",
        },
      },
    },
  });

const mountButton = (isAdmin) =>
  mount(InvoiceActionButton, {
    props: { invoice: draftInvoice },
    global: {
      plugins: [
        createTestingPinia({
          initialState: { auth: { user: { is_admin: isAdmin } } },
        }),
      ],
    },
  });

describe("InvoiceActionButton.vue credit-limit override", () => {
  let confirmSpy;
  let alertSpy;

  beforeEach(() => {
    vi.clearAllMocks();
    confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});
  });

  afterEach(() => {
    confirmSpy.mockRestore();
    alertSpy.mockRestore();
  });

  it("an administrator may post past the limit after confirming", async () => {
    invoiceService.approveInvoice
      .mockRejectedValueOnce(creditLimitError())
      .mockResolvedValueOnce({ data: { ...draftInvoice, status: "approved" } });

    const wrapper = mountButton(true);
    await wrapper.find("button").trigger("click");
    await flushPromises();

    // First the ordinary posting, then the deliberate override.
    expect(invoiceService.approveInvoice).toHaveBeenCalledTimes(2);
    expect(invoiceService.approveInvoice).toHaveBeenLastCalledWith(7, {
      overrideCreditLimit: true,
    });
    expect(confirmSpy).toHaveBeenCalledTimes(2);
    expect(confirmSpy.mock.calls[1][0]).toContain("Post it anyway?");
    expect(wrapper.emitted("updated")).toHaveLength(1);
  });

  it("does not retry when the administrator declines", async () => {
    invoiceService.approveInvoice.mockRejectedValueOnce(creditLimitError());
    // The first confirm approves; the second (the override) is declined.
    confirmSpy.mockReturnValueOnce(true).mockReturnValueOnce(false);

    const wrapper = mountButton(true);
    await wrapper.find("button").trigger("click");
    await flushPromises();

    expect(invoiceService.approveInvoice).toHaveBeenCalledTimes(1);
    expect(wrapper.emitted("updated")).toBeUndefined();
    expect(alertSpy).not.toHaveBeenCalled();
  });

  it("a member is shown the refusal and offered no override", async () => {
    invoiceService.approveInvoice.mockRejectedValueOnce(creditLimitError());

    const wrapper = mountButton(false);
    await wrapper.find("button").trigger("click");
    await flushPromises();

    expect(invoiceService.approveInvoice).toHaveBeenCalledTimes(1);
    expect(confirmSpy).toHaveBeenCalledTimes(1);
    expect(alertSpy.mock.calls[0][0]).toContain("credit limit");
  });

  it("reports a failure that is not about a credit limit", async () => {
    invoiceService.approveInvoice.mockRejectedValueOnce(
      Object.assign(new Error("bad"), {
        response: { status: 400, data: { message: "A closed period." } },
      }),
    );

    const wrapper = mountButton(true);
    await wrapper.find("button").trigger("click");
    await flushPromises();

    expect(invoiceService.approveInvoice).toHaveBeenCalledTimes(1);
    expect(alertSpy.mock.calls[0][0]).toBe("A closed period.");
  });
});
