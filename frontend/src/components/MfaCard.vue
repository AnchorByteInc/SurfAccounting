<template>
  <section class="card">
    <div class="flex items-start justify-between gap-4 mb-2">
      <h2 class="text-xl font-bold">Two-factor authentication</h2>
      <span
        class="badge shrink-0"
        :class="
          enabled ? 'bg-success/20 text-success' : 'bg-primary/10 text-primary'
        "
        data-test="mfa-state"
      >
        {{ enabled ? "On" : "Off" }}
      </span>
    </div>

    <p class="text-sm text-muted mb-6">
      A six-digit code from an authenticator app, asked for after your password.
      A stolen password alone is then not enough to sign in.
      <template v-if="enabled && enrolledAt">
        On since {{ formatDateTime(enrolledAt) }}.
      </template>
    </p>

    <p v-if="error" class="text-error text-sm mb-4" role="alert">{{ error }}</p>
    <p v-if="message" class="text-sm mb-4" role="status">{{ message }}</p>

    <!--
      The recovery codes, straight after the call that issued them. They are
      shown once — no endpoint returns them again — so the warning sits above
      the list rather than after it, where it would be read too late.
    -->
    <div
      v-if="recoveryCodes.length"
      class="mb-6 rounded-[14px] border-2 border-warning/50 bg-warning/5 p-4"
      data-test="recovery-codes"
    >
      <p class="font-bold text-on-surface mb-2 flex items-center gap-2">
        <span class="material-icons text-[20px] text-warning">warning</span>
        Store these recovery codes now
      </p>
      <p class="text-sm text-muted mb-3">
        Each one signs you in once, if you lose the device. They will not be
        shown again, and the ones you had before no longer work.
      </p>
      <ol
        class="grid grid-cols-1 sm:grid-cols-2 gap-1 font-mono text-sm text-on-surface mb-4 list-none p-0 m-0"
      >
        <li v-for="code in recoveryCodes" :key="code" class="select-all">
          {{ code }}
        </li>
      </ol>
      <div class="flex justify-end">
        <button type="button" class="btn-primary" @click="recoveryCodes = []">
          I have stored them
        </button>
      </div>
    </div>

    <!-- Off, and not enrolling yet -->
    <div v-if="!enabled && !enrolment" class="flex justify-end">
      <button type="button" class="btn-primary" @click="startEnrolment">
        <span class="material-icons text-[18px]">shield</span>
        Turn on two-factor authentication
      </button>
    </div>

    <!-- Off, enrolling: the secret, then the code that proves it arrived -->
    <div v-if="!enabled && enrolment" class="space-y-6" data-test="enrolment">
      <p class="text-sm text-on-surface">
        {{ enrolment.message }}
      </p>

      <div>
        <p class="form-label mb-1">1. Add this secret to your app</p>
        <div class="flex items-center gap-2 bg-surface-variant rounded-lg p-3">
          <code
            class="flex-1 text-sm break-all select-all font-mono"
            data-test="mfa-secret"
            >{{ groupedSecret }}</code
          >
          <CopyButton :text="enrolment.secret" title="Copy the secret" />
        </div>
        <p class="text-xs text-muted mt-1">
          Choose "enter a setup key" in the app, then paste this. The spaces are
          there to be read, not typed.
        </p>
      </div>

      <div>
        <p class="form-label mb-1">2. Or paste this URI instead</p>
        <div class="flex items-center gap-2 bg-surface-variant rounded-lg p-3">
          <code
            class="flex-1 text-xs break-all select-all font-mono"
            data-test="mfa-uri"
            >{{ enrolment.otpauth_uri }}</code
          >
          <CopyButton :text="enrolment.otpauth_uri" title="Copy the URI" />
        </div>
      </div>

      <form @submit.prevent="confirmEnrolment">
        <label class="form-label" for="mfa-confirm-code">
          3. Enter the code the app shows
        </label>
        <input
          id="mfa-confirm-code"
          v-model="code"
          type="text"
          inputmode="numeric"
          autocomplete="one-time-code"
          maxlength="32"
          required
          class="form-input"
          placeholder="123456"
        />
        <div class="flex flex-wrap justify-end gap-3 pt-4">
          <button type="button" class="btn-secondary" @click="cancelEnrolment">
            Cancel
          </button>
          <button type="submit" class="btn-primary" :disabled="busy">
            {{ busy ? "Checking..." : "Confirm and turn on" }}
          </button>
        </div>
      </form>
    </div>

    <!-- On: removing it, or replacing the recovery codes, both cost the password -->
    <div v-if="enabled" class="space-y-4">
      <div>
        <label class="form-label" for="mfa-password">Your password</label>
        <input
          id="mfa-password"
          v-model="password"
          type="password"
          autocomplete="current-password"
          class="form-input"
          placeholder="••••••••"
        />
        <p class="text-xs text-muted mt-1">
          Both actions below are confirmed with your password: a session left
          open in a browser must not be able to remove the factor that protects
          the account.
        </p>
      </div>

      <div class="flex flex-wrap justify-end gap-3">
        <button
          type="button"
          class="btn-secondary"
          :disabled="busy || !password"
          @click="regenerateCodes"
        >
          New recovery codes
        </button>
        <button
          type="button"
          class="btn-error"
          :disabled="busy || !password"
          @click="disableMfa"
        >
          Turn off
        </button>
      </div>
    </div>
  </section>
