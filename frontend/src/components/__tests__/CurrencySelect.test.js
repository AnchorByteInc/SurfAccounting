import { mount } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import CurrencySelect from "../CurrencySelect.vue";

describe("CurrencySelect.vue", () => {
  it("renders the shared form styles and the selected code", () => {
    const wrapper = mount(CurrencySelect, {
      props: { modelValue: "EUR", label: "Currency" },
    });

    expect(wrapper.find("label").text()).toBe("Currency");
    expect(wrapper.find("select").classes()).toContain("form-select");
    expect(wrapper.find("select").element.value).toBe("EUR");
  });

  it("emits the picked code", async () => {
    const wrapper = mount(CurrencySelect, { props: { modelValue: "USD" } });

    await wrapper.find("select").setValue("GBP");

    expect(wrapper.emitted("update:modelValue")).toEqual([["GBP"]]);
  });

  it("keeps a code the shortlist does not know about", () => {
    const wrapper = mount(CurrencySelect, {
      props: {
        modelValue: "XYZ",
        options: [{ code: "USD", name: "US Dollar" }],
      },
    });

    const values = wrapper
      .findAll("option")
      .map((option) => option.element.value);
    expect(values).toEqual(["USD", "XYZ"]);
    expect(wrapper.find("select").element.value).toBe("XYZ");
  });

  it("passes required and disabled through to the select", () => {
    const wrapper = mount(CurrencySelect, {
      props: { modelValue: "USD", required: true, disabled: true },
    });

    const select = wrapper.find("select");
    expect(select.attributes("required")).toBeDefined();
    expect(select.attributes("disabled")).toBeDefined();
  });

  it("offers 'the ledger's currency' as a selectable choice", async () => {
    // An unset currency on a customer or vendor means "the ledger's own", which
    // the API stores as null — so the empty option has to be reachable again.
    const wrapper = mount(CurrencySelect, {
      props: { modelValue: "EUR", allowEmpty: true },
    });

    const empty = wrapper.findAll("option").at(0);
    expect(empty.element.value).toBe("");
    expect(empty.text()).toBe("The ledger's currency");
    expect(empty.attributes("disabled")).toBeUndefined();

    await wrapper.find("select").setValue("");
    expect(wrapper.emitted("update:modelValue")).toEqual([[null]]);
  });

  it("treats a null model value as the empty choice", () => {
    const wrapper = mount(CurrencySelect, {
      props: { modelValue: null, allowEmpty: true },
    });

    expect(wrapper.find("select").element.value).toBe("");
  });

  it("only disables the placeholder when an empty choice is not offered", () => {
    const wrapper = mount(CurrencySelect, {
      props: { modelValue: "USD", placeholder: "Pick one" },
    });

    const placeholder = wrapper.findAll("option").at(0);
    expect(placeholder.attributes("disabled")).toBeDefined();
  });
});
