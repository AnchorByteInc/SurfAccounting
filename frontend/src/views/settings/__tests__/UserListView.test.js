import { mount, flushPromises } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import UserListView from "../UserListView.vue";
import userService from "../../../services/userService";
import { useAuthStore } from "../../../stores/auth";

const { push } = vi.hoisted(() => ({ push: vi.fn() }));

vi.mock("vue-router", () => ({
  useRouter: () => ({ push }),
  RouterLink: { template: "<a><slot /></a>" },
}));
vi.mock("../../../services/userService");

const USERS = [
  {
    id: 1,
    username: "root",
    email: "root@example.com",
    is_admin: true,
    is_active: true,
    permissions: null,
    approval_limit: null,
  },
  {
    id: 2,
    username: "ada",
    email: "ada@example.com",
    is_admin: false,
    is_active: true,
    permissions: ["invoices", "bills"],
    approval_limit: "500.0000",
  },
  {
    id: 3,
    username: "grace",
    email: "grace@example.com",
    is_admin: false,
    is_active: false,
    permissions: null,
    approval_limit: null,
  },
];

const mountList = async () => {
  const pinia = createPinia();
  setActivePinia(pinia);
  useAuthStore().user = { username: "root", is_admin: true };

  userService.getUsers.mockResolvedValue({ data: USERS });

  const wrapper = mount(UserListView, { global: { plugins: [pinia] } });
  await flushPromises();
  return wrapper;
};

const rowFor = (wrapper, username) =>
  wrapper.findAll("tbody tr").find((row) => row.text().includes(username));

describe("UserListView.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    // The view teleports its actions into the topnav; the target has to exist
    // before it mounts, exactly as it does in the layout.
    const target = document.createElement("div");
    target.id = "navbar-actions";
    document.body.appendChild(target);
  });

  afterEach(() => {
    document.getElementById("navbar-actions")?.remove();
  });

  it("shows each account's role, its modules and its approval limit", async () => {
    const wrapper = await mountList();

    expect(rowFor(wrapper, "root").text()).toContain("Administrator");
    expect(rowFor(wrapper, "ada").text()).toContain("Member");

    // `null` is every module, and an administrator is never restricted.
    expect(rowFor(wrapper, "root").text()).toContain("All modules");
    expect(rowFor(wrapper, "ada").text()).toContain("2 modules");
    expect(rowFor(wrapper, "grace").text()).toContain("All modules");

    expect(rowFor(wrapper, "ada").text()).toContain("500.00");
    expect(rowFor(wrapper, "grace").text()).toContain("No limit");
  });

  it("opens the form for the account that was picked", async () => {
    const wrapper = await mountList();

    await rowFor(wrapper, "ada").find('button[title="Edit"]').trigger("click");

    expect(push).toHaveBeenCalledWith({
      name: "UserCreate",
      query: { user: 2 },
    });
  });

  it("does not offer to delete the account you are signed in with", async () => {
    const wrapper = await mountList();

    expect(
      rowFor(wrapper, "root")
        .find('button[title="Delete"]')
        .attributes("disabled"),
    ).toBeDefined();
    expect(
      rowFor(wrapper, "ada")
        .find('button[title="Delete"]')
        .attributes("disabled"),
    ).toBeUndefined();
  });

  it("shows the API's sentence when the accounts cannot be read", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    userService.getUsers.mockRejectedValue({
      response: {
        status: 403,
        data: { message: "Only an administrator can do this." },
      },
    });

    const wrapper = mount(UserListView, { global: { plugins: [pinia] } });
    await flushPromises();

    expect(wrapper.find('[role="alert"]').text()).toBe(
      "Only an administrator can do this.",
    );
  });
});
