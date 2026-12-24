<template>
  <!--
    The view's action bar.

    One action leads: the primary one, always drawn with its icon and its word so
    the bar says what pressing it does. Beside it sit the labelled secondary
    actions (a form's Cancel, for instance) and, when the bar is wide enough, up
    to two more as icons alone. Everything else — the destructive and the
    occasional steps — is folded into the triple-dot menu at the end, which is
    what keeps a document with eight possible actions from becoming a wall of
    buttons.
  -->
  <div v-if="actions.length" class="pill-nav flex items-center">
    <component
      :is="action.to ? RouterLink : 'button'"
      v-for="action in inlineActions"
      :key="action.key"
      :to="action.to"
      :type="action.to ? undefined : 'button'"
      :disabled="action.to ? undefined : Boolean(action.disabled)"
      :aria-disabled="action.disabled ? 'true' : undefined"
      :class="actionClasses(action)"
      :title="action.title || action.label"
      :aria-label="action.title || action.label"
      @click="handleClick(action)"
    >
      <span class="material-icons" :class="action.iconClass || 'text-[20px]'">{{
        action.icon
      }}</span>
      <!-- A long label truncates rather than pushing the bar off the viewport. -->
      <span
        v-if="showsLabel(action)"
        class="max-w-[9rem] truncate text-sm font-medium"
        >{{ action.label }}</span
      >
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
import { computed } from "vue";
import { RouterLink } from "vue-router";
import ActionMenu from "./ActionMenu.vue";
import { useMediaQuery } from "../composables/useMediaQuery";

//: How many icon-only secondary actions stay in the bar on a wide screen. Two is
//: what fits beside the labelled primary action before the bar starts to crowd
//: the page title.
const MAX_ICON_SECONDARIES = 2;

//: How many labelled secondary actions stay in the bar. One is what a form needs
//: (Cancel beside Save); a second would read as a competing primary action.
const MAX_LABELLED_SECONDARIES = 1;

const props = defineProps({
  /**
   * Navbar actions, in the order the caller wants them considered. Each entry is
   * `{ key, label, icon, to?, onClick?, tone?, primary?, showLabel?, menuOnly?,
   * disabled? }`.
   *
   * The action flagged `primary` (or the first one, when none is flagged) leads
   * the bar with its label. Then come the labelled secondaries (`showLabel`) and,
   * on a wide screen, up to two icon-only secondaries. The rest go into the
   * triple-dot menu, in the order they were given.
   *
   * `menuOnly` keeps a secondary action out of the bar even when there is room for
   * it: the lifecycle steps and the destructive ones belong in the menu, because
   * an icon alone does not say whether "Decline" is about to decline the quote or
   * the e-mail.
   */
  actions: { type: Array, default: () => [] },
});

// Matches the `lg` breakpoint, where the sidenav takes over from the drawer and
// the bar has room for icon-only actions again.
const isDesktop = useMediaQuery("(min-width: 1024px)");

const primaryAction = computed(
  () =>
    props.actions.find((action) => action.primary) ||
    // A `menuOnly` action is never promoted to lead the bar, even when it is the
    // only one: a screen whose sole action is an export gets the triple-dot menu
    // and nothing else, rather than that step standing where the screen's primary
    // action belongs.
    props.actions.find((action) => !action.menuOnly) ||
    null,
);

//: Everything that is not the leading action, in the order it was given.
const secondaryActions = computed(() =>
  props.actions.filter((action) => action !== primaryAction.value),
);

const labelledSecondaries = computed(() =>
  secondaryActions.value
    .filter((action) => action.showLabel && !action.menuOnly)
    .slice(0, MAX_LABELLED_SECONDARIES),
);

const iconSecondaries = computed(() => {
  if (!isDesktop.value) return [];
  return secondaryActions.value
    .filter((action) => !action.showLabel && !action.menuOnly)
    .slice(0, MAX_ICON_SECONDARIES);
});

const inlineActions = computed(() =>
  [
    primaryAction.value,
    ...labelledSecondaries.value,
    ...iconSecondaries.value,
  ].filter(Boolean),
);

// A disabled action is left out of the menu rather than shown greyed: the bar is
// disabled while a request is in flight, and a list of steps that cannot be taken
// is worse than a shorter list.
const menuActions = computed(() =>
  secondaryActions.value.filter(
    (action) => !inlineActions.value.includes(action) && !action.disabled,
  ),
);

const showsLabel = (action) =>
  action === primaryAction.value || Boolean(action.showLabel);

const TONES = {
  primary: "text-primary hover:bg-primary/8",
  success: "text-green-600 hover:bg-green-600/8",
  error: "text-error hover:bg-error/8",
};

const actionClasses = (action) => [
  "flex items-center justify-center gap-2 h-[40px] rounded-full transition-colors min-w-0",
  showsLabel(action) ? "px-4" : "w-[40px]",
  TONES[action.tone] || TONES.primary,
  action.disabled ? "opacity-50 pointer-events-none" : "",
];

const handleClick = (action) => {
  if (action.disabled) return;
  action.onClick?.();
};
</script>
