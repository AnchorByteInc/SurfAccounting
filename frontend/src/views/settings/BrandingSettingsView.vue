<template>
  <div class="max-w-2xl mx-auto pb-12">
    <div class="card">
      <h2 class="text-xl font-bold mb-6">Business & Branding Settings</h2>
      <form @submit.prevent="saveSettings" class="space-y-4">
        <div>
          <label class="form-label">Business Name</label>
          <input
            v-model="settings.business_name"
            type="text"
            required
            placeholder="e.g. My Awesome Company"
            class="form-input"
          />
        </div>

        <div>
          <label class="form-label">Business Email</label>
          <input
            v-model="settings.email"
            type="email"
            placeholder="email@example.com"
            class="form-input"
          />
        </div>

        <div>
          <label class="form-label">Address</label>
          <input
            v-model="settings.address"
            type="text"
            placeholder="Business Address"
            class="form-input"
          />
        </div>

        <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label class="form-label">City</label>
            <input
              v-model="settings.city"
              type="text"
              placeholder="City"
              class="form-input"
            />
          </div>
          <div>
            <label class="form-label">State</label>
            <input
              v-model="settings.state"
              type="text"
              placeholder="State"
              class="form-input"
            />
          </div>
          <div>
            <label class="form-label">Zip Code</label>
            <input
              v-model="settings.zip"
              type="text"
              placeholder="Zip Code"
              class="form-input"
            />
          </div>
        </div>

        <div>
          <label class="form-label">Default Currency</label>
          <input
            v-model="settings.default_currency"
            type="text"
            required
            maxlength="3"
            placeholder="USD"
            class="form-input w-24"
          />
        </div>

        <div class="pt-4 border-t border-divider">
          <h3 class="text-lg font-bold mb-4">Branding Logos</h3>

          <div class="space-y-6">
            <LogoUploadField
              v-model="settings.app_logo_url"
              kind="app"
              label="App Logo"
              hint="Recommended: Horizontal format. This logo appears on your PDFs."
            />

            <LogoUploadField
              v-model="settings.invoice_logo_url"
              kind="invoice"
              label="Invoice Logo"
              hint="Recommended: 1:1 or 2:1 aspect ratio. PNG or SVG preferred."
              size="lg"
            />
          </div>
        </div>

        <div class="pt-6 flex justify-end gap-3">
          <button type="button" @click="router.back()" class="btn-secondary">
            Cancel
          </button>
          <button type="submit" :disabled="submitting" class="btn-primary">
            {{
              submitting
                ? "Saving..."
                : settingsId
                  ? "Save Changes"
                  : "Create Settings"
            }}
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

const router = useRouter();
const submitting = ref(false);
const settingsId = ref(null);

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
  }
};

const saveSettings = async () => {
  submitting.value = true;
  try {
    if (settingsId.value) {
      await settingsService.updateSettings(settingsId.value, settings.value);
    } else {
      await settingsService.createSettings(settings.value);
    }
    router.push("/settings");
  } catch (error) {
    console.error("Failed to save settings:", error);
    alert("Failed to save settings.");
  } finally {
    submitting.value = false;
  }
};

onMounted(() => {
  fetchSettings();
});
</script>
