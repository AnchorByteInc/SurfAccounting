<template>
  <ActionMenu
    v-if="items.length"
    :items="items"
    :title="title"
    trigger-class="p-2 hover:bg-primary/8 rounded-full text-muted"
  />
</template>

<script setup>
import ActionMenu from "./ActionMenu.vue";

defineProps({
  // Each item is either a link (`to`) or an action (`onClick`), plus a
  // material icon name, a label and an optional tone ("error" for destructive
  // entries).
  items: { type: Array, default: () => [] },
  title: { type: String, default: "More Actions" },
});
</script>
