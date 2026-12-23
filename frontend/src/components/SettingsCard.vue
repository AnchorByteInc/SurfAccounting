<template>
  <div class="card card-hover flex flex-col">
    <div class="flex items-center gap-3 mb-4">
      <div
        class="w-10 h-10 rounded-full bg-primary/10 flex items-center justify-center text-primary"
      >
        <span class="material-icons">{{ icon }}</span>
      </div>
      <h3 class="m-0">{{ title }}</h3>
    </div>
    <p class="text-sm text-muted mb-6 flex-1">{{ description }}</p>
    <RouterLink
      :to="to"
      class="text-primary font-bold hover:opacity-80 flex items-center gap-1 mt-auto"
    >
      {{ action }}
      <span class="material-icons text-[18px]">arrow_forward</span>
    </RouterLink>
  </div>
</template>

<script setup>
// One tile of the settings index: an icon, what the area is for, and the way in.
import { RouterLink } from "vue-router";

defineProps({
  icon: { type: String, required: true },
  title: { type: String, required: true },
  description: { type: String, default: "" },
  to: { type: String, required: true },
  // The link's label ("Manage Users"), so the tile reads as an action.
  action: { type: String, required: true },
});
</script>
