<template>
  <div
    v-if="totalPages > 1"
    class="px-6 py-4 flex items-center justify-between gap-4 border-t border-divider"
  >
    <!-- Phones get plain previous/next controls: a row of page numbers does not
         fit next to the summary. -->
    <div class="flex flex-1 justify-between gap-2 sm:hidden">
      <button
        type="button"
        class="btn-secondary py-1 px-4"
        :disabled="currentPage === 1"
        @click="go(currentPage - 1)"
      >
        Previous
      </button>
      <button
        type="button"
        class="btn-secondary py-1 px-4"
        :disabled="currentPage === totalPages"
        @click="go(currentPage + 1)"
      >
        Next
      </button>
    </div>

    <div class="hidden flex-1 items-center justify-between gap-4 sm:flex">
      <p class="text-sm text-muted">
        Showing page
        <span class="font-bold text-on-surface">{{ currentPage }}</span>
        of <span class="font-bold text-on-surface">{{ totalPages }}</span>
      </p>
      <nav class="flex items-center gap-2" aria-label="Pagination">
        <template v-for="(page, index) in pageItems" :key="index">
          <span
            v-if="page === null"
            class="w-8 h-8 flex items-center justify-center text-muted"
            aria-hidden="true"
            >…</span
          >
          <button
            v-else
            type="button"
            class="w-8 h-8 flex items-center justify-center rounded-full text-sm font-bold transition-colors"
            :class="
              page === currentPage
                ? 'bg-primary text-white'
                : 'text-muted hover:bg-primary/8'
            "
            :aria-current="page === currentPage ? 'page' : undefined"
            @click="go(page)"
          >
            {{ page }}
          </button>
        </template>
      </nav>
    </div>
  </div>
</template>

<script setup>
import { computed } from "vue";

const props = defineProps({
  currentPage: { type: Number, required: true },
  totalPages: { type: Number, required: true },
});

const emit = defineEmits(["change"]);

// Enough page buttons for the first/last page, the current one and its
// neighbours; longer result sets are shortened with an ellipsis instead of
// overflowing the card.
const MAX_SLOTS = 7;

const pageItems = computed(() => {
  const total = props.totalPages;
  if (total <= MAX_SLOTS) {
    return Array.from({ length: total }, (_, index) => index + 1);
  }

  const current = props.currentPage;
  const start = Math.max(2, Math.min(current - 1, total - 3));
  const end = Math.min(total - 1, Math.max(current + 1, 4));

  const items = [1];
  if (start > 2) items.push(null);
  for (let page = start; page <= end; page += 1) items.push(page);
  if (end < total - 1) items.push(null);
  items.push(total);
  return items;
});

const go = (page) => {
  if (page < 1 || page > props.totalPages || page === props.currentPage) return;
  emit("change", page);
};
</script>
