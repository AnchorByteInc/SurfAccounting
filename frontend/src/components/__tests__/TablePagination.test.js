import { mount } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import TablePagination from "../TablePagination.vue";

const pageButtons = (wrapper) =>
  wrapper.findAll('nav[aria-label="Pagination"] button');

const mountPagination = (currentPage, totalPages) =>
  mount(TablePagination, { props: { currentPage, totalPages } });

describe("TablePagination.vue", () => {
  it("renders nothing when everything fits on one page", () => {
    const wrapper = mountPagination(1, 1);
    expect(wrapper.text()).toBe("");
  });

  it("keeps the phone controls inside their range", async () => {
    const first = mountPagination(1, 3);
    const [previous, next] = first.findAll("button");
    expect(previous.text()).toBe("Previous");
    expect(previous.element.disabled).toBe(true);
    expect(next.element.disabled).toBe(false);

    await next.trigger("click");
    expect(first.emitted("change")).toEqual([[2]]);

    const last = mountPagination(3, 3);
    expect(last.findAll("button")[1].element.disabled).toBe(true);
  });

  it("moves to the page that was clicked", async () => {
    const wrapper = mountPagination(1, 3);

    await pageButtons(wrapper)[2].trigger("click");

    expect(wrapper.emitted("change")).toEqual([[3]]);
  });

  it("marks the current page and ignores a click on it", async () => {
    const wrapper = mountPagination(2, 3);
    const buttons = pageButtons(wrapper);

    expect(buttons[1].attributes("aria-current")).toBe("page");
    expect(buttons[0].attributes("aria-current")).toBeUndefined();

    await buttons[1].trigger("click");
    expect(wrapper.emitted("change")).toBeUndefined();
  });

  it("shortens long result sets instead of overflowing the card", async () => {
    const wrapper = mountPagination(10, 40);
    const labels = pageButtons(wrapper).map((button) => button.text());

    // First and last page, the current one and its neighbours; the gaps are
    // shown as ellipses rather than dozens of buttons.
    expect(labels).toEqual(["1", "9", "10", "11", "40"]);
    expect(wrapper.findAll("nav span").map((span) => span.text())).toEqual([
      "…",
      "…",
    ]);

    await pageButtons(wrapper)[4].trigger("click");
    expect(wrapper.emitted("change")).toEqual([[40]]);
  });
});
