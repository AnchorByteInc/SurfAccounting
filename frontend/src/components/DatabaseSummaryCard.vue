<template>
  <div class="card card-hover">
    <div class="flex flex-wrap items-center justify-between gap-3 mb-6">
      <h3 class="text-lg font-bold text-on-surface">Current Database</h3>
      <span
        v-if="summary"
        :class="[
          'badge',
          importsAllowed
            ? 'bg-green-100 text-green-800'
            : 'bg-red-100 text-red-800',
        ]"
      >
        {{ importsAllowed ? "import enabled" : "import disabled" }}
      </span>
    </div>

    <div v-if="loading" class="flex justify-center py-8">
      <div
        class="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"
      ></div>
    </div>

    <dl
      v-else-if="summary"
      class="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-6"
    >
      <div v-for="stat in stats" :key="stat.label" class="min-w-0">
        <dt
          class="text-[10px] font-bold text-muted uppercase tracking-widest mb-1"
        >
          {{ stat.label }}
        </dt>
        <dd class="font-bold text-on-surface break-words" :title="stat.value">
          {{ stat.value }}
        </dd>
      </div>
    </dl>

    <p v-else class="text-sm text-muted">
      The current database could not be loaded.
    </p>
  </div>
</template>

<script setup>
import { computed } from "vue";

// What the database this page is talking to holds, as `GET /transfer/summary`
// reports it. Shared by the transfer screen's header and its import section,
// which both need to know whether an import is allowed here.
const props = defineProps({
  // The summary payload, or null while it has not arrived.
  summary: { type: Object, default: null },
  loading: { type: Boolean, default: false },
});

// Only an explicit `false` blocks an import: a summary that failed to load must
// not take the import section down with it.
const importsAllowed = computed(() => props.summary?.imports_allowed !== false);

const stats = computed(() => {
  const summary = props.summary;
  if (!summary) return [];

  return [
    { label: "Environment", value: summary.environment ?? "—" },
    { label: "Dialect", value: summary.dialect ?? "—" },
    { label: "Database", value: summary.database ?? "—" },
    { label: "Rows", value: Number(summary.total_rows ?? 0).toLocaleString() },
    { label: "Revision", value: summary.alembic_revision ?? "—" },
  ];
});
</script>
