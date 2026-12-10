import { onBeforeUnmount, onMounted, ref } from "vue";

/**
 * Reactively tracks whether a CSS media query currently matches.
 *
 * Used to render genuinely different markup per breakpoint (for example the
 * collapsed navbar actions) where hiding one of two copies with CSS would leave
 * duplicate interactive elements in the document.
 *
 * @param {string} query A media query, e.g. "(min-width: 1024px)".
 * @returns {import("vue").Ref<boolean>} Whether the query matches right now.
 */
export function useMediaQuery(query) {
  const canMatch =
    typeof window !== "undefined" && typeof window.matchMedia === "function";
  const matches = ref(canMatch ? window.matchMedia(query).matches : false);

  let mediaQueryList = null;
  const update = (event) => {
    matches.value = event.matches;
  };

  onMounted(() => {
    if (typeof window.matchMedia !== "function") return;
    mediaQueryList = window.matchMedia(query);
    matches.value = mediaQueryList.matches;
    mediaQueryList.addEventListener("change", update);
  });

  onBeforeUnmount(() => {
    mediaQueryList?.removeEventListener("change", update);
  });

  return matches;
}
