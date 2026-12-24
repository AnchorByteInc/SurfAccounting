import { mount } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import BaseLayout from "../BaseLayout.vue";

// The layout is drawn inside the router and the store, so both are stubbed: the
// route supplies the page's title and the place it can go back to, and the store
// supplies the profile at the foot of the sidenav.
const { route } = vi.hoisted(() => ({ route: { meta: {} } }));

vi.mock("vue-router", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useRoute: () => route,
  RouterLink: { props: ["to"], template: "<a :href='to'><slot /></a>" },
  RouterView: { template: "<div />" },
}));

vi.mock("../../stores/auth", () => ({
  useAuthStore: () => ({ user: { username: "ada" }, logout: vi.fn() }),
}));

vi.mock("../../services/settingsService", () => ({
  default: { getSettingsList: vi.fn().mockResolvedValue({ data: {} }) },
}));

const mountLayout = () => mount(BaseLayout);

const scrollTo = async (wrapper, y) => {
  Object.defineProperty(window, "scrollY", {
    value: y,
    configurable: true,
    writable: true,
  });
  window.dispatchEvent(new Event("scroll"));
  await wrapper.vm.$nextTick();
};

// The pinned copy of the logo, in the corner of the window.
const pinnedLogo = (wrapper) => wrapper.find(".logo");

describe("BaseLayout.vue", () => {
  beforeEach(() => {
    route.meta = {};
  });

  it("keeps the logo in the corner on a page with nowhere to go back to", async () => {
    const wrapper = mountLayout();

    expect(pinnedLogo(wrapper).classes()).toContain("fixed");

    await scrollTo(wrapper, 400);

    // Still in place: the logo is the way home and the header that carried it has
    // scrolled away.
    expect(pinnedLogo(wrapper).classes()).toContain("translate-x-0");
    expect(pinnedLogo(wrapper).classes()).not.toContain("-translate-x-full");
    expect(pinnedLogo(wrapper).attributes("aria-hidden")).toBeUndefined();
  });

  it("holds the logo in place until the header has scrolled away", async () => {
    route.meta = { pageTitle: "Edit Customer", backPath: "/customers" };
    const wrapper = mountLayout();

    await scrollTo(wrapper, 20);

    expect(pinnedLogo(wrapper).classes()).toContain("translate-x-0");
    expect(pinnedLogo(wrapper).classes()).not.toContain("-translate-x-full");
  });

  it("slides the logo out of the back button's way once the header is gone", async () => {
    route.meta = { pageTitle: "Edit Customer", backPath: "/customers" };
    const wrapper = mountLayout();

    await scrollTo(wrapper, 400);

    expect(pinnedLogo(wrapper).classes()).toContain("-translate-x-full");
    expect(pinnedLogo(wrapper).classes()).toContain("opacity-0");
    // Off screen and behind the back button, so it is not read out either.
    expect(pinnedLogo(wrapper).attributes("aria-hidden")).toBe("true");
  });

  it("brings the logo back when the page is scrolled up again", async () => {
    route.meta = { pageTitle: "Edit Customer", backPath: "/customers" };
    const wrapper = mountLayout();

    await scrollTo(wrapper, 400);
    await scrollTo(wrapper, 0);

    expect(pinnedLogo(wrapper).classes()).toContain("translate-x-0");
    expect(pinnedLogo(wrapper).attributes("aria-hidden")).toBeUndefined();
  });

  it("offers the floating back button only where there is somewhere to go", async () => {
    const withoutBack = mountLayout();
    expect(withoutBack.find(".appear-on-scroll a").exists()).toBe(false);

    route.meta = { pageTitle: "Edit Customer", backPath: "/customers" };
    const withBack = mountLayout();

    expect(withBack.find(".appear-on-scroll a").attributes("href")).toBe(
      "/customers",
    );
  });
});
