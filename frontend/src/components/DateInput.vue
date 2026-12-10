<template>
  <div class="date-input-wrapper">
    <!--
      `v-bind="$attrs"` is deliberately last: it puts the consumer's own @input
      listener *after* the handler below, so an @input handler that reads the
      bound value sees the freshly picked date instead of the previous one — the
      same order a native `v-model` input gives you.
    -->
    <input
      :value="modelValue"
      type="date"
      class="form-input date-input"
      :class="{ 'is-empty': isEmpty }"
      @input="handleInput"
      @focus="isFocused = true"
      @blur="isFocused = false"
      v-bind="$attrs"
    />
    <!--
      Browsers invent their own placeholder for an empty date input (Chrome
      prints "yyyy-mm-dd", Safari prints today's date) as ordinary text in the
      inherited colour, which reads like a filled-in value. The native text is
      hidden while the field is empty and unfocused (see `.date-input` in
      style.css), so the muted placeholder below stands in for it.
    -->
    <span
      v-if="isEmpty && !isFocused"
      class="date-input-placeholder"
      aria-hidden="true"
    >
      {{ placeholder }}
    </span>
  </div>
</template>

<script setup>
import { computed, ref } from "vue";

defineOptions({ inheritAttrs: false });

const props = defineProps({
  modelValue: { type: String, default: "" },
  placeholder: { type: String, default: "Select date" },
});

const emit = defineEmits(["update:modelValue"]);

const isFocused = ref(false);

// The native segments have to stay visible while the field is focused so the
// date can be typed or stepped through, so the placeholder only covers the
// resting, unfocused state.
const isEmpty = computed(() => !props.modelValue);

const handleInput = (event) => {
  emit("update:modelValue", event.target.value);
};
</script>
