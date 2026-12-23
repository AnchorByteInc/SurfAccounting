import { mount, flushPromises } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { describe, it, expect, vi, beforeEach } from "vitest";
import ApiKeyFormView from "../ApiKeyFormView.vue";
import apiKeyService from "../../../services/apiKeyService";
import { useNewApiKeyStore } from "../../../stores/newApiKey";

const { push, back } = vi.hoisted(() => ({
  push: vi.fn(),
  back: vi.fn(),
}));

vi.mock("vue-router", () => ({ useRouter: () => ({ push, back }) }));
vi.mock("../../../services/apiKeyService");

const mountView = () => {
  const pinia = createPinia();
  setActivePinia(pinia);
  return mount(ApiKeyFormView, { global: { plugins: [pinia] } });
};

const checkboxes = (wrapper) => wrapper.findAll('input[type="checkbox"]');

const submit = async (wrapper) => {
  await wrapper.find("form").trigger("submit");
  await flushPromises();
};

describe("ApiKeyFormView.vue", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    setActivePinia(createPinia());
  });

  it("mints a read-only key unless write is asked for", async () => {
    apiKeyService.createApiKey.mockResolvedValue({
      data: { id: 1, name: "MCP", key: "sk_0123456789" },
    });
    const wrapper = mountView();

    await wrapper.find("input#name").setValue("MCP");
    await submit(wrapper);

    expect(apiKeyService.createApiKey).toHaveBeenCalledWith({
      name: "MCP",
      scopes: ["read"],
    });
  });

  it("adds the write scope when it is ticked", async () => {
    apiKeyService.createApiKey.mockResolvedValue({
      data: { id: 1, name: "MCP", key: "sk_0123456789" },
    });
    const wrapper = mountView();

    expect(checkboxes(wrapper)).toHaveLength(2);
    await checkboxes(wrapper)[1].setValue(true);
    await wrapper.find("input#name").setValue("MCP");
    await submit(wrapper);

    expect(apiKeyService.createApiKey).toHaveBeenCalledWith({
      name: "MCP",
      scopes: ["read", "write"],
    });
  });

  it("hands the new key to the list in memory, never in the URL", async () => {
    apiKeyService.createApiKey.mockResolvedValue({
      data: { id: 1, name: "MCP", key: "sk_0123456789" },
    });
    const wrapper = mountView();

    await wrapper.find("input#name").setValue("MCP");
    await submit(wrapper);

    expect(push).toHaveBeenCalledWith("/settings/api-keys");
    expect(useNewApiKeyStore().takeKey()).toBe("sk_0123456789");
  });

  it("shows the reason the API refused to create the key", async () => {
    apiKeyService.createApiKey.mockRejectedValue({
      response: {
        status: 403,
        data: { message: "Only an administrator can do this." },
      },
    });
    const wrapper = mountView();

    await wrapper.find("input#name").setValue("MCP");
    await submit(wrapper);

    expect(wrapper.text()).toContain("Only an administrator can do this.");
    expect(push).not.toHaveBeenCalled();
  });
});
