<template>
  <div class="card p-0 overflow-hidden">
    <div v-if="$slots.header" class="px-6 py-4 border-b border-divider">
      <slot name="header" />
    </div>

    <!-- The table scrolls on its own so wide tables stay reachable on narrow
         screens instead of being clipped by the card. -->
    <div class="table-scroll">
      <slot />
    </div>

    <slot name="footer" />
  </div>
</template>

<script setup>
// Shared container for the `.standard-table` list views: the card, the header
// strip above the table (optional) and the horizontally scrollable table
// region. The footer slot is for content that must stay outside the scroll
// region, such as `TablePagination`.
</script>
