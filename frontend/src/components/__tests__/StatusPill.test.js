import { mount } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import StatusPill from "../StatusPill.vue";
import { invoiceStatusClasses } from "../../utils/statusStyles";

describe("StatusPill.vue", () => {
  it("renders the status text inside a badge pill", () => {
    const wrapper = mount(StatusPill, {
      props: { status: "paid", statusClasses: invoiceStatusClasses },
    });

    expect(wrapper.text()).toBe("paid");
    expect(wrapper.classes()).toContain("badge");
  });

  it("uses the status specific palette from the supplied map", () => {
    const wrapper = mount(StatusPill, {
      props: { status: "sent", statusClasses: invoiceStatusClasses },
    });

    expect(wrapper.classes()).toContain("badge-primary");
  });

  it("uses the muted palette for draft so the pill stays visible", () => {
    const wrapper = mount(StatusPill, {
      props: { status: "draft", statusClasses: invoiceStatusClasses },
    });

    expect(wrapper.classes()).toContain("bg-on-surface/20");
    expect(wrapper.classes()).not.toContain("bg-gray-100");
  });

  it("falls back to the muted palette for an unknown status", () => {
    const wrapper = mount(StatusPill, {
      props: { status: "archived", statusClasses: invoiceStatusClasses },
    });

    expect(wrapper.classes()).toContain("bg-on-surface/20");
    expect(wrapper.classes()).toContain("text-on-surface");
  });
});
