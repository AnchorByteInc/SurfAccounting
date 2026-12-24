import { mount } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import BrandLogo from "../BrandLogo.vue";

const mark = (wrapper) => wrapper.find("img");

describe("BrandLogo.vue", () => {
  it("shows the logo an administrator uploaded", () => {
    const wrapper = mount(BrandLogo, {
      props: { logoUrl: "/uploads/branding/logo.png" },
    });

    expect(mark(wrapper).attributes("src")).toMatch(
      /^https?:\/\/.+\/uploads\/branding\/logo\.png$/,
    );
    expect(mark(wrapper).attributes("alt")).toBe("Surf Accounting");
    expect(wrapper.text()).toBe("");
  });

  it("leaves an absolute logo URL alone", () => {
    const wrapper = mount(BrandLogo, {
      props: { logoUrl: "https://cdn.example.com/logo.png" },
    });

    expect(mark(wrapper).attributes("src")).toBe(
      "https://cdn.example.com/logo.png",
    );
  });

  it("falls back to the shipped mark beside the product name", () => {
    const wrapper = mount(BrandLogo);

    expect(wrapper.text()).toContain("Surf Accounting");
    // The mark is decoration next to the name, so it is not announced twice.
    expect(mark(wrapper).attributes("alt")).toBe("");
    expect(mark(wrapper).attributes("src")).toBeTruthy();
  });
});
