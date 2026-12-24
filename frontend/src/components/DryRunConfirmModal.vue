<template>
  <!--
    The confirmation a bulk run shows after a dry run and before it writes
    anything.

    Both bulk actions in this part of the application — generating the recurring
    documents that are due, and sending the reminders that are due — are asked for
    the same way: the screen runs them with `dry_run` first, this dialog lists what
    that answered, and only then does the real run happen. Kept as a component so
    the two cannot describe the same decision differently.
  -->
  <div v-if="isOpen" class="modal-backdrop" @click="emit('close')">
    <div class="modal-container" @click.stop>
      <h2 class="mb-2">{{ title }}</h2>
      <p class="text-sm text-muted">{{ intro }}</p>

      <div class="mt-6 space-y-6">
        <div>
          <h3 class="text-sm font-bold mb-2">
            {{ itemsHeading }} ({{ items.length }})
          </h3>
          <ul v-if="items.length" class="space-y-2">
            <li
              v-for="item in items"
              :key="item.key"
              class="flex flex-wrap items-baseline justify-between gap-2 rounded-[10px] bg-background p-3"
            >
              <span class="font-bold text-on-surface">{{ item.label }}</span>
              <span v-if="item.detail" class="text-xs text-muted">
                {{ item.detail }}
              </span>
            </li>
          </ul>
          <p v-else class="text-sm text-muted">{{ emptyMessage }}</p>
        </div>

        <!-- What the dry run reported it could not do, with the API's reason for
             each. Shown before the run, so nobody is surprised by a gap in it. -->
        <div v-if="skipped.length">
          <h3 class="text-sm font-bold mb-2">Skipped ({{ skipped.length }})</h3>
          <ul class="space-y-2">
            <li
              v-for="entry in skipped"
              :key="entry.key"
              class="rounded-[10px] bg-background p-3"
            >
              <p class="font-bold text-on-surface">{{ entry.label }}</p>
              <p class="text-xs text-muted">{{ entry.reason }}</p>
            </li>
          </ul>
        </div>
      </div>

      <p
        v-if="error"
        class="mt-4 rounded-lg bg-error/10 p-4 text-sm font-bold text-error"
        role="alert"
      >
        {{ error }}
      </p>

      <div class="mt-6 flex flex-col gap-4 sm:flex-row-reverse">
        <button
          type="button"
          class="btn-primary w-full sm:w-auto"
          :disabled="busy || !items.length"
          @click="emit('confirm')"
        >
          {{ busy ? busyLabel : confirmLabel }}
        </button>
        <button
          type="button"
          class="btn-secondary w-full sm:w-auto"
          :disabled="busy"
          @click="emit('close')"
        >
          Cancel
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
defineProps({
  isOpen: { type: Boolean, default: false },
  title: { type: String, required: true },
  intro: { type: String, default: "" },
  //: What the dry run said would happen: `{ key, label, detail }` per entry.
  items: { type: Array, default: () => [] },
  //: What it reported it could not do: `{ key, label, reason }` per entry.
  skipped: { type: Array, default: () => [] },
  itemsHeading: { type: String, default: "Will be done" },
  emptyMessage: {
    type: String,
    default: "Nothing is due right now, so there is nothing to confirm.",
  },
  confirmLabel: { type: String, default: "Confirm" },
  busyLabel: { type: String, default: "Working..." },
  busy: { type: Boolean, default: false },
  error: { type: String, default: "" },
});

const emit = defineEmits(["close", "confirm"]);
</script>
