<template>
  <div class="max-w-2xl mx-auto space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <div class="card">
      <h2 class="mb-2">{{ isEdit ? "Edit User" : "New User" }}</h2>
      <p class="text-sm text-muted mb-6">
        <template v-if="isEdit">
          Changing the password here ends every session that account has open.
        </template>
        <template v-else>
          The password has to be at least {{ MIN_PASSWORD_LENGTH }} characters
          and must not be the username or the e-mail address.
        </template>
      </p>

      <p v-if="loadError" class="text-error text-sm mb-4" role="alert">
        {{ loadError }}
      </p>

      <!--
        Why the last save was refused, at the top of the form rather than beside
        the buttons at its foot, where a long form hides it.
      -->
      <FormAlert class="mb-4" :message="error" @dismiss="error = ''" />

      <form
        ref="formRef"
        @submit.prevent="handleSubmit"
        class="space-y-4"
        novalidate
      >
        <div class="form-group">
          <label class="form-label" for="username">Username</label>
          <input
            v-model="user.username"
            id="username"
            type="text"
            required
            autocomplete="off"
            class="form-input"
            placeholder="Enter username"
          />
          <FormFieldError :errors="errors.username" />
        </div>

        <div class="form-group">
          <label class="form-label" for="email">Email</label>
          <input
            v-model="user.email"
            id="email"
            type="email"
            required
            autocomplete="off"
            class="form-input"
            placeholder="Enter email address"
          />
          <FormFieldError :errors="errors.email" />
        </div>

        <div class="form-group">
          <label class="form-label" for="password">
            {{ isEdit ? "New password" : "Password" }}
          </label>
          <input
            v-model="user.password"
            id="password"
            type="password"
            :required="!isEdit"
            autocomplete="new-password"
            class="form-input"
            :placeholder="
              isEdit ? 'Leave blank to keep the current one' : 'Enter password'
            "
          />
          <FormFieldError :errors="errors.password" />
        </div>

        <div class="flex flex-wrap gap-6 py-2">
          <div class="flex items-center gap-2">
            <input
              v-model="user.is_admin"
              id="is_admin"
              type="checkbox"
              class="rounded text-primary focus:ring-primary"
            />
            <label for="is_admin" class="text-sm font-medium">
              Administrator Access
            </label>
          </div>
          <div class="flex items-center gap-2">
            <input
              v-model="user.is_active"
              id="is_active"
              type="checkbox"
              class="rounded text-primary focus:ring-primary"
            />
            <label for="is_active" class="text-sm font-medium">
              Account is active
            </label>
          </div>
        </div>

        <p class="text-xs text-muted">
          An administrator may change everything, including the accounts
          themselves. A member does the bookkeeping, within the modules granted
          below.
        </p>

        <!--
          What a member may change (M-11). Not shown to a member at all: the route
          and the API refuse them, and a form of controls that cannot be used is
          worse than no form.
        -->
        <template v-if="authStore.isAdmin">
          <div class="pt-4 border-t border-divider space-y-4">
            <h3 class="text-lg font-bold m-0">Permissions</h3>

            <ModulePermissions
              v-model="user.permissions"
              :modules="modules"
              :disabled="Boolean(user.is_admin)"
            />

            <p v-if="user.is_admin" class="text-xs text-muted">
              An administrator is never restricted by these: the role is the
              wider grant.
            </p>

            <div class="form-group">
              <label class="form-label" for="approval_limit">
                Approval limit
              </label>
              <input
                v-model="user.approval_limit"
                id="approval_limit"
                type="number"
                min="0"
                step="0.01"
                class="form-input"
                placeholder="No limit"
              />
              <p class="text-xs text-muted mt-1">
                Leave blank for no limit. Documents, payments and journal
                entries above this need an administrator.
              </p>
              <FormFieldError :errors="errors.approval_limit" />
            </div>
          </div>
        </template>
      </form>
    </div>
  </div>
</template>

