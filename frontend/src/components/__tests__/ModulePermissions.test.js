import { mount } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import ModulePermissions from "../ModulePermissions.vue";

// The list the API answers `GET /api/permissions` with, cut down: the component
// must render whatever keys and labels it is given, never a list of its own.
const MODULES = [
  { key: "customers", label: "Customers" },
  { key: "invoices", label: "Invoices" },
  { key: "bills", label: "Bills" },
];

const mountWith = (modelValue) =>
  mount(ModulePermissions, { props: { modules: MODULES, modelValue } });

const lastEmitted = (wrapper) => {
  const events = wrapper.emitted("update:modelValue") || [];
  return events[events.length - 1][0];
};

describe("ModulePermissions.vue", () => {
  it("offers one checkbox per module, labelled by the API", () => {
    const wrapper = mountWith(null);

    MODULES.forEach((module) => {
      expect(wrapper.find(`#module-${module.key}`).exists()).toBe(true);
      expect(wrapper.text()).toContain(module.label);
    });
  });

  it("explains that reading is not what these decide", () => {
    const wrapper = mountWith(null);

    expect(wrapper.text()).toContain("reads the whole ledger");
    expect(wrapper.text()).toContain("change");
  });

  it("shows every module ticked for an unrestricted account", () => {
    const wrapper = mountWith(null);

    MODULES.forEach((module) => {
      expect(wrapper.find(`#module-${module.key}`).element.checked).toBe(true);
    });
    expect(wrapper.find("#module-every").element.checked).toBe(true);
  });

  it("unticks one module and emits the rest", async () => {
    const wrapper = mountWith(null);

    await wrapper.find("#module-bills").trigger("change");

    expect(lastEmitted(wrapper)).toEqual(["customers", "invoices"]);
  });

  it("ticking the last restricted module emits null, not the whole list", async () => {
    // A list of every current key would silently withhold a module added later;
    // `null` means "no restriction" and keeps covering it.
    const wrapper = mountWith(["customers", "invoices"]);

    expect(wrapper.find("#module-bills").element.checked).toBe(false);

    await wrapper.find("#module-bills").trigger("change");

    expect(lastEmitted(wrapper)).toBeNull();
  });

  it("turning 'Every module' off leaves an account that may change nothing", async () => {
    const wrapper = mountWith(null);

    await wrapper.find("#module-every").trigger("change");

    expect(lastEmitted(wrapper)).toEqual([]);
  });

  it("turning 'Every module' on removes the restriction", async () => {
    const wrapper = mountWith(["invoices"]);

    await wrapper.find("#module-every").trigger("change");

    expect(lastEmitted(wrapper)).toBeNull();
  });

  it("ignores clicks while the control is disabled", async () => {
    const wrapper = mount(ModulePermissions, {
      props: { modules: MODULES, modelValue: null, disabled: true },
    });

    await wrapper.find("#module-invoices").trigger("change");

    expect(wrapper.emitted("update:modelValue")).toBeUndefined();
  });

  it("says so when the module list could not be read", () => {
    const wrapper = mount(ModulePermissions, { props: { modules: [] } });

    expect(wrapper.text()).toContain("could not be read");
  });
});
