import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import TaxFormView from "../TaxFormView.vue";
import taxService from "../../../services/taxService";
import accountService from "../../../services/accountService";
import { useRouter, useRoute } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn(), back: vi.fn() })),
  useRoute: vi.fn(() => ({ params: {} })),
}));

vi.mock("../../../services/taxService");
vi.mock("../../../services/accountService");

describe("TaxFormView.vue", () => {
  const mockAccounts = [
    { id: 1, code: "1200", name: "GST Receivable", type: "Asset" },
    { id: 2, code: "2200", name: "GST Payable", type: "Liability" },
  ];

  beforeEach(() => {
    vi.resetAllMocks();
    useRoute.mockReturnValue({ params: {} });
    useRouter.mockReturnValue({ push: vi.fn(), back: vi.fn() });
    accountService.getAccounts.mockResolvedValue({
      data: { accounts: mockAccounts },
    });
  });

  const mountEdit = async (tax) => {
    useRoute.mockReturnValue({ params: { id: "1" } });
    taxService.getTax.mockResolvedValue({ data: tax });
    const wrapper = mount(TaxFormView);
    await flushPromises();
    return wrapper;
  };

  it("shows a six-decimal rate as the percentage that was entered", async () => {
    const wrapper = await mountEdit({
      id: 1,
      name: "Ontario HST",
      rate: "0.08875",
      is_active: true,
      effective_date: "2026-01-01",
    });

    expect(wrapper.find("#tax_rate").element.value).toBe("8.875");
    expect(wrapper.find("#tax_effective_date").element.value).toBe(
      "2026-01-01",
    );
  });

  it("sends the typed percentage back as the exact decimal rate", async () => {
    useRouter.mockReturnValue({ push: vi.fn() });
    taxService.createTax.mockResolvedValue({ data: { id: 2 } });
    const wrapper = mount(TaxFormView);
    await flushPromises();

    await wrapper.find("#tax_name").setValue("Ontario HST");
    await wrapper.find("#tax_rate").setValue("8.875");
    await wrapper.find("#tax_effective_date").setValue("2026-01-01");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    // The string, not `parseFloat("8.875") / 100`: the API stores six decimals.
    expect(taxService.createTax).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Ontario HST",
        rate: "0.08875",
        effective_date: "2026-01-01",
      }),
    );
  });

  it("round-trips an untouched six-decimal rate instead of degrading it", async () => {
    taxService.updateTax.mockResolvedValue({ data: { id: 1 } });
    const wrapper = await mountEdit({
      id: 1,
      name: "Ontario HST",
      rate: "0.088750",
      is_active: true,
    });

    // 8.875 %, not 8.87 %: the percentage is shifted through the decimal string,
    // never through a float.
    expect(wrapper.find("#tax_rate").element.value).toBe("8.875");

    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(taxService.updateTax.mock.calls[0][1].rate).toBe("0.08875");
  });

  it("records no effective date when the field is left empty", async () => {
    useRouter.mockReturnValue({ push: vi.fn() });
    taxService.createTax.mockResolvedValue({ data: { id: 2 } });
    const wrapper = mount(TaxFormView);
    await flushPromises();

    await wrapper.find("#tax_name").setValue("GST");
    await wrapper.find("#tax_rate").setValue("5");
    await wrapper.find("#tax_effective_date").setValue("");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    // Optional: empty means "not recorded", not the epoch or today.
    expect(taxService.createTax).toHaveBeenCalledWith(
      expect.objectContaining({ rate: "0.05", effective_date: null }),
    );
  });

  it("explains that a rate change is a new tax with a later effective date", async () => {
    const wrapper = mount(TaxFormView);
    await flushPromises();

    const text = wrapper.text();
    expect(text).toContain("Effective date");
    expect(text).toContain("new");
    expect(text).toContain("effective date");
    expect(text).toContain("fixed once a posted document uses it");
  });

  it("shows the API's rate refusal under the rate field", async () => {
    const message =
      "GST is on 3 line(s) of documents that are already posted, so its rate " +
      "cannot be changed from 0.050000 to 0.070000. Create a new tax with the " +
      "new rate and a later effective date, then deactivate this one.";
    taxService.updateTax.mockRejectedValue({
      response: { status: 400, data: { rate: [message] } },
    });
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});

    const wrapper = await mountEdit({
      id: 1,
      name: "GST",
      rate: "0.05",
      is_active: true,
    });

    await wrapper.find("#tax_rate").setValue("7");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(wrapper.text()).toContain(message);
    // A field message belongs next to the field, not in an alert.
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
  });

  it("refuses to save a rate that is not a number", async () => {
    const wrapper = mount(TaxFormView);
    await flushPromises();

    await wrapper.find("#tax_name").setValue("GST");
    await wrapper.find("#tax_rate").setValue("");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();

    expect(taxService.createTax).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain(
      "Enter the rate as a percentage, e.g. 8.875.",
    );
  });
});
