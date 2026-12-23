<template>
  <div class="card">
    <div class="flex flex-wrap items-center justify-between gap-3 mb-6">
      <h3 class="text-lg font-bold text-on-surface">Import Result</h3>
      <span class="chip">
        <span class="material-icons text-[16px]">schedule</span>
        {{ result.mode }} · {{ result.duration_ms }} ms
      </span>
    </div>

    <!-- The checks the API ran after writing: the import is only trustworthy if
         the row counts match and the ledger still balances. -->
    <div class="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
      <div
        v-for="check in checks"
        :key="check.label"
        class="p-4 rounded-[14px] bg-background flex items-start justify-between gap-3"
      >
        <div class="min-w-0">
          <p
            class="text-[10px] font-bold text-muted uppercase tracking-widest mb-1"
          >
            {{ check.label }}
          </p>
          <p class="font-bold text-on-surface">{{ check.value }}</p>
        </div>
        <PassFailBadge :status="check.status" />
      </div>
    </div>

    <TableCard>
      <template #header>
        <h4 class="font-bold text-on-surface">
          Rows written ({{ tables.length }} tables)
        </h4>
      </template>

      <table class="standard-table">
        <thead>
          <tr class="uppercase text-[10px] tracking-widest">
            <th>Table</th>
            <th>Deleted</th>
            <th>Inserted</th>
            <th>Updated</th>
            <th>Skipped</th>
            <th>Rows</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="table in tables" :key="table.table">
            <td class="whitespace-nowrap text-on-surface font-medium">
              {{ table.table }}
            </td>
            <td class="whitespace-nowrap text-muted">{{ table.deleted }}</td>
            <td class="whitespace-nowrap text-muted">{{ table.inserted }}</td>
            <td class="whitespace-nowrap text-muted">{{ table.updated }}</td>
            <td class="whitespace-nowrap text-muted">{{ table.skipped }}</td>
            <td class="whitespace-nowrap text-muted">{{ table.rows }}</td>
          </tr>
        </tbody>
      </table>
    </TableCard>

    <MessageList
      class="mt-4"
      title="Warnings"
      tone="warning"
      :messages="result.warnings"
    />
  </div>
</template>

<script setup>
import { computed } from "vue";
import TableCard from "./TableCard.vue";
import PassFailBadge from "./PassFailBadge.vue";
import MessageList from "./MessageList.vue";

// What an applied snapshot did, as `POST /transfer/import` reports it: the rows
// written per table and the verification checks that ran afterwards.
const props = defineProps({
  result: { type: Object, required: true },
});

const tables = computed(() => props.result?.tables ?? []);

const checks = computed(() => {
  const verification = props.result?.verification ?? {};

  return [
    {
      label: "Row counts",
      value: verification.counts_match ? "Match the snapshot" : "Do not match",
      status: verification.counts_match ? "pass" : "fail",
    },
    {
      label: "Foreign keys",
      value: `${verification.foreign_key_violations ?? 0} violations`,
      status: verification.foreign_key_violations ? "fail" : "pass",
    },
    {
      label: "Journal balance",
      value: `Difference ${verification.journal_difference ?? "0"}`,
      status: verification.journal_balanced ? "pass" : "fail",
    },
  ];
});
</script>
