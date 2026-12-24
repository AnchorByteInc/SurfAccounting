import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import AttachmentPanel from "../AttachmentPanel.vue";
import api from "../../services/api";

// The panel's only collaborator is `attachmentService`, which is a thin wrapper
// over the axios instance. Mocking the instance rather than the wrapper keeps
// the request shape under test: the listing URL, the multipart part named
// `file`, and the delete URL are the API contract this screen has to meet.
vi.mock("../../services/api", () => ({
  default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}));

const attachments = [
  {
    id: 1,
    invoice_id: 7,
    bill_id: null,
    filename: "receipt.pdf",
    mimetype: "application/pdf",
    size: 20480,
    checksum: "a1b2c3",
    created_by: "admin",
    created_at: "2026-03-19T10:00:00",
    url: "/api/attachments/1",
  },
  {
    id: 2,
    invoice_id: 7,
    bill_id: null,
    filename: "contract.docx",
    mimetype:
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    size: 3145728,
    checksum: "d4e5f6",
    created_by: "sam",
    created_at: "2026-03-20T09:30:00",
    url: "/api/attachments/2",
  },
];

// jsdom has no file picker, so the change handler is invoked the way the browser
// would.
const selectFile = async (wrapper, name = "receipt.pdf") => {
  const input = wrapper.find('input[type="file"]');
  const file = new File(["%PDF-1.4"], name, { type: "application/pdf" });
  Object.defineProperty(input.element, "files", {
    value: [file],
    configurable: true,
  });
  await input.trigger("change");
  return file;
};

const button = (wrapper, label) =>
  wrapper
    .findAll("button")
    .find((candidate) => candidate.text().includes(label));

const mountPanel = async (props = { kind: "invoice", documentId: 7 }) => {
  api.get.mockResolvedValue({
    data: { attachments, total: attachments.length },
  });
  const wrapper = mount(AttachmentPanel, { props });
  await flushPromises();
  return wrapper;
};

describe("AttachmentPanel.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    URL.createObjectURL = vi.fn(() => "blob:attachment");
    URL.revokeObjectURL = vi.fn();
  });

  it("lists what the API returned, with a readable size and who filed it", async () => {
    const wrapper = await mountPanel();

    expect(api.get).toHaveBeenCalledWith("/invoices/7/attachments");

    const text = wrapper.text();
    expect(text).toContain("Supporting documents");
    expect(text).toContain("receipt.pdf");
    expect(text).toContain("contract.docx");
    expect(text).toContain("20.0 KB");
    expect(text).toContain("3.0 MB");
    expect(text).toContain("admin");
    expect(text).toContain("2026-03-19 10:00");
  });

  it("shows an empty state when nothing has been filed yet", async () => {
    api.get.mockResolvedValue({ data: { attachments: [], total: 0 } });

    const wrapper = mount(AttachmentPanel, {
      props: { kind: "invoice", documentId: 7 },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("No documents filed yet.");
  });

  it("files a bill's paperwork against the bill, not the invoice path", async () => {
    api.get.mockResolvedValue({ data: { attachments: [], total: 0 } });

    mount(AttachmentPanel, { props: { kind: "bill", documentId: 9 } });
    await flushPromises();

    expect(api.get).toHaveBeenCalledWith("/bills/9/attachments");
  });

  it("uploads the chosen file as multipart form data and refreshes the list", async () => {
    api.post.mockResolvedValue({
      data: { ...attachments[0], id: 3, filename: "delivery-note.pdf" },
    });

    const wrapper = await mountPanel();
    expect(api.get).toHaveBeenCalledTimes(1);

    await selectFile(wrapper, "delivery-note.pdf");
    await button(wrapper, "Upload").trigger("click");
    await flushPromises();

    expect(api.post).toHaveBeenCalledTimes(1);
    const [url, body, config] = api.post.mock.calls[0];
    expect(url).toBe("/invoices/7/attachments");
    expect(body).toBeInstanceOf(FormData);
    expect(body.get("file")).toBeInstanceOf(File);
    expect(body.get("file").name).toBe("delivery-note.pdf");
    expect(config.headers["Content-Type"]).toBe("multipart/form-data");

    // The list is what the API holds, so it is read again rather than patched.
    expect(api.get).toHaveBeenCalledTimes(2);
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "Filed delivery-note.pdf.",
    );
  });

  it("shows the API's refusal for a file type it does not accept", async () => {
    const message =
      "File type not allowed. Attach a pdf, png, jpg, jpeg, gif, csv, txt, xlsx, docx or zip.";
    api.post.mockRejectedValue({
      response: { status: 400, data: { message } },
    });

    const wrapper = await mountPanel();
    await selectFile(wrapper, "malware.exe");
    await button(wrapper, "Upload").trigger("click");
    await flushPromises();

    const alert = wrapper.find('[role="alert"]');
    expect(alert.exists()).toBe(true);
    expect(alert.text()).toContain(message);
    // A refused upload changed nothing, so there is nothing to reload.
    expect(api.get).toHaveBeenCalledTimes(1);
  });

  it("deletes a document after confirmation and refreshes the list", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    api.delete.mockResolvedValue({ data: { message: "Attachment deleted" } });

    const wrapper = await mountPanel();
    await wrapper.find('button[title="Delete receipt.pdf"]').trigger("click");
    await flushPromises();

    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining('Delete "receipt.pdf"'),
    );
    expect(api.delete).toHaveBeenCalledWith("/attachments/1");
    expect(api.get).toHaveBeenCalledTimes(2);
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "Attachment deleted",
    );

    confirmSpy.mockRestore();
  });

  it("keeps the document when the confirmation is declined", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);

    const wrapper = await mountPanel();
    await wrapper.find('button[title="Delete receipt.pdf"]').trigger("click");
    await flushPromises();

    expect(api.delete).not.toHaveBeenCalled();
    expect(api.get).toHaveBeenCalledTimes(1);

    confirmSpy.mockRestore();
  });

  it("downloads a filed document under the name the API gives it", async () => {
    const blob = new Blob(["%PDF-1.4"], { type: "application/pdf" });
    const wrapper = await mountPanel();

    // The listing and the download share the instance, so the blob is only
    // answered for the request that asked for one.
    api.get.mockImplementation((url, config) =>
      config?.responseType === "blob"
        ? Promise.resolve({
            data: blob,
            headers: {
              "content-disposition": 'attachment; filename="receipt.pdf"',
            },
          })
        : Promise.resolve({ data: { attachments, total: attachments.length } }),
    );

    // The anchor is never attached long enough to be found in the document, so
    // the click is where its `download` name can be read.
    let downloadedName = "";
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
      function () {
        downloadedName = this.download;
      },
    );

    await wrapper.find('button[title="Download receipt.pdf"]').trigger("click");
    await flushPromises();

    expect(api.get).toHaveBeenCalledWith("/attachments/1", {
      responseType: "blob",
    });
    expect(URL.createObjectURL).toHaveBeenCalledWith(blob);
    expect(downloadedName).toBe("receipt.pdf");
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:attachment");
  });

  it("asks for the document to be saved before any file can be filed", async () => {
    const wrapper = mount(AttachmentPanel, {
      props: { kind: "invoice", documentId: null },
    });
    await flushPromises();

    expect(api.get).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("Save this invoice first.");
  });
});
