import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import CustomerFormView from "../CustomerFormView.vue";
import customerService from "../../../services/customerService";
import { useRouter } from "vue-router";
import {
  clickNavbarAction,
  installNavbarTargets,
  navbarActionTitles,
  removeNavbarTargets,
} from "../../__tests__/navbarTargets";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  useRoute: vi.fn(() => ({ params: {} })),
  RouterLink: { template: "<a><slot /></a>" },
}));

vi.mock("../../../services/customerService");

const mountForm = () =>
  mount(CustomerFormView, { global: { stubs: { RouterLink: true } } });

const submit = async (wrapper) => {
  await wrapper.find("form").trigger("submit.prevent");
  await flushPromises();
};

describe("CustomerFormView.vue trading terms", () => {
  let mountedWrappers = [];

  beforeEach(() => {
    // The view puts its Save and Cancel in the header, which is a teleport target
    // rather than part of the view's own markup.
    installNavbarTargets();
    vi.clearAllMocks();
    customerService.createCustomer.mockResolvedValue({ data: { id: 1 } });
  });

  afterEach(() => {
    // Unmount before the targets go: a component still teleporting into a removed
    // target patches a node that is no longer there.
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];
    removeNavbarTargets();
  });

  it("asks for the tax ID, the payment terms and the credit limit", () => {
    const wrapper = mountForm();
    mountedWrappers.push(wrapper);

    // M-15: a VAT invoice has to carry the customer's own registration number.
    expect(wrapper.find("#tax_id").exists()).toBe(true);
    expect(wrapper.find("#payment_terms_days").exists()).toBe(true);
    expect(wrapper.find("#credit_limit").exists()).toBe(true);
    expect(wrapper.text()).toContain("Trading Terms");
  });

  it("sends the terms that were entered", async () => {
    const wrapper = mountForm();
    mountedWrappers.push(wrapper);

    await wrapper.find("#name, input[type='text']").setValue("Limited Co");
    await wrapper.find("#tax_id").setValue("GB123456789");
    await wrapper.find("#payment_terms_days").setValue(45);
    await wrapper.find("#credit_limit").setValue(2500);
    await submit(wrapper);

    expect(customerService.createCustomer).toHaveBeenCalledTimes(1);
    const payload = customerService.createCustomer.mock.calls[0][0];
    expect(payload.tax_id).toBe("GB123456789");
    expect(payload.payment_terms_days).toBe(45);
    expect(payload.credit_limit).toBe(2500);
  });

  it("sends a blank term as null, which is what the API stores", async () => {
    // An emptied number input holds `""`, and the API's nullable columns reject
    // that string: "not set" is `null`, not a zero limit.
    const wrapper = mountForm();
    mountedWrappers.push(wrapper);

    await wrapper.find("#name, input[type='text']").setValue("Limited Co");
    await submit(wrapper);

    const payload = customerService.createCustomer.mock.calls[0][0];
    expect(payload.payment_terms_days).toBeNull();
    expect(payload.credit_limit).toBeNull();
    expect(payload.tax_id).toBe("");
  });

  it("offers Save and Cancel in the header, not at the foot of the form", async () => {
    const push = vi.fn();
    useRouter.mockReturnValue({ push });

    const wrapper = mountForm();
    mountedWrappers.push(wrapper);
    await flushPromises();

    expect(navbarActionTitles()).toEqual(["Save", "Cancel"]);
    expect(wrapper.find('form button[type="submit"]').exists()).toBe(false);

    await wrapper.find("#name, input[type='text']").setValue("Limited Co");
    await clickNavbarAction("Save");
    expect(customerService.createCustomer).toHaveBeenCalledTimes(1);

    await clickNavbarAction("Cancel");
    expect(push).toHaveBeenCalledWith("/customers");
  });
});
