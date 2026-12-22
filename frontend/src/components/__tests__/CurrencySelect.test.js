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
});
