<template>
  <div
    v-if="messages.length > 0"
    :class="['border rounded-[14px] overflow-hidden', toneClasses.border]"
  >
    <div :class="['px-4 py-2 border-b text-xs font-bold', toneClasses.header]">
      {{ title }} ({{ messages.length }})
    </div>
    <ul class="max-h-40 overflow-y-auto p-4 space-y-1 bg-white">
      <li
        v-for="(message, index) in messages"
        :key="index"
        :class="['text-xs flex items-start gap-2', toneClasses.text]"
      >
        <span class="material-icons text-[14px] mt-0.5">{{ icon }}</span>
        {{ message }}
      </li>
    </ul>
  </div>
</template>

<script setup>
import { computed } from "vue";

// A bordered, scrollable list of the messages an API answer carries: the errors
// that stopped an import, or the warnings that came with one. The count in the
// header saves the reader from opening a list that has nothing in it.
const props = defineProps({
  title: { type: String, required: true },
  messages: { type: Array, default: () => [] },
  // "error" for a failure, "warning" for something the request survived.
  tone: { type: String, default: "error" },
});

const TONES = {
  error: {
    border: "border-red-100",
    header: "bg-red-50 text-red-700 border-red-100",
    text: "text-red-600",
    icon: "error_outline",
  },
  warning: {
    border: "border-amber-100",
    header: "bg-amber-50 text-amber-700 border-amber-100",
    text: "text-amber-700",
    icon: "warning_amber",
  },
};

const toneClasses = computed(() => TONES[props.tone] ?? TONES.error);
const icon = computed(() => toneClasses.value.icon);
</script>
