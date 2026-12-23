import { mount, flushPromises } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { describe, it, expect, vi, beforeEach } from "vitest";
import SetupView from "../SetupView.vue";
import setupService from "../../services/setupService";
import { useAuthStore } from "../../stores/auth";

const { push, replace } = vi.hoisted(() => ({
  push: vi.fn(),
  replace: vi.fn(),
}));

vi.mock("vue-router", async () => {
  const { h } = await import("vue");
  return {
    useRouter: () => ({ push, replace }),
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

vi.mock("../../services/setupService");

const mountView = async (
  status = { required: true, default_username: "admin" },
) => {
  setupService.getStatus.mockResolvedValue({ data: status });

  const pinia = createPinia();
  setActivePinia(pinia);

  const wrapper = mount(SetupView, { global: { plugins: [pinia] } });
  await flushPromises();
  return wrapper;
};

const fillIn = async (wrapper, { password, confirmation }) => {
  await wrapper.find("input#email").setValue("owner@example.com");
  await wrapper.find("input#password").setValue(password);
  await wrapper.find("input#confirmation").setValue(confirmation);
};

const submit = async (wrapper) => {
  await wrapper.find("form").trigger("submit");
  await flushPromises();
};

describe("SetupView.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it("pre-fills the default username and asks for the account details", async () => {
    const wrapper = await mountView();

    expect(wrapper.find("h2").text()).toBe("Set up Surf Accounting");
    expect(wrapper.find("input#username").element.value).toBe("admin");
    expect(wrapper.find("input#email").exists()).toBe(true);
    expect(wrapper.find("input#password").exists()).toBe(true);
    expect(wrapper.find("input#confirmation").exists()).toBe(true);
    expect(wrapper.find('button[type="submit"]').text()).toBe(
      "Create administrator",
    );
  });

  it("refuses a confirmation that does not match, without calling the API", async () => {
    const wrapper = await mountView();

    await fillIn(wrapper, {
      password: "a-long-enough-password",
      confirmation: "a-different-password",
    });
    await submit(wrapper);

    expect(setupService.complete).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("The passwords do not match.");
  });

  it("refuses a password shorter than the policy allows", async () => {
    const wrapper = await mountView();

    await fillIn(wrapper, { password: "short", confirmation: "short" });
    await submit(wrapper);

    expect(setupService.complete).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain(
      "The password must be at least 12 characters long.",
    );
  });

  it("creates the administrator and goes to the sign-in screen", async () => {
    const wrapper = await mountView();
    setupService.complete.mockResolvedValue({
      data: {
        user: { username: "admin" },
        message: "Setup complete. Sign in with the password you chose.",
      },
    });

    await fillIn(wrapper, {
      password: "a-long-enough-password",
      confirmation: "a-long-enough-password",
    });
    await submit(wrapper);

    expect(setupService.complete).toHaveBeenCalledWith({
      username: "admin",
      email: "owner@example.com",
      password: "a-long-enough-password",
    });
    expect(push).toHaveBeenCalledWith("/login");

    // The cached "required" would otherwise send the next navigation back here.
    const authStore = useAuthStore();
    expect(authStore.setupRequired).toBe(false);
  });

  it("shows the reason the API refused the account", async () => {
    const wrapper = await mountView();
    setupService.complete.mockRejectedValue({
      response: {
        status: 400,
        data: {
          message: "That password is too common. Choose something else.",
        },
      },
    });

    await fillIn(wrapper, {
      password: "password1234",
      confirmation: "password1234",
    });
    await submit(wrapper);

    expect(wrapper.text()).toContain(
      "That password is too common. Choose something else.",
    );
    expect(push).not.toHaveBeenCalled();
  });

  it("turns a claimed installation away from the setup screen", async () => {
    await mountView({ required: false, default_username: "admin" });

    expect(replace).toHaveBeenCalledWith("/login");
  });
});
