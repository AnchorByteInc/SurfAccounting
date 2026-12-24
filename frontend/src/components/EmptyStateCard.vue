<template>
  <!--
    A first-run screen rather than an empty table: with nothing to show, the card
    says what the screen is for and offers the one action that changes that. Kept
    as a component because the quotes, purchase order, recurring and dunning
    screens all need exactly this and should read the same way.
  -->
  <div class="card max-w-2xl space-y-4">
    <h2>{{ title }}</h2>
    <div class="space-y-4 text-sm text-muted">
      <slot />
    </div>
    <RouterLink v-if="actionTo" :to="actionTo" class="btn-primary inline-flex">
      {{ actionLabel }}
    </RouterLink>
  </div>
</template>

<script setup>
import { RouterLink } from "vue-router";

defineProps({
  title: { type: String, required: true },
  //: The one action worth offering from here, and its label.
  actionTo: { type: String, default: "" },
  actionLabel: { type: String, default: "" },
});
</script>
