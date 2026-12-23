<template>
  <!--
    A report line's account name.
    `level` is the account's depth in the chart of accounts and a parent's
    balance already includes its children, so a row is indented by its depth
    rather than being summed into the total. The indent is data-driven, which is
    why it is the one inline style in these views instead of a shared class.
  -->
  <span class="text-on-surface" :style="indentStyle">
    {{ label }}
    <span
      v-if="!isActive"
      class="ml-2 text-[10px] font-bold uppercase tracking-widest text-muted"
      title="This account is retired but still carries a balance"
      >inactive</span
    >
  </span>
</template>

<script setup>
import { computed } from "vue";

const props = defineProps({
  /** The text to show — for the income statement this already includes the code. */
  label: { type: String, default: "" },
  /** Hierarchy depth: 0 is a top-level account. */
  level: { type: Number, default: 0 },
  /** `false` marks a retired account that still carries a balance. */
  isActive: { type: Boolean, default: true },
});

// One step per level, in `rem` so it scales with the root font size.
const INDENT_STEP_REM = 1.25;

const indentStyle = computed(() =>
  props.level > 0
    ? { paddingLeft: `${props.level * INDENT_STEP_REM}rem` }
    : undefined,
);
</script>
