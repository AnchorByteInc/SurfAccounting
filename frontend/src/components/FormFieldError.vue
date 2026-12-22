<template>
  <p v-if="message" class="text-error text-xs mt-1">{{ message }}</p>
</template>

<script setup>
import { computed } from "vue";

const props = defineProps({
  // The API's messages for one field, as `fieldErrors()` returns them. A single
  // string is accepted too, so a locally written message can be shown the same
  // way.
  errors: { type: [Array, String], default: () => [] },
});

// A field can break more than one rule; the first message is the actionable one.
const message = computed(() => {
  const value = props.errors;
  if (Array.isArray(value)) return value.find((entry) => entry) ?? "";
  return value ?? "";
});
</script>