</template>

<script setup>
// The second factor on the account screen (M-17).
//
// It is a card rather than a page for the same reason `ChangePasswordCard` is:
// it is one section of "my account", and it is the only place the factor is
// turned on or off from a signed-in session.
//
// Two things about the shape are deliberate:
//
// * **No QR code.** A QR library would be a dependency for an image of a string
//   the app also shows in full, so the secret and the `otpauth://` URI are given
//   as text to copy. Every authenticator app accepts a typed setup key.
// * **The recovery codes are shown once**, in the answer to the call that issued
//   them, and there is no way to read them back. The warning is above the list
//   because a person who scrolls past it has lost them.
import { computed, ref, watch } from "vue";
import CopyButton from "./CopyButton.vue";
import mfaService from "../services/mfaService";
import { useAuthStore } from "../stores/auth";
import { apiErrorMessage } from "../utils/apiErrors";
import { formatDateTime } from "../utils/dates";

const authStore = useAuthStore();

// The state starts from the account the store already holds, and follows it if
// the store re-reads the account while this card is open. The calls below set it
// directly too, so the card answers immediately rather than waiting for the
// re-read.
const enabled = ref(Boolean(authStore.user?.mfa_enabled));
const enrolledAt = ref(authStore.user?.mfa_enrolled_at || "");

watch(
  () => authStore.user?.mfa_enabled,
  (value) => {
    if (typeof value === "boolean") enabled.value = value;
  },
);

const enrolment = ref(null);
const code = ref("");
const password = ref("");
const recoveryCodes = ref([]);
const busy = ref(false);
const error = ref("");
const message = ref("");

// A secret is handed over in groups of four: it is read and typed back far more
// reliably than thirty-two characters in a row.
const groupedSecret = computed(() => {
  const secret = enrolment.value?.secret || "";
  return secret.match(/.{1,4}/g)?.join(" ") ?? secret;
});

const refreshAccount = async () => {
  try {
    await authStore.fetchUser();
  } catch {
    // The card already knows the answer the API just gave; a re-read that fails
    // changes nothing it shows.
  }
};

const startEnrolment = async () => {
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    const response = await mfaService.enroll();
    enrolment.value = response.data;
    code.value = "";
  } catch (err) {
    error.value = apiErrorMessage(
      err,
      "Two-factor authentication could not be set up.",
    );
  } finally {
    busy.value = false;
  }
};

const cancelEnrolment = () => {
  // Nothing was turned on: an unconfirmed enrolment is a secret stored on the
  // account that no sign-in asks for, and starting again replaces it.
  enrolment.value = null;
  code.value = "";
  error.value = "";
  message.value = "";
};

const confirmEnrolment = async () => {
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    const response = await mfaService.confirm(code.value);
    const data = response.data || {};
    enabled.value = true;
    enrolledAt.value = data.mfa_enrolled_at || "";
    recoveryCodes.value = Array.isArray(data.recovery_codes)
      ? data.recovery_codes
      : [];
    enrolment.value = null;
    code.value = "";
    message.value = data.message || "Two-factor authentication is on.";
    await refreshAccount();
  } catch (err) {
    error.value = apiErrorMessage(
      err,
      "That code could not be confirmed. Check the clock on the device and try the code it shows now.",
    );
  } finally {
    busy.value = false;
  }
};

const disableMfa = async () => {
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    const response = await mfaService.disable(password.value);
    const data = response.data || {};
    enabled.value = false;
    enrolledAt.value = "";
    recoveryCodes.value = [];
    password.value = "";
    message.value =
      data.message ||
      "Two-factor authentication is off. Signing in asks for your password only.";
    await refreshAccount();
  } catch (err) {
    error.value = apiErrorMessage(
      err,
      "Two-factor authentication was not changed.",
    );
  } finally {
    busy.value = false;
  }
};

const regenerateCodes = async () => {
  busy.value = true;
  error.value = "";
  message.value = "";
  try {
    const response = await mfaService.regenerateRecoveryCodes(password.value);
    const data = response.data || {};
    recoveryCodes.value = Array.isArray(data.recovery_codes)
      ? data.recovery_codes
      : [];
    password.value = "";
    message.value = data.message || "New recovery codes.";
  } catch (err) {
    error.value = apiErrorMessage(err, "The recovery codes were not changed.");
  } finally {
    busy.value = false;
  }
};
</script>
