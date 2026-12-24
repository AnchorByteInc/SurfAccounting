<template>
  <!--
    The lifecycle steps a quote or a purchase order may take right now, as buttons.

    The read-only form of a document that has left draft has no Save button to
    offer, so what it offers instead is what the document *can* do — send it,
    record what the customer decided, receive it, convert it. The rules come from
    `utils/documentLifecycle.js`, which the list views use for their row menus, so
    the two agree about what a status allows.
  -->
  <div v-if="actions.length" class="flex flex-wrap gap-2">
    <button
      v-for="action in actions"
      :key="action.key"
      type="button"
      :class="buttonClasses(action)"
      :disabled="busy"
      @click="emit('action', action.key)"
    >
      <span class="material-icons text-[18px]">{{ action.icon }}</span>
      {{ action.label }}
    </button>
  </div>
</template>

<script setup>
import { computed } from "vue";
import {
  availableActions,
  availableConversion,
} from "../utils/documentLifecycle";

const props = defineProps({
  //: `quote` or `purchase_order`, as `utils/documentLifecycle.js` names them.
  kind: { type: String, required: true },
  document: { type: Object, required: true },
  //: Set while a step is running, so a second tap cannot start another.
  busy: { type: Boolean, default: false },
});

const emit = defineEmits(["action"]);

const actions = computed(() => {
  const steps = availableActions(props.kind, props.document);
  const conversion = availableConversion(props.kind, props.document);
  if (!conversion) return steps;

  return [
    ...steps,
    {
      key: "convert",
      label: conversion.label,
      icon: conversion.icon,
      tone: "primary",
    },
  ];
});

// The design system's three button variants, chosen by what the step does: a
// destructive one reads as an error, a positive one takes the accent colour.
const buttonClasses = (action) => {
  const variant =
    action.tone === "error"
      ? "btn-error"
      : action.tone === "success"
        ? "btn-secondary"
        : "btn-primary";
  return `${variant} py-2 px-4 text-sm`;
};
</script>
