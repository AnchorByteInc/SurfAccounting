<template>
  <!--
    The banner a form uses to tell the reader that the save it attempted did not
    go through — or that it did.

    It sits at the top of the screen rather than under the form, because the Save
    button lives in the action bar and the reader is often scrolled well past the
    bottom when they press it: a message appended after the last field is a
    message nobody sees. When it appears it brings itself into view, so a refusal
    is read wherever the page happened to be.
  -->
  <div
    v-if="message"
    ref="banner"
    :class="[
      'flex items-start gap-3 rounded-[var(--radius-standard)] border p-4 scroll-mt-24',
      toneClasses.frame,
    ]"
    :role="tone === 'error' ? 'alert' : 'status'"
  >
    <span class="material-icons text-[22px]" :class="toneClasses.text">{{
      toneClasses.icon
    }}</span>

    <div class="min-w-0 flex-1">
      <p v-if="title" class="font-bold" :class="toneClasses.text">
        {{ title }}
      </p>
      <p
        class="break-words text-sm font-semibold"
        :class="[toneClasses.body, title ? 'mt-1' : '']"
      >
        {{ message }}
      </p>
    </div>

    <button
      v-if="dismissible"
      type="button"
      class="p-1 -m-1 rounded-full transition-colors"
      :class="toneClasses.dismiss"
      title="Dismiss"
      aria-label="Dismiss"
      @click="emit('dismiss')"
    >
      <span class="material-icons text-[18px]">close</span>
    </button>
  </div>
</template>

<script setup>
import { computed, nextTick, ref, watch } from "vue";

// The tones a message can carry. "error" is a save that was refused, "success" is
// one that went through, and the other two are for anything a screen needs to say
// without claiming either.
const TONES = {
  error: {
    frame: "border-error/25 bg-error/10",
    text: "text-error",
    body: "text-error",
    dismiss: "text-error hover:bg-error/15",
    icon: "error_outline",
  },
  success: {
    frame: "border-green-200 bg-green-50",
    text: "text-green-700",
    body: "text-green-700",
    dismiss: "text-green-700 hover:bg-green-100",
    icon: "check_circle",
  },
  warning: {
    frame: "border-warning/25 bg-warning/10",
    text: "text-warning",
    body: "text-warning",
    dismiss: "text-warning hover:bg-warning/15",
    icon: "warning_amber",
  },
  info: {
    frame: "border-primary/20 bg-primary/5",
    text: "text-primary",
    body: "text-muted",
    dismiss: "text-primary hover:bg-primary/10",
    icon: "info",
  },
};

const props = defineProps({
  //: What to say. An empty string, `null` or `undefined` hides the banner.
  message: { type: String, default: "" },
  //: What kind of message this is: `error`, `success`, `warning` or `info`.
  tone: { type: String, default: "error" },
  //: An optional heading above the message. The message usually says enough.
  title: { type: String, default: "" },
  dismissible: { type: Boolean, default: true },
});

const emit = defineEmits(["dismiss"]);

const banner = ref(null);

const toneClasses = computed(() => TONES[props.tone] ?? TONES.error);

// A message that has just arrived is the one the reader needs to see, so the
// banner scrolls itself into view. `block: "nearest"` leaves it alone when it is
// already on screen, and the `scroll-mt` class keeps it clear of the fixed header.
watch(
  () => props.message,
  async (message, previous) => {
    if (!message || message === previous) return;
    await nextTick();
    // jsdom has no `scrollIntoView`; the guard keeps the banner testable.
    if (typeof banner.value?.scrollIntoView === "function") {
      banner.value.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  },
);
</script>
