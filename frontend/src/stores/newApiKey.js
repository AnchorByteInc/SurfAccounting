import { defineStore } from "pinia";

/**
 * The API key that was just created, on its way to the list that shows it.
 *
 * A key is displayed exactly once — the API stores only its hash — so it is
 * carried in memory rather than in the address bar: a URL ends up in history,
 * in a bookmark and in the logs of anything between the browser and the server,
 * none of which is a place to leave a credential. The store is one-shot:
 * `takeKey()` reads it and clears it, so returning to the list cannot show it
 * again.
 */
export const useNewApiKeyStore = defineStore("newApiKey", {
  state: () => ({
    key: null,
  }),

  getters: {
    hasKey: (state) => Boolean(state.key),
  },

  actions: {
    setKey(key) {
      this.key = key || null;
    },

    /** The key, for the one screen allowed to show it. Cleared as it is read. */
    takeKey() {
      const key = this.key;
      this.clear();
      return key;
    },

    clear() {
      this.key = null;
    },
  },
});
