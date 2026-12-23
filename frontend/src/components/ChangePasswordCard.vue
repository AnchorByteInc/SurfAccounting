<template>
  <section class="card">
    <h2 class="text-xl font-bold mb-2">Password</h2>
    <p class="text-sm text-muted mb-6">
      Changing your password signs out every other session, including any that
      was opened with the old one. This one stays signed in.
    </p>

    <form @submit.prevent="handleSubmit" novalidate class="space-y-4">
      <div>
        <label class="form-label" for="current_password"
          >Current password</label
        >
        <input
          id="current_password"
          v-model="form.currentPassword"
          type="password"
          autocomplete="current-password"
          required
          class="form-input"
          placeholder="••••••••"
        />
        <FormFieldError :errors="errors.currentPassword" />
      </div>

      <div>
        <label class="form-label" for="new_password">New password</label>
        <input
          id="new_password"
          v-model="form.newPassword"
          type="password"
          autocomplete="new-password"
          required
          class="form-input"
          placeholder="••••••••"
        />
        <p class="text-xs text-muted mt-1">
          At least {{ MIN_PASSWORD_LENGTH }} characters, and not your username
          or email address.
        </p>
        <FormFieldError :errors="errors.newPassword" />
      </div>

      <div>
        <label class="form-label" for="confirm_password">
          Confirm new password
        </label>
        <input
          id="confirm_password"
          v-model="form.confirmation"
          type="password"
          autocomplete="new-password"
          required
          class="form-input"
          placeholder="••••••••"
        />
        <FormFieldError :errors="errors.confirmation" />
      </div>

      <p v-if="error" class="text-error text-sm" role="alert">{{ error }}</p>
      <p v-if="message" class="text-success text-sm" role="status">
        {{ message }}
      </p>

      <div class="pt-2 flex justify-end">
        <button type="submit" class="btn-primary" :disabled="submitting">
          {{ submitting ? "Saving..." : "Change password" }}
        </button>
      </div>
    </form>
  </section>
</template>

<script setup>
// Changing your own password, as a card rather than a page: it is one section of
// the account settings, and the only place a password is set from a signed-in
// session (the reset flow handles the case where there is no session).
import { reactive, ref } from "vue";
import FormFieldError from "./FormFieldError.vue";
import { useAuthStore } from "../stores/auth";
import {
  MIN_PASSWORD_LENGTH,
  confirmationProblem,
  passwordProblems,
} from "../utils/passwords";

const authStore = useAuthStore();

const form = reactive({
  currentPassword: "",
  newPassword: "",
  confirmation: "",
});

const errors = reactive({
  currentPassword: "",
  newPassword: "",
  confirmation: "",
});

const error = ref(null);
const message = ref(null);
const submitting = ref(false);

const clearErrors = () => {
  Object.keys(errors).forEach((field) => {
    errors[field] = "";
  });
};

const validate = () => {
  clearErrors();
  const user = authStore.user || {};

  if (!form.currentPassword) {
    errors.currentPassword = "Enter your current password.";
  }

  errors.newPassword =
    passwordProblems(form.newPassword, {
      username: user.username,
      email: user.email,
    })[0] || "";

  if (!errors.newPassword && form.newPassword === form.currentPassword) {
    errors.newPassword = "The new password must be different.";
  }

  errors.confirmation = confirmationProblem(
    form.newPassword,
    form.confirmation,
  );

  return !Object.values(errors).some(Boolean);
};

const handleSubmit = async () => {
  error.value = null;
  message.value = null;
  if (!validate()) return;

  submitting.value = true;
  try {
    const response = await authStore.changePassword(
      form.currentPassword,
      form.newPassword,
    );
    // The call ends the session this form was opened in; the store has already
    // stored the pair the API returned, so the person stays signed in.
    form.currentPassword = "";
    form.newPassword = "";
    form.confirmation = "";
    message.value = response?.message || "Password changed.";
  } catch (err) {
    error.value = err.message || "Could not change your password.";
  } finally {
    submitting.value = false;
  }
};
</script>
