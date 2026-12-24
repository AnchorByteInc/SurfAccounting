import { mount } from "@vue/test-utils";
import { describe, it, expect, vi, afterEach } from "vitest";
import FormAlert from "../FormAlert.vue";

const mountAlert = (props = {}) =>
  mount(FormAlert, { props: { message: "Something went wrong.", ...props } });

describe("FormAlert.vue", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders nothing when there is no message", () => {
    expect(mountAlert({ message: "" }).find('[role="alert"]').exists()).toBe(
      false,
    );
    expect(mountAlert({ message: null }).find('[role="alert"]').exists()).toBe(
      false,
    );
  });

  it("announces an error with its icon and message", () => {
    const wrapper = mountAlert({ tone: "error" });

    const alert = wrapper.find('[role="alert"]');
    expect(alert.exists()).toBe(true);
    expect(alert.text()).toContain("Something went wrong.");
    expect(alert.text()).toContain("error_outline");
  });

  it("uses a status role for a message that is not a failure", () => {
    const wrapper = mountAlert({
      tone: "success",
      message: "Quote QUO-0001 was saved.",
    });

    expect(wrapper.find('[role="status"]').exists()).toBe(true);
    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("Quote QUO-0001 was saved.");
  });

  it("takes the caller's own heading when it is given one", () => {
    const wrapper = mountAlert({ title: "Could not delete" });

    expect(wrapper.text()).toContain("Could not delete");
  });

  it("lets the reader dismiss it", async () => {
    const wrapper = mountAlert();

    await wrapper.find('button[title="Dismiss"]').trigger("click");

    expect(wrapper.emitted("dismiss")).toHaveLength(1);
  });

  it("brings itself into view when a message arrives", async () => {
    const wrapper = mount(FormAlert, { props: { message: "" } });

    // jsdom does not implement `scrollIntoView`, so the banner only calls it when
    // the environment provides one.
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;

    await wrapper.setProps({ message: "The API refused the save." });
    await wrapper.vm.$nextTick();
    await wrapper.vm.$nextTick();

    expect(scrollIntoView).toHaveBeenCalledWith({
      behavior: "smooth",
      block: "nearest",
    });

    delete Element.prototype.scrollIntoView;
  });
});
