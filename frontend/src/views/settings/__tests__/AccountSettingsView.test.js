import { mount, RouterLinkStub } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { describe, it, expect, vi, beforeEach } from "vitest";
import AccountSettingsView from "../AccountSettingsView.vue";
import { useAuthStore } from "../../../stores/auth";

const push = vi.fn();

vi.mock("vue-router", () => ({
  useRouter: () => ({ push, back: vi.fn() }),
}));

const mountAs = (user) => {
  const pinia = createPinia();
  setActivePinia(pinia);
  const authStore = useAuthStore();
  authStore.user = user;
  // The page re-reads the account on mount; a stub keeps that out of the test.
  authStore.fetchUser = vi.fn().mockResolvedValue(user);
  authStore.logout = vi.fn().mockResolvedValue();

  return {
    authStore,
    wrapper: mount(AccountSettingsView, {
      global: { plugins: [pinia], stubs: { RouterLink: RouterLinkStub } },
    }),
  };
};

const cardWith = (wrapper, text) =>
  wrapper.findAll(".card").find((card) => card.text().includes(text));

describe("AccountSettingsView.vue", () => {
  beforeEach(() => {
    push.mockClear();
    setActivePinia(createPinia());
  });

  it("names the account it is showing", () => {
    const { wrapper } = mountAs({
      username: "ada",
      email: "ada@example.com",
      is_admin: false,
    });

    expect(wrapper.text()).toContain("ada");
    expect(wrapper.text()).toContain("ada@example.com");
  });

  it("shows the role, the status and the timestamps", () => {
    const { wrapper } = mountAs({
      username: "root",
      is_admin: true,
      is_active: true,
      created_at: "2026-01-15T09:00:00",
      last_login_at: "2026-03-02T14:05:00",
    });

    expect(wrapper.text()).toContain("Administrator");
    expect(wrapper.text()).toContain("Active");
    expect(wrapper.text()).toContain("Member since");
    expect(wrapper.text()).toContain("Last sign-in");
    expect(wrapper.text()).toContain("2026");
  });

  it("calls a member a member and a disabled account disabled", () => {
    const { wrapper } = mountAs({
      username: "ada",
      is_admin: false,
      is_active: false,
    });

    const role = wrapper.findAll("dd").map((value) => value.text());

    expect(role[0]).toBe("Member");
    expect(role[1]).toBe("Disabled");
    expect(wrapper.text()).not.toContain("Administrator");
  });

  it("holds the password form", () => {
    const { wrapper } = mountAs({ username: "ada" });

    const password = cardWith(wrapper, "Password");

    expect(password.find("input#current_password").exists()).toBe(true);
    expect(password.find("input#new_password").exists()).toBe(true);
    expect(password.find("input#confirm_password").exists()).toBe(true);
  });

  it("explains what signing out does and signs out from here", async () => {
    const { wrapper, authStore } = mountAs({ username: "ada" });

    const signOut = cardWith(wrapper, "Sign out");
    expect(signOut.text()).toContain("ends the session in this browser");

    await signOut.find("button").trigger("click");

    expect(authStore.logout).toHaveBeenCalled();
    expect(push).toHaveBeenCalledWith("/login");
  });

  it("re-reads the account when it opens", () => {
    const { authStore } = mountAs({ username: "ada" });

    expect(authStore.fetchUser).toHaveBeenCalled();
  });

  it("still renders when the account cannot be re-read", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const authStore = useAuthStore();
    authStore.user = { username: "ada" };
    authStore.fetchUser = vi.fn().mockRejectedValue(new Error("session ended"));

    const wrapper = mount(AccountSettingsView, {
      global: { plugins: [pinia], stubs: { RouterLink: RouterLinkStub } },
    });
    await wrapper.vm.$nextTick();

    expect(wrapper.text()).toContain("ada");
  });
});
