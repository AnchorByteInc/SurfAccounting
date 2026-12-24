<script setup>
import { ref, onMounted } from "vue";
import { useAuthStore } from "../stores/auth";
import userService from "../services/userService";
import { useRouter, RouterLink } from "vue-router";
import AuthLayout from "../components/AuthLayout.vue";
import { apiErrorMessage } from "../utils/apiErrors";
import { takeNotice } from "../utils/session";

const authStore = useAuthStore();
const router = useRouter();

const username = ref("");
const password = ref("");
const email = ref("");
const resetToken = ref("");
const newPassword = ref("");
// The second step (M-17): the pending token the API issued instead of a session,
// and the code that turns it into one.
const mfaToken = ref("");
const mfaCode = ref("");
const error = ref(null);
const message = ref(null);
const view = ref("login"); // 'login', 'mfa', 'forgot', 'reset'

/**
 * The reset link carries its token in the fragment (`/login#token=…`), which a
 * browser never sends to a server — so it cannot land in an access log or in a
 * `Referer`. It is read here and immediately wiped from the address bar, so it
 * is not left in the history entry either.
 */
const readResetToken = () => {
  const hash = window.location.hash || "";
  if (!hash.startsWith("#")) return "";

  const token = new URLSearchParams(hash.slice(1)).get("token") || "";
  if (token) {
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${window.location.search}`,
    );
  }
  return token;
};

onMounted(() => {
  const token = readResetToken();
  if (token) {
    resetToken.value = token;
    view.value = "reset";
  }

  // Why the last session ended, or that setup just completed: the client parks
  // it on the way here, because a redirect cannot carry a message.
  const notice = takeNotice();
  if (notice) message.value = notice;
});

const handleLogin = async () => {
  error.value = null;
  message.value = null;
  try {
    const result = await authStore.login(username.value, password.value);
    // The password was right but the account has a second factor: there is no
    // session yet, only a token good for one call, so the screen asks for the
    // code instead of going anywhere.
    if (result?.mfa_required) {
      mfaToken.value = result.mfa_token;
      mfaCode.value = "";
      view.value = "mfa";
      return;
    }
    router.push("/");
  } catch (err) {
    // The API says which of the three it is — a locked account, a disabled
    // account, or a wrong password — and a blanket sentence hides the two the
    // person could act on.
    error.value = err.message || "Sign-in failed. Please try again.";
  }
};

/**
 * The code step: six digits from the app, or one of the recovery codes handed out
 * at enrolment. Both go to the same endpoint, and a recovery code is spent by
 * being used, so there is nothing here to choose between.
 */
const handleVerifyMfa = async () => {
  error.value = null;
  message.value = null;
  try {
    await authStore.verifyMfa(mfaToken.value, mfaCode.value);
    router.push("/");
  } catch (err) {
    // "That code is not correct. Enter the code the app is showing now." is worth
    // showing as it came: a wrong digit and an expired attempt are different
    // problems with different next steps.
    error.value = err.message || "That code could not be checked.";
  }
};

const backToSignIn = () => {
  // The pending token is spent by going back, and the password is cleared so a
  // half-finished sign-in does not sit in the form behind it.
  view.value = "login";
  mfaToken.value = "";
  mfaCode.value = "";
  password.value = "";
  error.value = null;
  message.value = null;
};

const handleForgotPassword = async () => {
  error.value = null;
  message.value = null;
  try {
    const response = await userService.forgotPassword(email.value);
    message.value = response.data.msg;
  } catch (err) {
    error.value = apiErrorMessage(err, "Failed to process request");
  }
};

const handleResetPassword = async () => {
  error.value = null;
  message.value = null;
  try {
    await userService.resetPassword({
      token: resetToken.value,
      password: newPassword.value,
    });
    message.value = "Password reset successfully. You can now login.";
    view.value = "login";
  } catch (err) {
    error.value = apiErrorMessage(err, "Failed to reset password");
  }
};
</script>

<template>
  <AuthLayout>
    <!-- Login Form -->
    <div v-if="view === 'login'" class="space-y-8 animate-fade-in">
      <div>
        <h2 class="text-3xl font-extrabold text-on-surface">Welcome back</h2>
        <p class="mt-2 text-muted font-medium">
          Please enter your details to sign in
        </p>
      </div>

      <form class="space-y-6" @submit.prevent="handleLogin">
        <div class="space-y-4">
          <div class="form-group">
            <label for="username" class="form-label">Username</label>
            <input
              id="username"
              v-model="username"
              name="username"
              type="text"
              autocomplete="username"
              required
              class="form-input"
              placeholder="Enter your username"
            />
          </div>
          <div class="form-group">
            <label for="password" class="form-label">Password</label>
            <input
              id="password"
              v-model="password"
              name="password"
              type="password"
              autocomplete="current-password"
              required
              class="form-input"
              placeholder="••••••••"
            />
          </div>
        </div>

        <div class="flex items-center justify-end">
          <a
            href="#"
            @click.prevent="view = 'forgot'"
            class="text-sm font-bold text-primary hover:opacity-80 transition-opacity"
          >
            Forgot password?
          </a>
        </div>

        <button
          type="submit"
          class="btn-primary w-full py-3 text-lg font-bold shadow-lg"
        >
          Sign in
        </button>

        <p v-if="error" class="text-center text-sm text-error font-bold">
          {{ error }}
        </p>
        <p v-if="message" class="text-center text-sm text-success font-bold">
          {{ message }}
        </p>

        <!--
          Only an installation that has not been claimed yet has a setup screen;
          the router sends a visit here straight to it in that case, so this is
          the way back if that answer went stale.
        -->
        <p
          v-if="authStore.setupRequired"
          class="text-center text-sm text-muted"
        >
          First time here?
          <RouterLink
            to="/setup"
            class="font-bold text-primary hover:opacity-80"
          >
            Set up this installation
          </RouterLink>
        </p>
      </form>
    </div>

    <!-- Second factor: the code that turns the pending token into a session -->
    <div v-if="view === 'mfa'" class="space-y-8 animate-fade-in">
      <div>
        <button
          type="button"
          @click="backToSignIn"
          class="flex items-center text-primary font-bold mb-4 hover:translate-x-[-4px] transition-transform"
        >
          <span class="material-icons mr-1">arrow_back</span> Back to sign in
        </button>
        <h2 class="text-3xl font-extrabold text-on-surface">
          Two-step verification
        </h2>
        <p class="mt-2 text-muted font-medium">
          Enter the six-digit code from your authenticator app for
          {{ username }}.
        </p>
      </div>

      <form class="space-y-6" @submit.prevent="handleVerifyMfa">
        <div class="form-group">
          <label for="mfaCode" class="form-label">Verification code</label>
          <input
            id="mfaCode"
            v-model="mfaCode"
            name="mfaCode"
            type="text"
            inputmode="numeric"
            autocomplete="one-time-code"
            maxlength="32"
            required
            class="form-input"
            placeholder="123456"
          />
          <p class="text-xs text-muted mt-2">
            Lost the device? A recovery code works here too, and is used up when
            it is entered.
          </p>
        </div>

        <button
          type="submit"
          class="btn-primary w-full py-3 text-lg font-bold shadow-lg"
        >
          Verify and sign in
        </button>

        <p v-if="error" class="text-center text-sm text-error font-bold">
          {{ error }}
        </p>
        <p v-if="message" class="text-center text-sm text-success font-bold">
          {{ message }}
        </p>
      </form>
    </div>

    <!-- Forgot Password Form -->
    <div v-if="view === 'forgot'" class="space-y-8 animate-fade-in">
      <div>
        <button
          @click="view = 'login'"
          class="flex items-center text-primary font-bold mb-4 hover:translate-x-[-4px] transition-transform"
        >
          <span class="material-icons mr-1">arrow_back</span> Back
        </button>
        <h2 class="text-3xl font-extrabold text-on-surface">
          Forgot password?
        </h2>
        <p class="mt-2 text-muted font-medium">
          Don't worry, we'll send you reset instructions.
        </p>
      </div>

      <form class="space-y-6" @submit.prevent="handleForgotPassword">
        <div class="form-group">
          <label for="email" class="form-label">Email address</label>
          <input
            id="email"
            v-model="email"
            type="email"
            required
            class="form-input"
            placeholder="your@email.com"
          />
        </div>

        <button
          type="submit"
          class="btn-primary w-full py-3 text-lg font-bold shadow-lg"
        >
          Send reset link
        </button>

        <p v-if="error" class="text-center text-sm text-error font-bold">
          {{ error }}
        </p>
        <p v-if="message" class="text-center text-sm text-success font-bold">
          {{ message }}
        </p>
      </form>
    </div>

    <!-- Reset Password Form -->
    <div v-if="view === 'reset'" class="space-y-8 animate-fade-in">
      <div>
        <h2 class="text-3xl font-extrabold text-on-surface">
          Set new password
        </h2>
        <p class="mt-2 text-muted font-medium">
          Choose a strong password for your account.
        </p>
      </div>

      <form class="space-y-6" @submit.prevent="handleResetPassword">
        <div class="form-group">
          <label for="newPassword" class="form-label">New Password</label>
          <input
            id="newPassword"
            v-model="newPassword"
            type="password"
            autocomplete="new-password"
            required
            class="form-input"
            placeholder="••••••••"
          />
        </div>

        <button
          type="submit"
          class="btn-primary w-full py-3 text-lg font-bold shadow-lg"
        >
          Update password
        </button>

        <p v-if="error" class="text-center text-sm text-error font-bold">
          {{ error }}
        </p>
      </form>
    </div>
  </AuthLayout>
</template>
