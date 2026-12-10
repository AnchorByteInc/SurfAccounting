<template>
  <div v-if="visible" class="pill-nav flex items-center">
    <slot name="leading" />

    <component
      :is="action.to ? RouterLink : 'button'"
      v-for="action in inlineActions"
      :key="action.key"
      :to="action.to"
      :type="action.to ? undefined : 'button'"
      :disabled="action.to ? undefined : Boolean(action.disabled)"
      :aria-disabled="action.disabled ? 'true' : undefined"
      :class="actionClasses(action)"
      :title="action.label"
      :aria-label="action.label"
      @click="handleClick(action)"
    >
      <span class="material-icons" :class="action.iconClass || 'text-[20px]'">{{
        action.icon
      }}</span>
      <span v-if="showsLabel(action)" class="text-sm font-medium">{{
        action.label
      }}</span>
    </component>

    <ActionMenu
      v-if="menuActions.length"
      :items="menuActions"
      title="More Actions"
      trigger-class="w-[40px] h-[40px] flex items-center justify-center rounded-full hover:bg-primary/8 text-primary"
      icon-class="text-[24px]"
    />
  </div>
</template>

<script setup>
import { computed, useSlots } from "vue";
import { RouterLink } from "vue-router";
import ActionMenu from "./ActionMenu.vue";
import { useMediaQuery } from "../composables/useMediaQuery";

const props = defineProps({
  /**
   * Navbar actions, in display order. Each entry is
   * `{ key, label, icon, to?, onClick?, tone?, iconOnly?, primary?, disabled? }`.
   *
   * On wide screens every action is shown inline. On narrow screens only the
   * actions flagged `primary` (or the first one, when none is flagged) stay
   * inline — as icons, to save room — and the rest collapse into the triple-dot
   * menu.
   */
  actions: { type: Array, default: () => [] },
});

const slots = useSlots();

// Matches the `lg` breakpoint, where the sidenav takes over from the drawer and
// the navbar has room for the full set of actions again.
const isDesktop = useMediaQuery("(min-width: 1024px)");

const primaryActions = computed(() => {
  const flagged = props.actions.filter((action) => action.primary);
  return flagged.length ? flagged : props.actions.slice(0, 1);
});

const inlineActions = computed(() =>
  isDesktop.value ? props.actions : primaryActions.value,
);

const menuActions = computed(() =>
  isDesktop.value
    ? []
    : props.actions.filter(
        (action) => !primaryActions.value.includes(action) && !action.disabled,
      ),
);

const showsLabel = (action) => isDesktop.value && !action.iconOnly;

const visible = computed(
  () => props.actions.length > 0 || Boolean(slots.leading),
);

const TONES = {
  primary: "text-primary hover:bg-primary/8",
  success: "text-green-600 hover:bg-green-600/8",
  error: "text-error hover:bg-error/8",
};

const actionClasses = (action) => [
  "flex items-center justify-center gap-2 h-[40px] rounded-full transition-colors",
  showsLabel(action) ? "px-4" : "w-[40px]",
  TONES[action.tone] || TONES.primary,
  action.disabled ? "opacity-50 pointer-events-none" : "",
];

const handleClick = (action) => {
  if (action.disabled) return;
  action.onClick?.();
};
</script>
