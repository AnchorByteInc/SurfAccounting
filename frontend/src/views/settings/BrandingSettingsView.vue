<template>
  <div class="max-w-2xl mx-auto pb-12">
    <div class="card">
      <h2 class="text-xl font-bold mb-6">Business & Branding Settings</h2>

      <p v-if="errorMessage" class="text-error text-sm mb-4" role="alert">
        {{ errorMessage }}
      </p>

      <form @submit.prevent="saveSettings" class="space-y-4">
        <div>
          <label class="form-label" for="business_name">Business Name</label>
          <input
            id="business_name"
            v-model="settings.business_name"
            type="text"
            required
            placeholder="e.g. My Awesome Company"
            class="form-input"
          />
          <FormFieldError :errors="errors.business_name" />
        </div>

        <div>
          <label class="form-label" for="email">Business Email</label>
          <input
            id="email"
            v-model="settings.email"
            type="email"
            placeholder="email@example.com"
            class="form-input"
          />
          <FormFieldError :errors="errors.email" />
        </div>

        <div>
          <label class="form-label" for="address">Address</label>
          <input
            id="address"
            v-model="settings.address"
            type="text"
            placeholder="Business Address"
            class="form-input"
          />
          <FormFieldError :errors="errors.address" />
        </div>

        <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label class="form-label" for="city">City</label>
            <input
              id="city"
              v-model="settings.city"
              type="text"
              placeholder="City"
              class="form-input"
            />
            <FormFieldError :errors="errors.city" />
          </div>
          <div>
            <label class="form-label" for="state">State</label>
            <input
              id="state"
              v-model="settings.state"
              type="text"
              placeholder="State"
              class="form-input"
            />
            <FormFieldError :errors="errors.state" />
          </div>
          <div>
            <label class="form-label" for="zip">Zip Code</label>
            <input
              id="zip"
              v-model="settings.zip"
              type="text"
              placeholder="Zip Code"
              class="form-input"
            />
            <FormFieldError :errors="errors.zip" />
          </div>
        </div>

        <div>
          <label class="form-label" for="default_currency">
            Default Currency
          </label>
          <input
            id="default_currency"
            v-model="settings.default_currency"
            type="text"
            required
            maxlength="3"
            placeholder="USD"
            class="form-input w-24"
          />
          <FormFieldError :errors="errors.default_currency" />
        </div>

        <div class="pt-4 border-t border-divider">
          <h3 class="text-lg font-bold mb-4">Branding Logos</h3>

          <div class="space-y-6">
            <div>
              <LogoUploadField
                v-model="settings.app_logo_url"
                kind="app"
                label="App Logo"
                hint="Recommended: Horizontal format. This logo appears on your PDFs."
              />
              <FormFieldError :errors="errors.app_logo_url" />
            </div>

            <div>
              <LogoUploadField
                v-model="settings.invoice_logo_url"
                kind="invoice"
                label="Invoice Logo"
                hint="Recommended: 1:1 or 2:1 aspect ratio. PNG or SVG preferred."
                size="lg"
              />
              <FormFieldError :errors="errors.invoice_logo_url" />
            </div>
          </div>
        </div>

        <div class="pt-6 flex justify-end gap-3">
          <button type="button" @click="router.back()" class="btn-secondary">
            Cancel
          </button>
          <button type="submit" :disabled="submitting" class="btn-primary">
            {{ submitting ? "Saving..." : "Save Changes" }}
          </button>
        </div>
      </form>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from "vue";
import { useRouter } from "vue-router";
import settingsService from "../../services/settingsService";
import LogoUploadField from "../../components/LogoUploadField.vue";
import FormFieldError from "../../components/FormFieldError.vue";
import { apiErrorMessage, fieldErrors } from "../../utils/apiErrors";

const router = useRouter();
const submitting = ref(false);
const settingsId = ref(null);
const errors = ref({});
const errorMessage = ref("");

const settings = ref({
  business_name: "",
  address: "",
  city: "",
  state: "",
  zip: "",
  email: "",
  default_currency: "USD",
  app_logo_url: "",
  invoice_logo_url: "",
});

const fetchSettings = async () => {
  try {
    const response = await settingsService.getSettingsList();
    if (response.data.settings && response.data.settings.length > 0) {
      const s = response.data.settings[0];
      settings.value = {
        business_name: s.business_name || "",
        address: s.address || "",
        city: s.city || "",
        state: s.state || "",
        zip: s.zip || "",
        email: s.email || "",
        default_currency: s.default_currency || "USD",
        app_logo_url: s.app_logo_url || "",
        invoice_logo_url: s.invoice_logo_url || "",
      };
      settingsId.value = s.id;
    }
  } catch (error) {
    console.error("Failed to fetch settings:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to load the current settings.",
    );
  }
};

const saveSettings = async () => {
  submitting.value = true;
  errors.value = {};
  errorMessage.value = "";

  try {
    // The settings row is created the first time the form is saved; every save
    // after that updates it.
    if (settingsId.value) {
      await settingsService.updateSettings(settingsId.value, settings.value);
    } else {
      await settingsService.createSettings(settings.value);
    }
    router.push("/settings");
  } catch (error) {
    console.error("Failed to save settings:", error);
    errors.value = fieldErrors(error);
    // The API reports a rejected field under that field's name; anything else
    // (a server error, a lost connection) needs a message of its own.
    if (Object.keys(errors.value).length === 0) {
      errorMessage.value = apiErrorMessage(error, "Failed to save settings.");
    }
  } finally {
    submitting.value = false;
  }
};

onMounted(fetchSettings);
</script>
