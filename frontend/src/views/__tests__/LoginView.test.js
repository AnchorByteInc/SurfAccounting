import { mount, flushPromises } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import { describe, it, expect, vi, beforeEach } from "vitest";
import LoginView from "../LoginView.vue";
import { useAuthStore } from "../../stores/auth";
import { useRouter } from "vue-router";

const mockPush = vi.fn();
vi.mock("vue-router", async () => {
  const { h } = await import("vue");
  return {
    useRouter: vi.fn(() => ({
      push: mockPush,
    })),
    useRoute: vi.fn(() => ({
      query: {},
    })),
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

const mountView = () =>
  mount(LoginView, {
    global: {
      plugins: [createTestingPinia({ createSpy: vi.fn })],
    },
  });

describe("LoginView.vue", () => {
  beforeEach(() => {
    mockPush.mockClear();
    sessionStorage.clear();
    window.history.replaceState(null, "", "/login");
  });

  it("should render the login form correctly", () => {
    const wrapper = mountView();
    expect(wrapper.find("h2").text()).toBe("Welcome back");
    expect(wrapper.find("input#username").exists()).toBe(true);
    expect(wrapper.find("input#password").exists()).toBe(true);
    expect(wrapper.find('button[type="submit"]').text()).toBe("Sign in");
  });

  it("should call login on form submit", async () => {
    const wrapper = mountView();
    const authStore = useAuthStore();

    await wrapper.find("input#username").setValue("testadmin");
    await wrapper.find("input#password").setValue("testpass");
    await wrapper.find("form").trigger("submit.prevent");

    expect(authStore.login).toHaveBeenCalledWith("testadmin", "testpass");
  });

  it("should redirect to home on successful login", async () => {
    const wrapper = mountView();
    const authStore = useAuthStore();
    const router = useRouter();

    // Mock successful login
    authStore.login = vi.fn().mockResolvedValue();

    await wrapper.find("input#username").setValue("testadmin");
    await wrapper.find("input#password").setValue("testpass");
    await wrapper.find("form").trigger("submit.prevent");

    await flushPromises();

    expect(authStore.login).toHaveBeenCalled();
    expect(router.push).toHaveBeenCalledWith("/");
  });

  it("should show the reason the API gave for a failed login", async () => {
    const wrapper = mountView();
    const authStore = useAuthStore();

    // The store rejects with the API's own sentence, not a blanket one.
    authStore.login = vi
      .fn()
      .mockRejectedValue(new Error("Bad username or password"));

    await wrapper.find("input#username").setValue("testadmin");
    await wrapper.find("input#password").setValue("wrongpass");
    await wrapper.find("form").trigger("submit.prevent");

    // Wait for async operations
    await flushPromises();

    expect(wrapper.find(".text-error").exists()).toBe(true);
    expect(wrapper.find(".text-error").text()).toBe("Bad username or password");
  });

  it("reads the reset token from the URL fragment and wipes it from the address bar", async () => {
    window.history.replaceState(null, "", "/login#token=reset-token-value");

    const wrapper = mountView();
    await flushPromises();

    // The fragment, not the query string: it is never sent to a server.
    expect(wrapper.find("input#newPassword").exists()).toBe(true);
    expect(window.location.hash).toBe("");
  });

  it("only offers the setup screen while the installation is unclaimed", async () => {
    const wrapper = mountView();
    const authStore = useAuthStore();

    expect(wrapper.text()).not.toContain("Set up this installation");

    authStore.setupStatus = { required: true, default_username: "admin" };
    await flushPromises();

    expect(wrapper.text()).toContain("Set up this installation");
  });

  it("shows the message the previous screen parked for it", async () => {
    sessionStorage.setItem(
      "session_notice",
      "Your password changed, so this session ended. Sign in again.",
    );

    const wrapper = mountView();
    await flushPromises();

    expect(wrapper.text()).toContain(
      "Your password changed, so this session ended. Sign in again.",
    );
    // Shown once: reading it takes it away.
    expect(sessionStorage.getItem("session_notice")).toBeNull();
  });
});
