<template>
  <fieldset class="form-group">
    <legend class="form-label">Scopes</legend>

    <div class="space-y-2">
      <label
        v-for="option in SCOPE_OPTIONS"
        :key="option.value"
        class="flex items-start gap-3 rounded-[14px] bg-primary/5 px-3 py-2"
        :class="option.locked ? 'cursor-default' : 'cursor-pointer'"
      >
        <input
          type="checkbox"
          class="w-4 h-4 mt-1 text-primary rounded border-divider focus:ring-primary"
          :value="option.value"
          :checked="isChecked(option.value)"
          :disabled="option.locked"
          @change="toggle(option.value)"
        />
        <span class="min-w-0">
          <span class="block text-sm font-bold text-on-surface">
            {{ option.label }}
          </span>
          <span class="block text-xs text-muted">{{ option.hint }}</span>
        </span>
      </label>
    </div>

    <p class="text-xs text-muted mt-2">
      A key with <strong>read</strong> alone cannot change anything. Add
      <strong>write</strong> only for integrations that have to create, approve,
      void or pay.
    </p>
  </fieldset>
</template>

<script setup>
// The scopes a new API key carries. `read` is not optional: a key with no scope
// at all would be a key nobody can use, and the API grants `read` when none is
// asked for, so the form says so rather than leaving it to guesswork.
import { computed } from "vue";

const SCOPE_OPTIONS = [
  {
    value: "read",
    label: "Read",
    hint: "Read customers, documents, accounts and reports. Always included.",
    locked: true,
  },
  {
    value: "write",
    label: "Write",
    hint: "Create, approve, void and pay — needed by MCP tools that change the books.",
    locked: false,
  },
];

// The order the API documents its scopes in, so a key reads the same way here
// and in the audit trail.
const SCOPE_ORDER = SCOPE_OPTIONS.map((option) => option.value);

const props = defineProps({
  modelValue: { type: Array, default: () => ["read"] },
});

const emit = defineEmits(["update:modelValue"]);

const selected = computed(() => {
  const value = Array.isArray(props.modelValue) ? props.modelValue : [];
  const chosen = new Set(value.map((scope) => String(scope).toLowerCase()));
  // `read` is always present, whatever the caller passed.
  chosen.add("read");
  return chosen;
});

const isChecked = (scope) => selected.value.has(scope);

const toggle = (scope) => {
  const option = SCOPE_OPTIONS.find((entry) => entry.value === scope);
  if (!option || option.locked) return;

  const next = new Set(selected.value);
  if (next.has(scope)) next.delete(scope);
  else next.add(scope);

  emit(
    "update:modelValue",
    SCOPE_ORDER.filter((value) => next.has(value)),
  );
};
</script>
