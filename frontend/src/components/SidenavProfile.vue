<template>
  <div class="border-t border-divider px-3 py-3">
    <div class="flex items-center gap-3 rounded-[14px] bg-primary/5 px-3 py-2">
      <span class="material-icons text-[32px] font-[200] text-primary"
        >account_circle</span
      >
      <div class="min-w-0 flex-1">
        <p class="text-sm font-bold text-on-surface truncate">
          {{ username || "User" }}
        </p>
        <p v-if="email" class="text-xs text-muted truncate">{{ email }}</p>
      </div>
    </div>

    <RouterLink
      to="/settings/password"
      class="mt-2 w-full flex items-center gap-3 px-3 py-2 rounded-[100px] text-sm font-bold text-on-surface hover:bg-primary/8 transition-colors"
    >
      <span class="material-icons text-[20px]">lock_reset</span>
      Change password
    </RouterLink>

    <button
      type="button"
      class="mt-2 w-full flex items-center gap-3 px-3 py-2 rounded-[100px] text-sm font-bold text-error hover:bg-error/5 transition-colors"
      @click="emit('logout')"
    >
      <span class="material-icons text-[20px]">logout</span>
      Sign out
    </button>
  </div>
</template>

<script setup>
// The signed-in user's identity and the actions that belong to the account —
// change the password, sign out — shown at the bottom of the sidenav (and of the
// mobile drawer) instead of in the top navigation bar.
import { RouterLink } from "vue-router";

defineProps({
  username: { type: String, default: "" },
  email: { type: String, default: "" },
});

const emit = defineEmits(["logout"]);
</script>
