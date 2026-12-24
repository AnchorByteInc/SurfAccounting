<template>
  <div class="max-w-2xl mx-auto pb-12 space-y-6">
    <!-- Who you are signed in as -->
    <section class="card">
      <div class="flex items-center gap-4 mb-6">
        <span class="material-icons text-[48px] font-[200] text-primary"
          >account_circle</span
        >
        <div class="min-w-0">
          <h2 class="text-xl font-bold truncate">
            {{ user.username || "Account" }}
          </h2>
          <p v-if="user.email" class="text-sm text-muted truncate">
            {{ user.email }}
          </p>
        </div>
      </div>

      <dl class="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-4 m-0">
        <div v-for="row in details" :key="row.label">
          <dt class="text-xs font-bold uppercase tracking-wide text-muted">
            {{ row.label }}
          </dt>
          <dd class="m-0 mt-1 text-sm text-on-surface">{{ row.value }}</dd>
        </div>
      </dl>

      <p
        v-if="user.is_admin"
        class="mt-6 text-xs text-muted flex items-start gap-2"
      >
        <span class="material-icons text-[16px] mt-[1px]">info</span>
        <span>
          As an administrator you also manage users, API keys, business settings
          and accounting periods. Those live under Settings.
        </span>
      </p>
    </section>

    <!-- The password -->
    <ChangePasswordCard />

    <!-- The second factor (M-17) -->
    <MfaCard />

    <!-- Signing out -->
    <section class="card">
      <h2 class="text-xl font-bold mb-2">Sign out</h2>
      <p class="text-sm text-muted mb-6">
        This ends the session in this browser. Changing your password ends the
        others; an API key is revoked under Settings → API Keys instead.
      </p>
      <div class="flex justify-end">
        <button type="button" class="btn-secondary" @click="handleSignOut">
          <span class="material-icons text-[18px]">logout</span>
          Sign out
        </button>
      </div>
    </section>
  </div>
</template>

<script setup>
// The account settings: who you are signed in as, your password, and signing out.
//
// It is one page rather than three because they are all answers to "my account",
// and it is reached from the profile menu in the sidenav rather than from the
// settings index, which is about the *business* rather than the person.
import { computed, onMounted } from "vue";
import { useRouter } from "vue-router";
import ChangePasswordCard from "../../components/ChangePasswordCard.vue";
import MfaCard from "../../components/MfaCard.vue";
import { useAuthStore } from "../../stores/auth";
import { formatDate, formatDateTime } from "../../utils/dates";

const router = useRouter();
const authStore = useAuthStore();

const user = computed(() => authStore.user || {});

const details = computed(() => [
  {
    label: "Role",
    value: user.value.is_admin ? "Administrator" : "Member",
  },
  {
    label: "Status",
    value: user.value.is_active === false ? "Disabled" : "Active",
  },
  {
    label: "Member since",
    value: formatDate(user.value.created_at) || "—",
  },
  {
    label: "Last sign-in",
    value: formatDateTime(user.value.last_login_at) || "—",
  },
]);

const handleSignOut = async () => {
  await authStore.logout();
  router.push("/login");
};

onMounted(() => {
  // The last sign-in and the role are read from the account, not from whatever
  // the sign-in response happened to carry, so a tab that has been open for a
  // while shows the truth.
  authStore.fetchUser().catch(() => {
    // A session that ended is handled by the client; the page can still render
    // what it already knows.
  });
});
</script>
