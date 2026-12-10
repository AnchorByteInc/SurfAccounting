import { mount } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import NavbarActions from "../NavbarActions.vue";

vi.mock("vue-router", () => ({
  RouterLink: {
    props: ["to"],
    template: '<a :href="to"><slot /></a>',
  },
}));

// `NavbarActions` decides with a media query whether actions stay inline or
// collapse into the triple-dot menu, so each test pins the viewport width.
const originalMatchMedia = window.matchMedia;

const setViewport = (isDesktop) => {
  window.matchMedia = vi.fn((query) => ({
    matches: isDesktop,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
};

const menuElement = () => document.body.querySelector('[role="menu"]');

const mountActions = (actions) =>
  mount(NavbarActions, { props: { actions }, attachTo: document.body });

const actions = [
  { key: "create", label: "New Invoice", icon: "add", to: "/invoices/new" },
  {
    key: "import",
    label: "Bulk Import",
    icon: "upload_file",
    onClick: vi.fn(),
  },
];

describe("NavbarActions.vue", () => {
  beforeEach(() => setViewport(false));

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    document.body
      .querySelectorAll('[role="menu"]')
      .forEach((menu) => menu.remove());
  });

  it("collapses secondary actions into the triple-dot menu on phones", () => {
    const wrapper = mountActions(actions);

    // Only the primary action stays inline, and as an icon.
    const inline = wrapper.findAll("a, button");
    expect(inline).toHaveLength(2); // the link plus the menu trigger
    expect(wrapper.find("a").attributes("href")).toBe("/invoices/new");
    expect(wrapper.find("a").text()).toBe("add");
    expect(wrapper.find('[aria-haspopup="menu"]').exists()).toBe(true);
  });

  it("opens the collapsed actions from the triple-dot menu", async () => {
    const wrapper = mountActions(actions);

    await wrapper.find('[aria-haspopup="menu"]').trigger("click");
    expect(menuElement().textContent).toContain("Bulk Import");

    menuElement().querySelector('[role="menuitem"]').click();
    await wrapper.vm.$nextTick();

    expect(actions[1].onClick).toHaveBeenCalledTimes(1);
    expect(menuElement()).toBeNull();
  });

  it("shows every action inline with its label on desktop", () => {
    setViewport(true);
    const wrapper = mountActions(actions);

    expect(wrapper.find('[aria-haspopup="menu"]').exists()).toBe(false);
    const items = wrapper.findAll("a, button");
    expect(items).toHaveLength(2);
    expect(items[0].text()).toContain("New Invoice");
    expect(items[1].text()).toContain("Bulk Import");
  });

  it("keeps a single action inline when none is flagged primary", () => {
    const wrapper = mountActions([
      { key: "export", label: "Export PDF", icon: "download", iconOnly: true },
      { key: "print", label: "Print", icon: "print" },
    ]);

    expect(wrapper.findAll("button")).toHaveLength(2); // action + menu trigger
    expect(wrapper.find('[aria-label="Export PDF"]').exists()).toBe(true);
  });

  it("does not run an action that is disabled", async () => {
    setViewport(true);
    const onClick = vi.fn();
    const wrapper = mountActions([
      { key: "save", label: "Save", icon: "save", disabled: true, onClick },
    ]);

    const button = wrapper.find("button");
    expect(button.attributes("disabled")).toBeDefined();

    await button.trigger("click");
    expect(onClick).not.toHaveBeenCalled();
  });

  it("renders nothing without actions or leading content", () => {
    const wrapper = mountActions([]);
    expect(wrapper.find(".pill-nav").exists()).toBe(false);
  });
});
