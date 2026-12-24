import { mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { describe, it, expect, vi, beforeEach } from "vitest";
import SettingsView from "../SettingsView.vue";
import { useAuthStore } from "../../../stores/auth";

vi.mock("vue-router", async () => {
  const { h } = await import("vue");
  return {
    RouterLink: {
      name: "RouterLink",
      props: { to: { type: [String, Object], required: true } },
      setup:
        (props, { slots }) =>
        () =>
          h("a", { "data-to": props.to }, slots.default?.()),
    },
  };
});

const mountAs = (user) => {
  const pinia = createPinia();
  setActivePinia(pinia);
  useAuthStore().user = user;

  return mount(SettingsView, { global: { plugins: [pinia] } });
};

const destinations = (wrapper) =>
  wrapper.findAll("a").map((link) => link.attributes("data-to"));

describe("SettingsView.vue", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("offers a member the screens a member may use", () => {
    const wrapper = mountAs({ username: "ada", is_admin: false });

    expect(destinations(wrapper)).toEqual([
      "/settings/accounts",
      "/settings/taxes",
      // Opening the books is a posting, not a configuration change, so it is a
      // member's to do.
      "/settings/opening-balances",
      "/settings/account",
    ]);
  });

  it("offers an administrator everything, including their own account", () => {
    const wrapper = mountAs({ username: "root", is_admin: true });

    expect(destinations(wrapper)).toEqual([
      "/settings/branding",
      "/settings/accounts",
      "/settings/accounting-periods",
      "/settings/taxes",
      "/settings/users",
      "/settings/api-keys",
      "/settings/data-transfer",
      "/settings/opening-balances",
      "/settings/audit-log",
      "/settings/account",
    ]);
  });

  it("sends everyone to the account page that holds their password", () => {
    const wrapper = mountAs({ username: "ada", is_admin: false });

    const account = wrapper
      .findAll(".card")
      .find((card) => card.text().includes("Your Account"));

    expect(account.text()).toContain("Open Account Settings");
  });
});
