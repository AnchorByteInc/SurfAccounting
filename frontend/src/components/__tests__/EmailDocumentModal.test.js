import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import EmailDocumentModal from "../EmailDocumentModal.vue";
import invoiceService from "../../services/invoiceService";

vi.mock("../../services/invoiceService");

describe("EmailDocumentModal.vue", () => {
  const invoice = {
    id: 1,
    invoice_number: "INV-0001",
    status: "approved",
    customer: { name: "Acme Ltd", email: "buyer@example.com" },
  };

  const mountModal = async (props = {}) => {
    const wrapper = mount(EmailDocumentModal, {
      props: { isOpen: true, invoice, ...props },
    });
    await flushPromises();
    return wrapper;
  };

  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("does not render when isOpen is false", async () => {
    const wrapper = await mountModal({ isOpen: false });

    expect(wrapper.find(".modal-backdrop").exists()).toBe(false);
  });

  it("starts from the customer's address and a subject naming the invoice", async () => {
    const wrapper = await mountModal();

    expect(wrapper.find("#email_to").element.value).toBe("buyer@example.com");
    expect(wrapper.find("#email_subject").element.value).toBe(
      "Invoice INV-0001",
    );
    // Left empty on purpose: the API writes its standard message instead.
    expect(wrapper.find("#email_message").element.value).toBe("");
  });

  it("posts what the user typed and reports the API's message", async () => {
    const message = "Invoice INV-0001 was e-mailed to buyer@example.com.";
    invoiceService.emailInvoice.mockResolvedValue({
      data: { message, to: "buyer@example.com", status: "sent" },
    });

    const wrapper = await mountModal();
    await wrapper.find("#email_to").setValue("accounts@acme.example");
    await wrapper.find("#email_message").setValue("Here it is, as promised.");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(invoiceService.emailInvoice).toHaveBeenCalledWith(1, {
      to: "accounts@acme.example",
      subject: "Invoice INV-0001",
      message: "Here it is, as promised.",
    });
    expect(wrapper.emitted("sent")[0][0]).toMatchObject({ message });
    expect(wrapper.emitted()).toHaveProperty("close");
  });

  it("leaves a blank subject and message out, so the API writes its own", async () => {
    invoiceService.emailInvoice.mockResolvedValue({
      data: { message: "Invoice INV-0001 was e-mailed to buyer@example.com." },
    });

    const wrapper = await mountModal();
    await wrapper.find("#email_subject").setValue("   ");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(invoiceService.emailInvoice).toHaveBeenCalledWith(1, {
      to: "buyer@example.com",
    });
  });

  it("shows the API's message when the provider fails", async () => {
    const message =
      "The e-mail could not be sent and nothing was recorded: the invoice is " +
      "unchanged. Check the mail provider's configuration and try again.";
    invoiceService.emailInvoice.mockRejectedValue({
      response: { status: 502, data: { message } },
    });

    const wrapper = await mountModal();
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const alert = wrapper.find('[role="alert"]');
    expect(alert.exists()).toBe(true);
    expect(alert.text()).toContain("The e-mail could not be sent");
    // Nothing was delivered, so nothing is reported as sent.
    expect(wrapper.emitted()).not.toHaveProperty("sent");
    expect(wrapper.emitted()).not.toHaveProperty("close");
  });

  it("shows the API's refusal when the invoice is still a draft", async () => {
    const message =
      "Invoice INV-0001 is draft. Post it before e-mailing it: a draft is not " +
      "in the ledger yet, so the document a customer received would not be the " +
      "one the books hold.";
    invoiceService.emailInvoice.mockRejectedValue({
      response: { status: 400, data: { message } },
    });

    const wrapper = await mountModal({
      invoice: { ...invoice, status: "draft" },
    });
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "Post it before e-mailing it",
    );
  });

  it("emits close when the dialog is cancelled", async () => {
    const wrapper = await mountModal();

    const cancel = wrapper
      .findAll("button")
      .find((candidate) => candidate.text() === "Cancel");
    await cancel.trigger("click");

    expect(wrapper.emitted()).toHaveProperty("close");
    expect(invoiceService.emailInvoice).not.toHaveBeenCalled();
  });
});
