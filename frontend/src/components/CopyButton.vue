<template>
  <button
    type="button"
    class="p-2 hover:bg-primary/8 rounded-full text-primary shrink-0"
    :title="copied ? 'Copied' : title"
    :aria-label="copied ? 'Copied' : title"
    @click.stop="copy"
  >
    <span class="material-icons text-[20px]">{{
      copied ? "check" : "content_copy"
    }}</span>
  </button>
</template>

<script setup>
// Copy a value that has to leave the browser by hand — an API key, a one-time
// secret, an `otpauth://` URI. `navigator.clipboard` is unavailable outside a
// secure context (and in jsdom), so the older selection trick is the fallback
// rather than an error the person cannot act on.
import { onBeforeUnmount, ref } from "vue";

const props = defineProps({
  text: { type: String, default: "" },
  title: { type: String, default: "Copy to clipboard" },
});

const copied = ref(false);
let resetTimer = null;

const copy = async () => {
  try {
    await navigator.clipboard.writeText(props.text);
  } catch {
    const field = document.createElement("textarea");
    field.value = props.text;
    document.body.appendChild(field);
    field.select();
    document.execCommand("copy");
    document.body.removeChild(field);
  }

  copied.value = true;
  clearTimeout(resetTimer);
  resetTimer = setTimeout(() => (copied.value = false), 2000);
};

onBeforeUnmount(() => clearTimeout(resetTimer));
</script>
