import { mount, RouterLinkStub } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import SidenavProfile from "../SidenavProfile.vue";

// The profile block lives inside the router-provided layout, so the link to the
// password screen is stubbed rather than given a router of its own.
const mountProfile = (props = {}) =>
  mount(SidenavProfile, {
    props,
    global: { stubs: { RouterLink: RouterLinkStub } },
  });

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
    expect(wrapper.findAll("p")).toHaveLength(1);
  });

  it("links to the screen where the password can be changed", () => {
    const wrapper = mountProfile({ username: "ada" });

    expect(wrapper.findComponent(RouterLinkStub).props("to")).toBe(
      "/settings/password",
    );
    expect(wrapper.text()).toContain("Change password");
  });

  it("emits logout from its sign-out button", async () => {
    const wrapper = mountProfile({
      username: "ada",
      email: "ada@example.com",
    });

    await wrapper.find("button").trigger("click");

    expect(wrapper.emitted("logout")).toHaveLength(1);
  });
});
