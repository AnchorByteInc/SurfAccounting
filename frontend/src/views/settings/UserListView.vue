<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <p
      v-if="error"
      class="card p-4 bg-error/10 text-error font-bold"
      role="alert"
    >
      {{ error }}
    </p>

    <!-- Table -->
    <TableCard>
      <table class="standard-table">
        <thead>
          <tr>
            <th>Username</th>
            <th>Email</th>
            <th>Role</th>
            <th>Modules</th>
            <th class="text-right">Approval limit</th>
            <th>Status</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="user in users"
            :key="user.id"
            class="hover:bg-primary/8 cursor-pointer"
            @click="editUser(user)"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ user.username }}
            </td>
            <td class="whitespace-nowrap text-muted">{{ user.email }}</td>
            <td class="whitespace-nowrap">
              <span
                class="badge"
                :class="
                  user.is_admin
                    ? 'bg-primary text-white'
                    : 'bg-primary/10 text-primary'
                "
              >
                {{ user.is_admin ? "Administrator" : "Member" }}
              </span>
            </td>
            <!--
              What the account may *change* (M-11). Everybody reads the whole
              ledger; this is the narrower question, and it is the one an
              administrator has to be able to answer at a glance.
            -->
            <td class="whitespace-nowrap text-muted">
              {{ moduleSummary(user) }}
            </td>
            <td class="whitespace-nowrap text-right text-muted">
              {{ approvalLimit(user) }}
            </td>
            <td class="whitespace-nowrap">
              <span
                class="px-2 py-1 rounded-full text-xs font-bold"
                :class="
                  user.is_active
                    ? 'bg-success/20 text-success'
                    : 'bg-error/20 text-error'
                "
              >
                {{ user.is_active ? "Active" : "Inactive" }}
              </span>
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <button
                  @click.stop="editUser(user)"
                  class="p-2 hover:bg-primary/8 rounded-full text-primary"
                  title="Edit"
                  aria-label="Edit"
                >
                  <span class="material-icons text-[20px]">edit</span>
                </button>
                <button
                  @click.stop="confirmDelete(user)"
                  class="p-2 hover:bg-primary/8 rounded-full text-error"
                  title="Delete"
                  aria-label="Delete"
                  :disabled="isCurrentUser(user)"
                >
                  <span class="material-icons text-[20px]">delete</span>
                </button>
              </div>
            </td>
          </tr>
          <tr v-if="users.length === 0 && !loading">
            <td colspan="7" class="px-6 py-10 text-center text-muted">
              No users found.
            </td>
          </tr>
        </tbody>
      </table>
    </TableCard>
  </div>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import userService from "../../services/userService";
import { useAuthStore } from "../../stores/auth";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import { apiErrorMessage } from "../../utils/apiErrors";
import { formatMoney } from "../../utils/currencies";
import { useLedgerCurrency } from "../../composables/useLedgerCurrency";

//: An approval limit is an amount in the ledger's currency, which is the one the
//: settings row records (Q-09).
const { currency, load: loadCurrency } = useLedgerCurrency();

const navActions = [
  {
    key: "new-user",
    label: "New User",
    icon: "person_add",
    to: "/settings/users/new",
  },
];

const router = useRouter();
const authStore = useAuthStore();
const users = ref([]);
const loading = ref(false);
const error = ref("");

const fetchUsers = async () => {
  loading.value = true;
  error.value = "";
  try {
    const response = await userService.getUsers();
    users.value = response.data || [];
  } catch (err) {
    console.error("Failed to fetch users:", err);
    error.value = apiErrorMessage(err, "The users could not be read.");
  } finally {
    loading.value = false;
  }
};

const isCurrentUser = (user) => {
  return authStore.user && authStore.user.username === user.username;
};

/**
 * The form edits in place: there is one route for it, and an edit is that route
 * with the account named in the query. Inventing a second route would mean a
 * second lazy import of the same component for no difference on the screen.
 */
const editUser = (user) => {
  router.push({ name: "UserCreate", query: { user: user.id } });
};

//: `null` permissions means every module, and an administrator is never limited.
const moduleSummary = (user) => {
  if (user.is_admin || user.permissions === null) return "All modules";
  const count = Array.isArray(user.permissions) ? user.permissions.length : 0;
  return `${count} ${count === 1 ? "module" : "modules"}`;
};

//: A blank limit is no limit — and an administrator is not limited at all.
const approvalLimit = (user) => {
  if (user.is_admin) return "No limit";
  if (user.approval_limit === null || user.approval_limit === undefined) {
    return "No limit";
  }
  return formatMoney(user.approval_limit, currency.value);
};

const confirmDelete = async (user) => {
  if (confirm(`Are you sure you want to delete user "${user.username}"?`)) {
    try {
      await userService.deleteUser(user.id);
      fetchUsers();
    } catch (err) {
      console.error("Failed to delete user:", err);
      error.value = apiErrorMessage(err, "Failed to delete user.");
    }
  }
};

onMounted(() => {
  loadCurrency();
  fetchUsers();
});
</script>
