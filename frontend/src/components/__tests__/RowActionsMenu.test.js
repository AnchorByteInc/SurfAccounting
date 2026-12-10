import { mount } from "@vue/test-utils";
import { describe, it, expect, vi, afterEach } from "vitest";
import RowActionsMenu from "../RowActionsMenu.vue";

vi.mock("vue-router", () => ({
  RouterLink: {
    props: ["to"],
    template: '<a role="menuitem"><slot /></a>',
  },
}));

// The menu is teleported to the body, so it is queried from the document.
const menuElement = () => document.body.querySelector('[role="menu"]');

const mountMenu = (items) =>
  mount(RowActionsMenu, { props: { items }, attachTo: document.body });

describe("RowActionsMenu.vue", () => {
  afterEach(() => {
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("renders nothing for a row without actions", () => {
    const wrapper = mountMenu([]);

    expect(wrapper.find("button").exists()).toBe(false);
    expect(menuElement()).toBeNull();
  });

  it("opens the menu on click and runs an action item", async () => {
    const onClick = vi.fn();
    const wrapper = mountMenu([
      { label: "Delete", icon: "delete", tone: "error", onClick },
    ]);

    await wrapper.find("button").trigger("click");
    expect(menuElement().textContent).toContain("Delete");

    menuElement().querySelector('[role="menuitem"]').click();
    await wrapper.vm.$nextTick();

    expect(onClick).toHaveBeenCalledTimes(1);
    // Choosing an action closes the menu again.
    expect(menuElement()).toBeNull();
  });

  it("closes the menu on a click outside of it", async () => {
    const wrapper = mountMenu([
      { label: "Print", icon: "print", to: "/print" },
    ]);

    await wrapper.find("button").trigger("click");
    expect(menuElement()).not.toBeNull();

    document.body.click();
    await wrapper.vm.$nextTick();

    expect(menuElement()).toBeNull();
  });
});
