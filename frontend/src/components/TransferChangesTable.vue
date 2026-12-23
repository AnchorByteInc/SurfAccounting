<template>
  <TableCard>
    <template #header>
      <h4 class="font-bold text-on-surface">
        Tables in this database ({{ changes.length }})
      </h4>
    </template>

    <table class="standard-table">
      <thead>
        <tr class="uppercase text-[10px] tracking-widest">
          <th>Table</th>
          <th>In snapshot</th>
          <th>Here now</th>
          <th>Action</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="change in changes" :key="change.table">
          <td class="whitespace-nowrap text-on-surface font-medium">
            {{ change.table }}
          </td>
          <td class="whitespace-nowrap text-muted">{{ change.bundle_rows }}</td>
          <td class="whitespace-nowrap text-muted">
            {{ change.current_rows }}
          </td>
          <td class="whitespace-nowrap">
            <StatusPill
              :status="change.action"
              :status-classes="transferActionClasses"
            />
          </td>
        </tr>
      </tbody>
    </table>
  </TableCard>
</template>

<script setup>
import TableCard from "./TableCard.vue";
import StatusPill from "./StatusPill.vue";
import { transferActionClasses } from "../utils/statusStyles";

// The per-table plan a snapshot preview returns: how many rows the snapshot
// holds, how many this database holds, and what an import would do to them.
defineProps({
  changes: { type: Array, default: () => [] },
});
</script>
