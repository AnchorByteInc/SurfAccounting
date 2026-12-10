import { mount } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import TableCard from "../TableCard.vue";

describe("TableCard.vue", () => {
  it("puts the table in its own horizontal scroll region", () => {
    const wrapper = mount(TableCard, {
      slots: { default: '<table class="standard-table"><tbody /></table>' },
    });

    const card = wrapper.find(".card");
    expect(card.exists()).toBe(true);

    const scroll = card.find(".table-scroll");
    expect(scroll.exists()).toBe(true);
    expect(scroll.find("table.standard-table").exists()).toBe(true);
  });

  it("renders a header strip above the table when one is given", () => {
    const wrapper = mount(TableCard, {
      slots: { header: "<h3>Invoice Lines</h3>", default: "<table />" },
    });

    const header = wrapper.find(".table-scroll").element.previousElementSibling;
    expect(header.textContent).toContain("Invoice Lines");
    expect(header.className).toContain("border-b");
  });

  it("keeps footer content outside the scroll region", () => {
    const wrapper = mount(TableCard, {
      slots: { default: "<table />", footer: "<p>Pagination</p>" },
    });

    const scroll = wrapper.find(".table-scroll").element;
    expect(scroll.textContent).not.toContain("Pagination");
    expect(wrapper.text()).toContain("Pagination");
  });
});
