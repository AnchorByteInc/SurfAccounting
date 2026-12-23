<template>
  <div ref="root" class="relative border-t border-divider px-3 py-3">
    <!--
      The profile is the way into everything that belongs to the person rather
      than to the books, so it is the button: opening it reveals the account
      settings and signing out. A menu instead of two permanent links keeps the
      bottom of the sidenav to one row.
    -->
    <button
      ref="trigger"
      type="button"
      class="w-full flex items-center gap-3 rounded-[14px] bg-primary/5 px-3 py-2 text-left hover:bg-primary/8 transition-colors"
      aria-haspopup="menu"
      :aria-expanded="open ? 'true' : 'false'"
      :aria-controls="panelId"
      @click="toggle"
    >
      <span class="material-icons text-[32px] font-[200] text-primary"
        >account_circle</span
      >
      <span class="min-w-0 flex-1">
        <span class="block text-sm font-bold text-on-surface truncate">
          {{ username || "User" }}
        </span>
        <span v-if="email" class="block text-xs text-muted truncate">
          {{ email }}
        </span>
      </span>
      <span
        class="material-icons text-[20px] text-muted transition-transform"
        :class="open ? 'rotate-180' : ''"
        aria-hidden="true"
        >expand_less</span
      >
    </button>

    <div
      v-if="open"
      :id="panelId"
      ref="panel"
      role="menu"
      class="absolute bottom-full left-3 right-3 mb-1 z-[10] overflow-hidden rounded-[14px] border border-divider bg-surface shadow-lg"
    >
      <RouterLink
        role="menuitem"
        to="/settings/account"
        class="flex items-center gap-3 px-3 py-2 text-sm font-bold text-on-surface hover:bg-primary/8 transition-colors"
        @click="chooseAccount"
      >
        <span class="material-icons text-[20px]">manage_accounts</span>
        Account settings
      </RouterLink>

      <button
        role="menuitem"
        type="button"
        class="w-full flex items-center gap-3 px-3 py-2 text-sm font-bold text-error hover:bg-error/5 transition-colors"
        @click="signOut"
      >
        <span class="material-icons text-[20px]">logout</span>
        Sign out
      </button>
    </div>
  </div>
</template>

<script setup>
// The signed-in user's identity and the actions that belong to the account, at
// the bottom of the sidenav (and of the mobile drawer) instead of in the top
// navigation bar.
//
// The row is a button that opens a menu rather than two links that are always
// on screen: the sidenav is a column of destinations for the *books*, and the
// two things that act on the *person* are one click behind their own name.
import { nextTick, onBeforeUnmount, ref, watch } from "vue";
import { RouterLink } from "vue-router";

defineProps({
  username: { type: String, default: "" },
  email: { type: String, default: "" },
});

// `navigate` tells the layout a destination was chosen, so the mobile drawer can
// close itself: the menu is inside the drawer, and leaving it open over the page
// it just navigated to is the one thing a drawer must not do.
const emit = defineEmits(["logout", "navigate"]);

const open = ref(false);
const root = ref(null);
const panel = ref(null);
const trigger = ref(null);

// Stable per instance, so `aria-controls` names this panel and not the other
// copy of the profile (the sidenav and the mobile drawer are both mounted).
const panelId = `sidenav-profile-menu-${Math.random().toString(36).slice(2, 8)}`;

const close = ({ focusTrigger = false } = {}) => {
  if (!open.value) return;
  open.value = false;
  if (focusTrigger) trigger.value?.focus();
};

const toggle = () => {
  open.value = !open.value;
  if (open.value) {
    nextTick(() => panel.value?.querySelector("[role='menuitem']")?.focus());
  }
};

const chooseAccount = () => {
  close();
  emit("navigate");
};

const signOut = () => {
  close();
  emit("logout");
};

// Escape closes the menu from anywhere, and the first item takes the focus when
// it opens, so the menu is usable without a mouse.
const onKeydown = (event) => {
  if (event.key === "Escape") {
    event.stopPropagation();
    close({ focusTrigger: true });
  }
};

// A click anywhere else dismisses it, which is what a popover is expected to do.
const onPointerDown = (event) => {
  if (open.value && root.value && !root.value.contains(event.target)) {
    close();
  }
};

watch(open, (isOpen) => {
  if (isOpen) {
    document.addEventListener("keydown", onKeydown);
    document.addEventListener("pointerdown", onPointerDown);
  } else {
    document.removeEventListener("keydown", onKeydown);
    document.removeEventListener("pointerdown", onPointerDown);
  }
});

onBeforeUnmount(() => {
  document.removeEventListener("keydown", onKeydown);
  document.removeEventListener("pointerdown", onPointerDown);
});
</script>
