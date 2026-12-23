<template>
  <div class="form-group">
    <label v-if="label" class="form-label">{{ label }}</label>
    <select
      :value="modelValue ?? ''"
      class="form-select"
      :required="required"
      :disabled="disabled"
      @change="emit('update:modelValue', $event.target.value || null)"
    >
      <!-- An unset currency means "the ledger's own currency", which is what a
           counterparty in the same currency as the books should carry. It is a
           real choice, so it is selectable rather than only a placeholder. -->
      <option v-if="allowEmpty" value="">{{ emptyLabel }}</option>
      <option v-else-if="placeholder" value="" disabled>
        {{ placeholder }}
      </option>
      <option v-for="option in options" :key="option.code" :value="option.code">
        {{ option.code }} — {{ option.name }}
      </option>
    </select>
    <p v-if="hint" class="mt-2 text-xs text-muted">{{ hint }}</p>
  </div>
</template>

<script setup>
import { computed } from "vue";
import { CURRENCIES } from "../utils/currencies";

const props = defineProps({
  modelValue: { type: String, default: "" },
  label: { type: String, default: "" },
  hint: { type: String, default: "" },
  placeholder: { type: String, default: "" },
  // Offer "no currency" as a choice, which the API reads as the ledger's own.
  allowEmpty: { type: Boolean, default: false },
  emptyLabel: { type: String, default: "The ledger's currency" },
  options: { type: Array, default: () => CURRENCIES },
  required: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
});

const emit = defineEmits(["update:modelValue"]);

// A currency the API accepted but this shortlist does not know about is still
// shown, so opening the form never silently rewrites the stored value.
const options = computed(() => {
  if (
    props.modelValue &&
    !props.options.some((c) => c.code === props.modelValue)
  ) {
    return [
      ...props.options,
      { code: props.modelValue, name: props.modelValue },
    ];
  }
  return props.options;
});
</script>
