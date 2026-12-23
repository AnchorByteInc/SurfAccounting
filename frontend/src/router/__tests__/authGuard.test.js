import { describe, it, expect, vi, beforeEach } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { authGuard } from "../index.js";
import setupService from "../../services/setupService";
import { useAuthStore } from "../../stores/auth";

vi.mock("../../services/setupService");
vi.mock("../../services/api", () => ({
  default: { get: vi.fn(), post: vi.fn() },
  refreshSession: vi.fn(),
}));

const setupIsRequired = (required) =>
  setupService.getStatus.mockResolvedValue({
    data: { required, default_username: "admin" },
  });

const signIn = (user) => {
  const authStore = useAuthStore();
  authStore.accessToken = "an-access-token";
  authStore.user = user;
  return authStore;
};

describe("router authGuard", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    setActivePinia(createPinia());
  });

  it("sends an unauthenticated visit to a private screen to the sign-in form", async () => {
    setupIsRequired(false);

    const result = await authGuard({
      name: "Home",
      meta: { requiresAuth: true },
    });

    expect(result).toEqual({ path: "/login" });
  });

  it("lets an unauthenticated visit to the sign-in form through", async () => {
    setupIsRequired(false);

    const result = await authGuard({
      name: "Login",
      meta: { requiresGuest: true },
    });

    expect(result).toBe(true);
  });

  it("sends the sign-in screen to setup while the installation is unclaimed", async () => {
    setupIsRequired(true);

    const result = await authGuard({
      name: "Login",
      meta: { requiresGuest: true },
    });

    expect(result).toEqual({ path: "/setup" });
  });

  it("lets the setup screen through while the installation is unclaimed", async () => {
    setupIsRequired(true);

    const result = await authGuard({
      name: "Setup",
      meta: { requiresGuest: true },
    });

    expect(result).toBe(true);
  });

  it("turns the setup screen away once the installation has been claimed", async () => {
    setupIsRequired(false);

    const result = await authGuard({
      name: "Setup",
      meta: { requiresGuest: true },
    });

    expect(result).toEqual({ path: "/login" });
  });

  it("asks the API who is signed in when the store does not know yet", async () => {
    setupIsRequired(false);
    const authStore = signIn(null);
    const fetchUser = vi
      .spyOn(authStore, "fetchUser")
      .mockImplementation(async () => {
        authStore.user = { username: "ada", is_admin: false };
        return authStore.user;
      });

    const result = await authGuard({
      name: "Home",
      meta: { requiresAuth: true },
    });

    expect(fetchUser).toHaveBeenCalledTimes(1);
    expect(result).toBe(true);
  });

  it("sends a member away from an administrator's screen", async () => {
    setupIsRequired(false);
    signIn({ username: "ada", is_admin: false });

    const result = await authGuard({
      name: "UserList",
      meta: { requiresAuth: true, requiresAdmin: true },
    });

    expect(result).toEqual({ path: "/" });
  });

  it("lets an administrator into an administrator's screen", async () => {
    setupIsRequired(false);
    signIn({ username: "root", is_admin: true });

    const result = await authGuard({
      name: "UserList",
      meta: { requiresAuth: true, requiresAdmin: true },
    });

    expect(result).toBe(true);
  });

  it("asks the API for the setup status once and remembers the answer", async () => {
    setupIsRequired(false);

    await authGuard({ name: "Login", meta: { requiresGuest: true } });
    await authGuard({ name: "Login", meta: { requiresGuest: true } });

    expect(setupService.getStatus).toHaveBeenCalledTimes(1);
  });
});
