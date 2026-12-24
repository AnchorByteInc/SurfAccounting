<template>
  <div class="max-w-2xl mx-auto space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <div class="card">
      <h2 class="mb-6">New API Key</h2>

      <!--
        Why the last save was refused. The banner sits at the top rather than under
        the form — Save is in the action bar, so a message appended after the last
        field is one nobody sees — and it scrolls itself into view.
      -->
      <FormAlert
        class="mb-4"
        :message="errorMessage"
        @dismiss="errorMessage = ''"
      />

      <form ref="formRef" @submit.prevent="handleSubmit" class="space-y-4">
        <div class="form-group">
          <label for="name">Name</label>
          <input
            v-model="apiKey.name"
            id="name"
            type="text"
            required
            class="form-input"
            placeholder="e.g. MCP Server, CI/CD Pipeline"
          />
        </div>

        <ScopeSelector v-model="scopes" />

        <div class="form-group">
          <label for="expires_at">Expiration (optional)</label>
          <DateInput
            id="expires_at"
            v-model="apiKey.expires_at"
            :min="minDate"
          />
          <p class="text-xs text-muted mt-1">
            A key that is never used again should still stop working: without a
            date here it expires one year from today.
          </p>
        </div>
      </form>
    </div>
  </div>
</template>

<script setup>
import { ref, computed } from "vue";
import { useRouter } from "vue-router";
import apiKeyService from "../../services/apiKeyService";
import DateInput from "../../components/DateInput.vue";
import FormAlert from "../../components/FormAlert.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import ScopeSelector from "../../components/ScopeSelector.vue";
import { useNewApiKeyStore } from "../../stores/newApiKey";
import { apiErrorMessage } from "../../utils/apiErrors";
import { submitForm } from "../../utils/forms";
import { saveCancelActions } from "../../utils/navActions";

const router = useRouter();
const newApiKeyStore = useNewApiKeyStore();
const submitting = ref(false);
//: The form element, so Save in the action bar submits it — and the browser's own
//: `required` checks still run.
const formRef = ref(null);
const errorMessage = ref("");

const apiKey = ref({
  name: "",
  expires_at: "",
});

// A key starts read-only: writing has to be asked for, so an assistant wired up
// to read the ledger cannot pay an invoice by accident.
const scopes = ref(["read"]);

const minDate = computed(() => {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  return d.toISOString().split("T")[0];
});

const handleSubmit = async () => {
  submitting.value = true;
  errorMessage.value = "";
  try {
    const payload = { name: apiKey.value.name, scopes: [...scopes.value] };
    if (apiKey.value.expires_at) {
      payload.expires_at = new Date(apiKey.value.expires_at).toISOString();
    }
    const response = await apiKeyService.createApiKey(payload);

    // The key is shown once, so it is handed to the list through a one-shot
    // store rather than a query string: a URL would leave a working credential
    // in the browser's history and in every log on the way.
    newApiKeyStore.setKey(response.data?.key);
    router.push("/settings/api-keys");
  } catch (error) {
    errorMessage.value = apiErrorMessage(error, "Failed to create API key.");
  } finally {
    submitting.value = false;
  }
};

// Save leads the bar and Cancel leaves, both with their word — the same pair every
// other form offers.
const navActions = computed(() =>
  saveCancelActions({
    onSave: submitForm(formRef),
    onCancel: () => router.push("/settings/api-keys"),
    busy: submitting.value,
  }),
);
</script>
