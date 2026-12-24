import { mount, flushPromises } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import UserFormView from "../UserFormView.vue";
import userService from "../../../services/userService";
import { useAuthStore } from "../../../stores/auth";
import {
  clickNavbarAction,
  installNavbarTargets,
  navbarActionTitles,
  removeNavbarTargets,
} from "../../__tests__/navbarTargets";

const { push, back, route } = vi.hoisted(() => ({
  push: vi.fn(),
  back: vi.fn(),
  route: { query: {} },
}));

vi.mock("vue-router", () => ({
  useRouter: () => ({ push, back }),
  useRoute: () => route,
}));
vi.mock("../../../services/userService");

const MODULES = [
  { key: "invoices", label: "Invoices", granted: true },
  { key: "bills", label: "Bills", granted: true },
];

const EXISTING_USER = {
  id: 5,
  username: "ada",
  email: "ada@example.com",
  is_admin: false,
  is_active: true,
  permissions: ["invoices"],
  approval_limit: "1000.0000",
};

let mountedWrappers = [];

const mountForm = async ({ isAdmin = true } = {}) => {
  const pinia = createPinia();
  setActivePinia(pinia);
  const authStore = useAuthStore();
  authStore.user = { username: "root", is_admin: isAdmin };

  userService.getPermissions.mockResolvedValue({ data: { modules: MODULES } });
  userService.getUsers.mockResolvedValue({ data: [EXISTING_USER] });
  userService.createUser.mockResolvedValue({ data: EXISTING_USER });
  userService.updateUser.mockResolvedValue({ data: EXISTING_USER });

  const wrapper = mount(UserFormView, { global: { plugins: [pinia] } });
  mountedWrappers.push(wrapper);
  await flushPromises();
  return wrapper;
};

const submit = async (wrapper) => {
  await wrapper.find("form").trigger("submit");
  await flushPromises();
};

describe("UserFormView.vue", () => {
  beforeEach(() => {
    // The view puts its Save and Cancel in the header, which is a teleport target
    // rather than part of the view's own markup.
    installNavbarTargets();
    vi.resetAllMocks();
    route.query = {};
  });

  afterEach(() => {
    // Unmount before the targets go: a component still teleporting into a removed
    // target patches a node that is no longer there.
    mountedWrappers.forEach((wrapper) => wrapper.unmount());
    mountedWrappers = [];
    removeNavbarTargets();
  });

  it("offers a checkbox per module the API names", async () => {
    const wrapper = await mountForm();

    expect(wrapper.find("#module-invoices").exists()).toBe(true);
    expect(wrapper.find("#module-bills").exists()).toBe(true);
    expect(wrapper.text()).toContain("Invoices");
  });

  it("sends the modules and the approval limit that were chosen", async () => {
    const wrapper = await mountForm();

    await wrapper.find("#module-bills").trigger("change");
    await wrapper.find("#username").setValue("ada");
    await wrapper.find("#email").setValue("ada@example.com");
    await wrapper.find("#password").setValue("secret123");
    await wrapper.find("#approval_limit").setValue("1000");
    await submit(wrapper);

    expect(userService.createUser).toHaveBeenCalledWith(
      expect.objectContaining({
        username: "ada",
        email: "ada@example.com",
        password: "secret123",
        permissions: ["invoices"],
        approval_limit: "1000",
      }),
    );
    expect(push).toHaveBeenCalledWith("/settings/users");
  });

  it("sends null for an account with no restriction and no limit", async () => {
    const wrapper = await mountForm();

    await wrapper.find("#username").setValue("ada");
    await wrapper.find("#email").setValue("ada@example.com");
    await wrapper.find("#password").setValue("secret123");
    await submit(wrapper);

    const payload = userService.createUser.mock.calls[0][0];
    // `null` is "every module" and "no limit", which is what the API stores.
    expect(payload.permissions).toBeNull();
    expect(payload.approval_limit).toBeNull();
  });

  it("edits an existing account, keeping its password unless a new one is typed", async () => {
    route.query = { user: "5" };
    const wrapper = await mountForm();

    expect(wrapper.find("h2").text()).toBe("Edit User");
    expect(wrapper.find("#username").element.value).toBe("ada");
    // A restricted account shows only the modules it was granted.
    expect(wrapper.find("#module-invoices").element.checked).toBe(true);
    expect(wrapper.find("#module-bills").element.checked).toBe(false);
    expect(wrapper.find("#approval_limit").element.value).toBe("1000");

    await submit(wrapper);

    expect(userService.updateUser).toHaveBeenCalledWith(
      5,
      expect.objectContaining({
        username: "ada",
        permissions: ["invoices"],
        approval_limit: "1000",
      }),
    );
    // A blank password is "leave it alone", so the key is not sent at all.
    expect(userService.updateUser.mock.calls[0][1]).not.toHaveProperty(
      "password",
    );
    expect(userService.createUser).not.toHaveBeenCalled();
  });

  it("sends a new password when one is typed on an edit", async () => {
    route.query = { user: "5" };
    const wrapper = await mountForm();

    await wrapper.find("#password").setValue("brand-new-secret");
    await submit(wrapper);

    expect(userService.updateUser.mock.calls[0][1]).toMatchObject({
      password: "brand-new-secret",
    });
  });

  it("does not show a member the permission controls at all", async () => {
    const wrapper = await mountForm({ isAdmin: false });

    expect(wrapper.find("#module-invoices").exists()).toBe(false);
    expect(wrapper.find("#module-every").exists()).toBe(false);
    expect(wrapper.find("#approval_limit").exists()).toBe(false);
  });

  it("shows the API's message next to the field it belongs to", async () => {
    const wrapper = await mountForm();

    userService.createUser.mockRejectedValue({
      response: {
        status: 400,
        data: { approval_limit: ["Must be greater than or equal to 0."] },
      },
    });

    await submit(wrapper);

    expect(wrapper.text()).toContain("Must be greater than or equal to 0.");
    expect(push).not.toHaveBeenCalled();
  });

  it("says so when the account being edited no longer exists", async () => {
    route.query = { user: "99" };
    const wrapper = await mountForm();

    expect(wrapper.find('[role="alert"]').text()).toContain(
      "That account no longer exists",
    );
  });

  it("offers Save and Cancel in the header, not at the foot of the form", async () => {
    const wrapper = await mountForm();

    expect(navbarActionTitles()).toEqual(["Save", "Cancel"]);
    expect(wrapper.find('form button[type="submit"]').exists()).toBe(false);

    await wrapper.find("#username").setValue("ada");
    await wrapper.find("#email").setValue("ada@example.com");
    await wrapper.find("#password").setValue("secret123");
    await clickNavbarAction("Save");
    expect(userService.createUser).toHaveBeenCalled();

    await clickNavbarAction("Cancel");
    expect(push).toHaveBeenCalledWith("/settings/users");
  });
});
