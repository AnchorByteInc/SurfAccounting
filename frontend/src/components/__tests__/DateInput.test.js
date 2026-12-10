import { mount } from "@vue/test-utils";
import { describe, it, expect, vi } from "vitest";
import { defineComponent, ref } from "vue";
import DateInput from "../DateInput.vue";

describe("DateInput.vue", () => {
  it("renders a native date input with the shared form styles", () => {
    const wrapper = mount(DateInput);

    const input = wrapper.find("input");
    expect(input.attributes("type")).toBe("date");
    expect(input.classes()).toEqual(
      expect.arrayContaining(["form-input", "date-input"]),
    );
  });

  it("flags an empty field and shows its own placeholder instead", () => {
    const empty = mount(DateInput, { props: { modelValue: "" } });
    expect(empty.find("input").classes()).toContain("is-empty");
    expect(empty.find(".date-input-placeholder").text()).toBe("Select date");

    const filled = mount(DateInput, { props: { modelValue: "2026-01-31" } });
    expect(filled.find("input").classes()).not.toContain("is-empty");
    expect(filled.find(".date-input-placeholder").exists()).toBe(false);
    expect(filled.find("input").element.value).toBe("2026-01-31");
  });

  it("hides the placeholder while the field is being edited", async () => {
    const wrapper = mount(DateInput, { props: { modelValue: "" } });
    const input = wrapper.find("input");

    await input.trigger("focus");
    expect(wrapper.find(".date-input-placeholder").exists()).toBe(false);

    await input.trigger("blur");
    expect(wrapper.find(".date-input-placeholder").exists()).toBe(true);
  });

  it("accepts a custom placeholder", () => {
    const wrapper = mount(DateInput, {
      props: { modelValue: "", placeholder: "Any date" },
    });
    expect(wrapper.find(".date-input-placeholder").text()).toBe("Any date");
  });

  it("updates the bound value when a date is picked", async () => {
    const wrapper = mount(DateInput, { props: { modelValue: "" } });

    const input = wrapper.find("input");
    await input.setValue("2026-02-14");

    expect(wrapper.emitted("update:modelValue")).toEqual([["2026-02-14"]]);
  });

  it("forwards attributes and native listeners to the input element", async () => {
    const onChange = vi.fn();
    const wrapper = mount(DateInput, {
      props: { modelValue: "2026-03-01" },
      attrs: {
        id: "expires_at",
        required: true,
        min: "2026-01-01",
        onChange,
      },
    });

    const input = wrapper.find("input");
    expect(input.attributes("id")).toBe("expires_at");
    expect(input.attributes("min")).toBe("2026-01-01");
    expect(input.element.required).toBe(true);

    await input.trigger("change");
    expect(onChange).toHaveBeenCalled();
  });

  it("updates the bound value before consumer @input handlers run", async () => {
    // List views filter live on @input, so the handler has to observe the newly
    // picked date rather than the previous one.
    const seen = [];
    const Parent = defineComponent({
      components: { DateInput },
      setup() {
        const value = ref("");
        return { value, onInput: () => seen.push(value.value) };
      },
      template: `<DateInput v-model="value" @input="onInput" />`,
    });

    const wrapper = mount(Parent);
    await wrapper.find("input").setValue("2026-04-09");

    expect(seen).toEqual(["2026-04-09"]);
    expect(wrapper.vm.value).toBe("2026-04-09");
  });
});
