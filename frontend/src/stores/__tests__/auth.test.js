import { describe, it, expect, vi, beforeEach } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import api from "../../services/api";
import { useAuthStore } from "../auth";

vi.mock("../../services/api", () => ({
  default: { get: vi.fn(), post: vi.fn() },
  refreshSession: vi.fn(),
}));

const signedIn = {
  access_token: "an-access-token",
  refresh_token: "a-refresh-token",
  user: { id: 1, username: "ada", email: "ada@example.com", is_admin: true },
};

describe("auth store", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    setActivePinia(createPinia());
  });

  it("stores both tokens and the user on sign-in", async () => {
    api.post.mockResolvedValue({ data: signedIn });
    const authStore = useAuthStore();

    await authStore.login("ada", "a-long-enough-password");

    expect(api.post).toHaveBeenCalledWith("/auth/login", {
      username: "ada",
      password: "a-long-enough-password",
    });
    expect(authStore.accessToken).toBe("an-access-token");
    expect(authStore.refreshToken).toBe("a-refresh-token");
    expect(authStore.user).toEqual(signedIn.user);
    expect(authStore.isAuthenticated).toBe(true);
    expect(authStore.isAdmin).toBe(true);

    // The access token keeps its original key, so anything that still reads it
    // keeps working; the refresh token sits beside it.
    expect(localStorage.getItem("token")).toBe("an-access-token");
    expect(localStorage.getItem("refresh_token")).toBe("a-refresh-token");
  });

  it("is not an administrator unless the API says so", async () => {
    api.post.mockResolvedValue({
      data: { ...signedIn, user: { username: "ada", is_admin: false } },
    });
    const authStore = useAuthStore();

    await authStore.login("ada", "a-long-enough-password");

    expect(authStore.isAdmin).toBe(false);
  });

  it("surfaces the reason a sign-in was refused", async () => {
    api.post.mockRejectedValue({
      response: {
        status: 429,
        data: {
          message:
            "This account is locked after too many failed attempts. Try again shortly.",
        },
      },
    });
    const authStore = useAuthStore();

    await expect(authStore.login("ada", "wrong")).rejects.toThrow(
      "This account is locked after too many failed attempts. Try again shortly.",
    );
    expect(authStore.isAuthenticated).toBe(false);
  });

  it("reports a disabled account in the API's own words", async () => {
    api.post.mockRejectedValue({
      response: { status: 403, data: { msg: "User account is disabled" } },
    });
    const authStore = useAuthStore();

    await expect(
      authStore.login("ada", "a-long-enough-password"),
    ).rejects.toThrow("User account is disabled");
  });

  it("reads the signed-in identity from /auth/me", async () => {
    api.get.mockResolvedValue({ data: { username: "ada", is_admin: true } });
    const authStore = useAuthStore();

    await authStore.fetchUser();

    expect(api.get).toHaveBeenCalledWith("/auth/me");
    expect(authStore.user).toEqual({ username: "ada", is_admin: true });
    expect(authStore.isAdmin).toBe(true);
  });

  it("ends the session on the server and clears it locally", async () => {
    api.post.mockResolvedValue({ data: { message: "Signed out." } });
    const authStore = useAuthStore();
    authStore.setSession("an-access-token", "a-refresh-token", signedIn.user);

    await authStore.logout();

    expect(api.post).toHaveBeenCalledWith("/auth/logout", {
      refresh_token: "a-refresh-token",
    });
    expect(authStore.user).toBeNull();
    expect(authStore.accessToken).toBeNull();
    expect(authStore.refreshToken).toBeNull();
    expect(authStore.isAuthenticated).toBe(false);
    expect(localStorage.getItem("token")).toBeNull();
    expect(localStorage.getItem("refresh_token")).toBeNull();
  });

  it("still clears the session when the sign-out request fails", async () => {
    api.post.mockRejectedValue(new Error("network down"));
    const authStore = useAuthStore();
    authStore.setSession("an-access-token", "a-refresh-token", signedIn.user);

    await authStore.logout();

    expect(authStore.isAuthenticated).toBe(false);
    expect(localStorage.getItem("token")).toBeNull();
  });

  it("stores the pair a password change hands back", async () => {
    api.post.mockResolvedValue({
      data: {
        message: "Password changed.",
        access_token: "new-access",
        refresh_token: "new-refresh",
      },
    });
    const authStore = useAuthStore();
    authStore.setSession("an-access-token", "a-refresh-token", signedIn.user);

    const result = await authStore.changePassword("old", "new-long-password");

    expect(api.post).toHaveBeenCalledWith("/auth/change-password", {
      current_password: "old",
      new_password: "new-long-password",
    });
    expect(result.message).toBe("Password changed.");
    expect(authStore.accessToken).toBe("new-access");
    expect(localStorage.getItem("refresh_token")).toBe("new-refresh");
  });

  it("caches the setup status and forgets it once setup completes", async () => {
    api.get.mockResolvedValue({
      data: { required: true, default_username: "admin" },
    });
    const authStore = useAuthStore();

    expect(await authStore.checkSetup()).toBe(true);
    expect(await authStore.checkSetup()).toBe(true);
    expect(api.get).toHaveBeenCalledTimes(1);
    expect(authStore.setupRequired).toBe(true);
    expect(authStore.setupDefaultUsername).toBe("admin");

    authStore.markSetupComplete();

    expect(authStore.setupRequired).toBe(false);
  });
});