<script setup>
// Creating and editing an account.
//
// There is one route for both (`/settings/users/new`, with `?user=<id>` for an
// edit) because the two forms ask the same questions and the only difference is
// the password: it is required when the account is created and optional when it
// is changed, where a blank field means "leave it alone".
//
// The module list and the labels come from `GET /api/permissions` rather than
// from a list in this file: a permission the API does not enforce must not be
// offered, and a module added later shows up without the SPA changing.
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import userService from "../../services/userService";
import FormFieldError from "../../components/FormFieldError.vue";
import FormAlert from "../../components/FormAlert.vue";
import ModulePermissions from "../../components/ModulePermissions.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { useAuthStore } from "../../stores/auth";
import { apiErrorMessage, fieldErrors } from "../../utils/apiErrors";
import { submitForm } from "../../utils/forms";
import { saveCancelActions } from "../../utils/navActions";
import { MIN_PASSWORD_LENGTH } from "../../utils/passwords";

const route = useRoute();
const router = useRouter();
const authStore = useAuthStore();

const submitting = ref(false);
//: The form element, so Save in the action bar submits it — and the browser's own
//: `required` checks still run.
const formRef = ref(null);
const error = ref("");
const loadError = ref("");
const errors = ref({});
const modules = ref([]);

const editingId = computed(() => {
  const id = Number(route.query?.user);
  return Number.isInteger(id) && id > 0 ? id : null;
});
const isEdit = computed(() => editingId.value !== null);

const user = ref({
  username: "",
  email: "",
  password: "",
  is_admin: false,
  is_active: true,
  // `null` is "every module", which is what the column means by NULL.
  permissions: null,
  approval_limit: "",
});

const fetchModules = async () => {
  try {
    const response = await userService.getPermissions();
    modules.value = (response.data?.modules || []).map((module) => ({
      key: module.key,
      label: module.label,
    }));
  } catch (err) {
    // The form still works: an account with no module list is unrestricted, and
    // the component says the list could not be read.
    console.error("Failed to read the module list:", err);
  }
};

const fetchUser = async () => {
  try {
    // There is no single-user endpoint; the list is small and already answers
    // with everything the form needs.
    const response = await userService.getUsers();
    const users = response.data || [];
    const found = users.find((candidate) => candidate.id === editingId.value);
    if (!found) {
      loadError.value = "That account no longer exists.";
      return;
    }

    user.value = {
      username: found.username || "",
      email: found.email || "",
      password: "",
      is_admin: Boolean(found.is_admin),
      is_active: found.is_active !== false,
      permissions: Array.isArray(found.permissions) ? found.permissions : null,
      // The API answers with a decimal string ("1000.0000"); the input reads
      // better without the padding, and "1000" is the same limit.
      approval_limit:
        found.approval_limit === null || found.approval_limit === undefined
          ? ""
          : String(Number(found.approval_limit)),
    };
  } catch (err) {
    console.error("Failed to read the account:", err);
    loadError.value = apiErrorMessage(err, "That account could not be read.");
  }
};

const payload = () => {
  const limit = String(user.value.approval_limit ?? "").trim();
  const data = {
    username: user.value.username,
    email: user.value.email,
    is_admin: user.value.is_admin,
    is_active: user.value.is_active,
    // `null` for every module, or the list of keys — never an empty string.
    permissions: user.value.permissions,
    // A blank limit is "no limit", which the API stores as NULL.
    approval_limit: limit === "" ? null : limit,
  };

  // On an edit a blank password means "keep the current one", so the key is left
  // out rather than sent empty — the API would refuse it, and rightly so.
  if (user.value.password) data.password = user.value.password;

  return data;
};

const handleSubmit = async () => {
  submitting.value = true;
  error.value = "";
  errors.value = {};
  try {
    if (isEdit.value) {
      await userService.updateUser(editingId.value, payload());
    } else {
      await userService.createUser(payload());
    }
    router.push("/settings/users");
  } catch (err) {
    console.error("Failed to save the user:", err);
    errors.value = fieldErrors(err);
    if (Object.keys(errors.value).length === 0) {
      error.value = apiErrorMessage(err, "The user could not be saved.");
    }
  } finally {
    submitting.value = false;
  }
};

onMounted(() => {
  fetchModules();
  if (isEdit.value) fetchUser();
});

// Save leads the bar and Cancel leaves, both with their word — the same pair every
// other form offers.
const navActions = computed(() =>
  saveCancelActions({
    onSave: submitForm(formRef),
    onCancel: () => router.push("/settings/users"),
    busy: submitting.value,
  }),
);
</script>
