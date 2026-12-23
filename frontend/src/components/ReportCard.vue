<template>
  <!-- One report's entry on the reports dashboard: a title, what it answers and
       the link into it. Kept as a component so every report is offered the same
       way and a new report is one row of data. -->
  <div class="card card-hover flex flex-col">
    <h3 class="mb-2">{{ title }}</h3>
    <p class="text-sm text-muted mb-6 flex-1">{{ description }}</p>
    <RouterLink
      :to="to"
      class="text-primary font-bold hover:opacity-80 flex items-center gap-1 mt-auto"
    >
      {{ linkLabel }}
      <span class="material-icons text-[18px]">arrow_forward</span>
    </RouterLink>
  </div>
</template>

<script setup>
import { RouterLink } from "vue-router";

defineProps({
  title: { type: String, required: true },
  description: { type: String, required: true },
  /** Route the card links to, e.g. `/reports/trial-balance`. */
  to: { type: String, required: true },
  linkLabel: { type: String, default: "View Report" },
});
</script>
