<template>
  <span
    :class="[
      'badge',
      ok ? 'bg-green-100 text-green-800' : 'bg-red-100 text-red-800',
    ]"
  >
    {{ status }}
  </span>
</template>

<script setup>
import { computed } from "vue";

// The pass/fail pill the integrity report uses for its checks, shared so every
// report of "did this work" reads the same.
const props = defineProps({
  status: { type: String, required: true },
});

const ok = computed(() => props.status === "pass");
</script>
