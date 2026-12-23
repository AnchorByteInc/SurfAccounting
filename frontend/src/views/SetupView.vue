<template>
  <AuthLayout>
    <div class="space-y-8 animate-fade-in">
      <div>
        <h2 class="text-3xl font-extrabold text-on-surface">
          Set up Surf Accounting
        </h2>
        <p class="mt-2 text-muted font-medium">
          This installation has no accounts yet. Create the administrator
          account and choose its password — nothing is shipped with a default
          one.
        </p>
      </div>

      <form class="space-y-6" novalidate @submit.prevent="handleSubmit">
        <div class="space-y-4">
          <div class="form-group">
            <label for="username" class="form-label">Username</label>
            <input
              id="username"
              v-model="form.username"
              name="username"
              type="text"
              autocomplete="username"
              required
              class="form-input"
              placeholder="admin"
            />
            <FormFieldError :errors="errors.username" />
          </div>

          <div class="form-group">
            <label for="email" class="form-label">Email address</label>
            <input
              id="email"
              v-model="form.email"
              name="email"
              type="email"
              autocomplete="email"
              required
              class="form-input"
              placeholder="you@example.com"
            />
            <p class="text-xs text-muted mt-1">
              Used for password recovery. It is never shown to anyone else.
            </p>
            <FormFieldError :errors="errors.email" />
          </div>

          <div class="form-group">
            <label for="password" class="form-label">Password</label>
            <input
              id="password"
              v-model="form.password"
              name="new-password"
              type="password"
              autocomplete="new-password"
              required
              class="form-input"
              placeholder="••••••••"
            />
            <p class="text-xs text-muted mt-1">
              At least {{ MIN_PASSWORD_LENGTH }} characters, and not your
              username or email address.
            </p>
            <FormFieldError :errors="errors.password" />
          </div>

          <div class="form-group">
            <label for="confirmation" class="form-label">
              Confirm password
            </label>
            <input
              id="confirmation"
              v-model="form.confirmation"
              name="confirm-password"
              type="password"
              autocomplete="new-password"
              required
              class="form-input"
              placeholder="••••••••"
            />
            <FormFieldError :errors="errors.confirmation" />
          </div>
        </div>

        <button
          type="submit"
          class="btn-primary w-full py-3 text-lg font-bold shadow-lg"
          :disabled="submitting"
        >
          {{ submitting ? "Creating account..." : "Create administrator" }}
        </button>

        <p v-if="error" class="text-center text-sm text-error font-bold">
          {{ error }}
        </p>
      </form>
    </div>
  </AuthLayout>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import AuthLayout from "../components/AuthLayout.vue";
import FormFieldError from "../components/FormFieldError.vue";
import setupService from "../services/setupService";
import { useAuthStore } from "../stores/auth";
import { apiErrorMessage } from "../utils/apiErrors";
import {
  MIN_PASSWORD_LENGTH,
  confirmationProblem,
  passwordProblems,
} from "../utils/passwords";
import { setNotice } from "../utils/session";

const router = useRouter();
const authStore = useAuthStore();

const form = reactive({
  username: "admin",
  email: "",
  password: "",
  confirmation: "",
});

const errors = reactive({
  username: "",
  email: "",
  password: "",
  confirmation: "",
});

const error = ref(null);
const submitting = ref(false);

onMounted(async () => {
  // Usually answered by the guard already; on a direct visit this is where the
  // pre-filled username comes from, and where a claimed installation is turned
  // away from a screen that has nothing left to do.
  const required = await authStore.checkSetup();
  if (!required) {
    router.replace("/login");
    return;
  }
  form.username = authStore.setupDefaultUsername;
});

const clearErrors = () => {
  Object.keys(errors).forEach((field) => {
    errors[field] = "";
  });
};

const validate = () => {
  clearErrors();
  const username = form.username.trim();
  const email = form.email.trim();

  if (!username) errors.username = "Choose a username.";
  if (!email) {
    errors.email = "An e-mail address is required.";
  } else if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
    errors.email = "That does not look like an e-mail address.";
  }

  errors.password =
    passwordProblems(form.password, { username, email })[0] || "";
  errors.confirmation = confirmationProblem(form.password, form.confirmation);

  return !Object.values(errors).some(Boolean);
};

const handleSubmit = async () => {
  error.value = null;
  if (!validate()) return;

  submitting.value = true;
  try {
    const response = await setupService.complete({
      username: form.username.trim(),
      email: form.email.trim(),
      password: form.password,
    });

    // The installation is claimed now: a cached "required" would send the next
    // navigation straight back to this screen.
    authStore.markSetupComplete();
    setNotice(
      response.data?.message ||
        "Setup complete. Sign in with the password you chose.",
    );
    router.push("/login");
  } catch (err) {
    error.value = apiErrorMessage(
      err,
      "Could not set up this installation. Please try again.",
    );

    // Another tab (or a replay) claimed the installation first: the form has
    // nothing left to do, so the way forward is the sign-in screen.
    if (err.response?.data?.error === "already_set_up") {
      authStore.markSetupComplete();
      setNotice(error.value);
      router.push("/login");
    }
  } finally {
    submitting.value = false;
  }
};
</script>
