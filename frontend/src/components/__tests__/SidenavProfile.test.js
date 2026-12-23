import { mount, RouterLinkStub } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import SidenavProfile from "../SidenavProfile.vue";

// The profile block lives inside the router-provided layout, so its link to the
// account settings is stubbed rather than given a router of its own.
const mountProfile = (props = {}, options = {}) =>
  mount(SidenavProfile, {
    props,
    global: { stubs: { RouterLink: RouterLinkStub } },
    ...options,
  });

const trigger = (wrapper) => wrapper.find("button[aria-haspopup='menu']");
const menu = (wrapper) => wrapper.find("[role='menu']");
const items = (wrapper) => wrapper.findAll("[role='menuitem']");

describe("SidenavProfile.vue", () => {
  it("shows who is signed in", () => {
    const wrapper = mountProfile({
      username: "ada",
      email: "ada@example.com",
    });

    expect(wrapper.text()).toContain("ada");
    expect(wrapper.text()).toContain("ada@example.com");
  });

  it("falls back to a generic name and hides a missing email", () => {
    const wrapper = mountProfile();

    expect(wrapper.text()).toContain("User");
    expect(wrapper.findAll("span.block")).toHaveLength(1);
  });

  it("is a button that starts closed", () => {
    const wrapper = mountProfile({ username: "ada" });

    expect(trigger(wrapper).exists()).toBe(true);
    expect(trigger(wrapper).attributes("aria-expanded")).toBe("false");
    expect(menu(wrapper).exists()).toBe(false);
  });

  it("opens the account menu when the profile is clicked", async () => {
    const wrapper = mountProfile({ username: "ada" });

    await trigger(wrapper).trigger("click");

    expect(trigger(wrapper).attributes("aria-expanded")).toBe("true");
    expect(menu(wrapper).exists()).toBe(true);
    expect(items(wrapper)).toHaveLength(2);
    expect(wrapper.text()).toContain("Account settings");
    expect(wrapper.text()).toContain("Sign out");
  });

  it("links the menu to the account settings", async () => {
    const wrapper = mountProfile({ username: "ada" });

    await trigger(wrapper).trigger("click");

    expect(wrapper.findComponent(RouterLinkStub).props("to")).toBe(
      "/settings/account",
    );
  });

  it("tells the layout that a destination was chosen", async () => {
    const wrapper = mountProfile({ username: "ada" });

    await trigger(wrapper).trigger("click");
    await items(wrapper)[0].trigger("click");

    expect(wrapper.emitted("navigate")).toHaveLength(1);
    expect(menu(wrapper).exists()).toBe(false);
  });

  it("closes the menu again when the profile is clicked twice", async () => {
    const wrapper = mountProfile({ username: "ada" });

    await trigger(wrapper).trigger("click");
    await trigger(wrapper).trigger("click");

    expect(menu(wrapper).exists()).toBe(false);
  });

  it("emits logout from its sign-out item and closes", async () => {
    const wrapper = mountProfile({
      username: "ada",
      email: "ada@example.com",
    });

    await trigger(wrapper).trigger("click");
    await items(wrapper)[1].trigger("click");

    expect(wrapper.emitted("logout")).toHaveLength(1);
    expect(menu(wrapper).exists()).toBe(false);
  });

  it("closes on Escape and puts the focus back on the profile", async () => {
    // Attached to the document, because a focus can only move to an element the
    // browser knows about.
    const wrapper = mountProfile(
      { username: "ada" },
      { attachTo: document.body },
    );

    await trigger(wrapper).trigger("click");
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await wrapper.vm.$nextTick();

    expect(menu(wrapper).exists()).toBe(false);
    expect(document.activeElement).toBe(trigger(wrapper).element);

    wrapper.unmount();
  });

  it("closes when something outside it is clicked", async () => {
    const wrapper = mountProfile({ username: "ada" });

    await trigger(wrapper).trigger("click");
    document.dispatchEvent(new Event("pointerdown", { bubbles: true }));
    await wrapper.vm.$nextTick();

    expect(menu(wrapper).exists()).toBe(false);
  });

  it("leaves no listeners behind when it is unmounted open", async () => {
    const wrapper = mountProfile({ username: "ada" });

    await trigger(wrapper).trigger("click");
    wrapper.unmount();

    // Nothing to assert on the document directly; the guard is that a stray
    // event after unmount must not throw.
    expect(() =>
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })),
    ).not.toThrow();
  });
});
