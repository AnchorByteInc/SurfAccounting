import { mount, flushPromises } from "@vue/test-utils";
import { describe, it, expect, vi, beforeEach } from "vitest";
import TaxListView from "../TaxListView.vue";
import taxService from "../../../services/taxService";
import { useRouter } from "vue-router";

vi.mock("vue-router", () => ({
  useRouter: vi.fn(() => ({ push: vi.fn() })),
  RouterLink: {
    template: "<a><slot /></a>",
  },
}));

vi.mock("../../../services/taxService");

describe("TaxListView.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    useRouter.mockReturnValue({ push: vi.fn() });
    ["navbar-actions"].forEach((id) => {
      const el = document.createElement("div");
      el.id = id;
      document.body.appendChild(el);
    });
  });

  it("shows a rate to the six decimals the API stores", async () => {
    taxService.getTaxes.mockResolvedValue({
      data: {
        taxes: [
          { id: 1, name: "Ontario HST", rate: "0.08875", is_active: true },
          { id: 2, name: "GST", rate: "0.050000", is_active: true },
        ],
        pages: 1,
        current_page: 1,
      },
    });

    const wrapper = mount(TaxListView);
    await flushPromises();

    // 8.875 % stays 8.875 %: rounding it to 8.87 % is the bug the form fixed.
    expect(wrapper.text()).toContain("8.875%");
    expect(wrapper.text()).toContain("5%");
  });
});
