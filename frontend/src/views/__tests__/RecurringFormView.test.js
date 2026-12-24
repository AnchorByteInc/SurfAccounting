import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import RecurringFormView from "../recurring/RecurringFormView.vue";
import recurringService from "../../services/recurringService";
import customerService from "../../services/customerService";
import vendorService from "../../services/vendorService";
import accountService from "../../services/accountService";
import taxService from "../../services/taxService";
import itemService from "../../services/itemService";
import settingsService from "../../services/settingsService";
import { useRoute, useRouter } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  useRoute: vi.fn(() => ({ params: {} })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../services/recurringService");
vi.mock("../../services/customerService");
vi.mock("../../services/vendorService");
vi.mock("../../services/accountService");
vi.mock("../../services/taxService");
vi.mock("../../services/itemService");
vi.mock("../../services/settingsService");

// A template the API has already stored, built fresh for every test because the
// form assigns the payload it is given and then edits its lines in place.
const storedTemplate = (overrides = {}) => ({
  id: 1,
  name: "Monthly retainer",
  kind: "invoice",
  customer_id: 1,
  vendor_id: null,
  frequency: "monthly",
  start_date: "2026-01-15",
  next_date: "2026-03-15",
  end_date: null,
  payment_terms_days: 14,
  currency: null,
  notes: "",
  terms: "",
  status: "active",
  generated_count: 2,
  is_due: false,
  lines: [
    {
      id: 9,
      recurring_document_id: 1,
      description: "Retainer",
      quantity: "1.00",
      unit_price: "500.00",
      account_id: 1,
      taxes: [{ id: 1, name: "VAT", rate: "0.1" }],
    },
  ],
  ...overrides,
});

describe("RecurringFormView.vue", () => {
  beforeEach(() => {
    ["navbar-actions", "navbar-title"].forEach((id) => {
      if (document.getElementById(id)) return;
      const el = document.createElement("div");
      el.id = id;
      document.body.appendChild(el);
    });

    vi.resetAllMocks();

    customerService.getCustomers.mockResolvedValue({
      data: { customers: [{ id: 1, name: "Acme Ltd", currency: "USD" }] },
    });
    vendorService.getVendors.mockResolvedValue({
      data: { vendors: [{ id: 20, name: "Landlord Ltd", currency: "USD" }] },
    });
    accountService.getAccounts.mockResolvedValue({
      data: {
        accounts: [
          { id: 1, code: "4000", name: "Sales", type: "revenue" },
          { id: 2, code: "5000", name: "Rent", type: "expense" },
        ],
      },
    });
    taxService.getTaxes.mockResolvedValue({
      data: { taxes: [{ id: 1, name: "VAT", rate: "0.1" }] },
    });
    itemService.getItems.mockResolvedValue({ data: { items: [] } });
    settingsService.getSettingsList.mockResolvedValue({
      data: { settings: [{ default_currency: "USD" }] },
    });
  });

  afterEach(() => {
    ["navbar-actions", "navbar-title"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) document.body.removeChild(el);
    });
  });

  const mountForm = async () => {
    const wrapper = mount(RecurringFormView, {
      global: { stubs: ["RouterLink"] },
    });
    await flushPromises();
    return wrapper;
  };

  //: Fills the one line of a new template in, so the payload carries something.
  const fillFirstLine = async (wrapper) => {
    const row = wrapper.findAll("tbody tr")[0];
    const inputs = row.findAll("input");
    await inputs[0].setValue("Retainer");
    await inputs[1].setValue(1);
    await inputs[2].setValue(500);
  };

  it("asks for the customer's counterparty and switches to the vendor's", async () => {
    useRoute.mockReturnValue({ params: {} });

    const wrapper = await mountForm();
    expect(wrapper.text()).toContain("Customer *");
    expect(wrapper.find("#recurring_counterparty").text()).toContain(
      "Acme Ltd",
    );

    await wrapper.find("#recurring_kind").setValue("bill");
    await flushPromises();

    // Switching to a bill template asks for the vendor instead, and drops the
    // party picked for the other kind rather than sending the wrong one.
    expect(wrapper.text()).toContain("Vendor *");
    expect(wrapper.find("#recurring_counterparty").text()).toContain(
      "Landlord Ltd",
    );
    expect(wrapper.find("#recurring_counterparty").text()).not.toContain(
      "Acme Ltd",
    );
    expect(wrapper.find("#recurring_counterparty").element.value).toBe("");
  });

  it("posts a create payload with the template's lines and taxes", async () => {
    useRoute.mockReturnValue({ params: {} });
    const mockRouter = { push: vi.fn() };
    useRouter.mockReturnValue(mockRouter);
    recurringService.createRecurringDocument.mockResolvedValue({
      data: { id: 1 },
    });

    const wrapper = await mountForm();
    await wrapper.find("#recurring_name").setValue("Monthly retainer");
    await wrapper.findAll("select")[1].setValue(1); // Customer
    await flushPromises();
    await fillFirstLine(wrapper);

    const row = wrapper.findAll("tbody tr")[0];
    await row.find('input[type="checkbox"]').setValue(true);

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(recurringService.createRecurringDocument).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Monthly retainer",
        kind: "invoice",
        customer_id: 1,
        // A bill's counterparty is not sent on an invoice template.
        vendor_id: null,
        frequency: "monthly",
        start_date: expect.any(String),
        // The next date is left to the API, which starts the series on the start
        // date, and the template has no end date.
        next_date: null,
        end_date: null,
        payment_terms_days: null,
        currency: null,
        lines: [
          expect.objectContaining({
            description: "Retainer",
            quantity: 1,
            unit_price: 500,
            account_id: 1,
            tax_ids: [1],
          }),
        ],
      }),
    );
    expect(mockRouter.push).toHaveBeenCalledWith("/recurring");
  });

  it("sends the vendor as the counterparty of a bill template", async () => {
    useRoute.mockReturnValue({ params: {} });
    recurringService.createRecurringDocument.mockResolvedValue({
      data: { id: 1 },
    });

    const wrapper = await mountForm();
    await wrapper.find("#recurring_name").setValue("Office rent");
    await wrapper.find("#recurring_kind").setValue("bill");
    await flushPromises();
    await wrapper.find("#recurring_counterparty").setValue(20);
    await flushPromises();
    await fillFirstLine(wrapper);

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(recurringService.createRecurringDocument).toHaveBeenCalledWith(
      expect.objectContaining({
        kind: "bill",
        vendor_id: 20,
        customer_id: null,
      }),
    );
    // A bill's line is coded to an expense account, not a revenue one.
    const payload = recurringService.createRecurringDocument.mock.calls[0][0];
    expect(payload.lines[0].account_id).toBe(2);
  });

  it("refuses to save a line that is not filled in", async () => {
    useRoute.mockReturnValue({ params: {} });

    const wrapper = await mountForm();
    await wrapper.find("#recurring_name").setValue("Monthly retainer");
    await wrapper.findAll("select")[1].setValue(1);
    await flushPromises();

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(recurringService.createRecurringDocument).not.toHaveBeenCalled();
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "Every line needs a description",
    );
  });

  it("refuses an end date before the first document's date", async () => {
    useRoute.mockReturnValue({ params: {} });

    const wrapper = await mountForm();
    await wrapper.find("#recurring_name").setValue("Monthly retainer");
    await wrapper.findAll("select")[1].setValue(1);
    await flushPromises();
    await fillFirstLine(wrapper);

    const dates = wrapper.findAll('input[type="date"]');
    await dates[0].setValue("2026-03-01"); // start
    await dates[2].setValue("2026-02-01"); // end, before it

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(recurringService.createRecurringDocument).not.toHaveBeenCalled();
    expect(wrapper.find('[role="alert"]').text()).toContain(
      "The end date cannot be before",
    );
  });

  it("updates a template without restating its status or generated count", async () => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    recurringService.getRecurringDocument.mockResolvedValue({
      data: storedTemplate(),
    });
    recurringService.updateRecurringDocument.mockResolvedValue({
      data: storedTemplate(),
    });

    const wrapper = await mountForm();
    expect(recurringService.getRecurringDocument).toHaveBeenCalledWith("1");

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    const payload = recurringService.updateRecurringDocument.mock.calls[0][1];
    expect(recurringService.updateRecurringDocument).toHaveBeenCalledWith(
      "1",
      expect.objectContaining({
        name: "Monthly retainer",
        customer_id: 1,
        payment_terms_days: 14,
      }),
    );
    // The status belongs to /pause and /resume, and the count to the runs.
    expect(payload).not.toHaveProperty("status");
    expect(payload).not.toHaveProperty("generated_count");
    expect(payload.lines[0].tax_ids).toEqual([1]);
  });
});
