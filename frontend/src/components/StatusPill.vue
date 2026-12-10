<template>
  <span :class="['badge', resolveStatusClasses(status, statusClasses)]">
    {{ status }}
  </span>
</template>

<script setup>
import { resolveStatusClasses } from "../utils/statusStyles";

defineProps({
  status: { type: String, required: true },
  // Map of status value → badge classes, e.g. `invoiceStatusClasses`.
  statusClasses: { type: Object, required: true },
});
</script>
