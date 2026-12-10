import { mount } from "@vue/test-utils";
import { describe, it, expect } from "vitest";
import SidenavProfile from "../SidenavProfile.vue";

describe("SidenavProfile.vue", () => {
  it("shows who is signed in", () => {
    const wrapper = mount(SidenavProfile, {
      props: { username: "ada", email: "ada@example.com" },
    });

    expect(wrapper.text()).toContain("ada");
    expect(wrapper.text()).toContain("ada@example.com");
  });

  it("falls back to a generic name and hides a missing email", () => {
    const wrapper = mount(SidenavProfile);

    expect(wrapper.text()).toContain("User");
    expect(wrapper.findAll("p")).toHaveLength(1);
  });

  it("emits logout from its sign-out button", async () => {
    const wrapper = mount(SidenavProfile, {
      props: { username: "ada", email: "ada@example.com" },
    });

    await wrapper.find("button").trigger("click");

    expect(wrapper.emitted("logout")).toHaveLength(1);
  });
});
