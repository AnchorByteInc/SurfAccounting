import { mount } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import FormFieldError from "../FormFieldError.vue";

describe("FormFieldError.vue", () => {
  it("renders the first message the API returned for the field", () => {
    const wrapper = mount(FormFieldError, {
      props: { errors: ["Not a valid email address.", "Too long."] },
    });

    expect(wrapper.text()).toBe("Not a valid email address.");
  });

  it("renders a locally written message", () => {
    const wrapper = mount(FormFieldError, {
      props: { errors: "Business name is required." },
    });

    expect(wrapper.text()).toBe("Business name is required.");
  });

  it("renders nothing while the field has no error", () => {
    expect(mount(FormFieldError, { props: { errors: [] } }).text()).toBe("");
    expect(mount(FormFieldError).text()).toBe("");
  });
});
