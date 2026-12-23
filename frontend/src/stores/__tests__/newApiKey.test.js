import { describe, it, expect, beforeEach } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { useNewApiKeyStore } from "../newApiKey";

describe("new API key store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("hands the key over exactly once and then forgets it", () => {
    const store = useNewApiKeyStore();

    store.setKey("sk_0123456789");

    expect(store.hasKey).toBe(true);
    expect(store.takeKey()).toBe("sk_0123456789");
    expect(store.hasKey).toBe(false);
    expect(store.takeKey()).toBeNull();
  });

  it("can be cleared without being read", () => {
    const store = useNewApiKeyStore();
    store.setKey("sk_0123456789");

    store.clear();

    expect(store.key).toBeNull();
    expect(store.hasKey).toBe(false);
  });
});
