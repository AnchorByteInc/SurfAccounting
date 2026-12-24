import { mount } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import NavbarActions from "../NavbarActions.vue";

vi.mock("vue-router", () => ({
  RouterLink: {
    props: ["to"],
    template: '<a :href="to"><slot /></a>',
  },
}));

// `NavbarActions` decides with a media query how many secondary actions stay in
// the bar, so each test pins the viewport width.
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

  it("leads with the primary action and its label, and folds the rest away on phones", () => {
    const wrapper = mountActions([
      {
        key: "save",
        label: "Save",
        icon: "save",
        primary: true,
        onClick: vi.fn(),
      },
      { key: "print", label: "Print", icon: "print", to: "/x/print" },
    ]);

    // The primary action is first and says what it does; the secondary action is
    // behind the triple-dot menu, which is last.
    const inline = wrapper.findAll("button, a");
    expect(inline).toHaveLength(2); // Save plus the menu trigger
    expect(inline[0].text()).toContain("Save");
    expect(wrapper.find('[aria-haspopup="menu"]').exists()).toBe(true);
  });

  it("keeps a labelled secondary action beside the primary one", () => {
    const wrapper = mountActions([
      { key: "save", label: "Save", icon: "save", primary: true },
      { key: "cancel", label: "Cancel", icon: "close", showLabel: true },
    ]);

    const labels = wrapper.findAll("button, a").map((item) => item.text());
    expect(labels[0]).toContain("Save");
    expect(labels[1]).toContain("Cancel");
    // Nothing is left to fold away, so there is no triple-dot menu.
    expect(wrapper.find('[aria-haspopup="menu"]').exists()).toBe(false);
  });

  it("opens the collapsed actions from the triple-dot menu", async () => {
    const wrapper = mountActions([
      { key: "save", label: "Save", icon: "save", primary: true },
      ...actions.slice(1),
    ]);

    await wrapper.find('[aria-haspopup="menu"]').trigger("click");
    expect(menuElement().textContent).toContain("Bulk Import");

    menuElement().querySelector('[role="menuitem"]').click();
    await wrapper.vm.$nextTick();

    expect(actions[1].onClick).toHaveBeenCalledTimes(1);
    expect(menuElement()).toBeNull();
  });

  it("adds up to two icon-only actions beside the labelled ones on desktop", () => {
    setViewport(true);
    const wrapper = mountActions([
      { key: "save", label: "Save", icon: "save", primary: true },
      { key: "cancel", label: "Cancel", icon: "close", showLabel: true },
      { key: "print", label: "Print", icon: "print" },
      { key: "pdf", label: "Download PDF", icon: "picture_as_pdf" },
      { key: "delete", label: "Delete", icon: "delete" },
    ]);

    const items = wrapper.findAll("button, a");
    // Save, Cancel, Print, PDF and the menu trigger — the delete is folded away.
    expect(items).toHaveLength(5);
    expect(items[0].text()).toContain("Save");
    expect(items[1].text()).toContain("Cancel");
    // An icon-only action carries its label as its accessible name only.
    expect(items[2].text()).toBe("print");
    expect(items[2].attributes("title")).toBe("Print");
    expect(wrapper.find('[aria-haspopup="menu"]').exists()).toBe(true);
  });

  it("keeps a single action inline when none is flagged primary", () => {
    const wrapper = mountActions([
      { key: "export", label: "Export PDF", icon: "download" },
      { key: "print", label: "Print", icon: "print" },
    ]);

    expect(wrapper.findAll("button, a")).toHaveLength(2); // action + menu trigger
    expect(wrapper.find('[aria-label="Export PDF"]').exists()).toBe(true);
  });

  it("keeps a menu-only action out of the bar even when there is room", () => {
    setViewport(true);
    const wrapper = mountActions([
      { key: "add", label: "Add Customer", icon: "add", primary: true },
      {
        key: "bulk-import",
        label: "Bulk Import",
        icon: "upload_file",
        menuOnly: true,
      },
    ]);

    // A technical step such as an import does not earn a permanent place beside
    // the action the screen is for, so it is only ever in the triple-dot menu.
    const items = wrapper.findAll("button, a");
    expect(items).toHaveLength(2); // Add Customer plus the menu trigger
    expect(items[0].text()).toContain("Add Customer");
    expect(wrapper.find('[aria-haspopup="menu"]').exists()).toBe(true);
  });

  it("gives a screen whose only action is menu-only the triple-dot menu alone", async () => {
    setViewport(true);
    const onClick = vi.fn();
    const wrapper = mountActions([
      {
        key: "export-csv",
        label: "Export CSV",
        icon: "download",
        menuOnly: true,
        onClick,
      },
    ]);

    // A menu-only action is never promoted to lead the bar, even when it is the
    // only one: the export is not the screen's primary action, so what is left is
    // the triple-dot trigger and nothing beside it.
    const items = wrapper.findAll("button, a");
    expect(items).toHaveLength(1);
    expect(wrapper.find('[aria-label="Export CSV"]').exists()).toBe(false);
    expect(wrapper.find('[aria-haspopup="menu"]').exists()).toBe(true);

    await wrapper.find('[aria-haspopup="menu"]').trigger("click");
    expect(menuElement().textContent).toContain("Export CSV");

    menuElement().querySelector('[role="menuitem"]').click();
    await wrapper.vm.$nextTick();
    expect(onClick).toHaveBeenCalledTimes(1);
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

  it("renders nothing without actions", () => {
    const wrapper = mountActions([]);
    expect(wrapper.find(".pill-nav").exists()).toBe(false);
  });
});
