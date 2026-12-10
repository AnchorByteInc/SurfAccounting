<template>
  <div>
    <label class="form-label">{{ label }}</label>
    <div class="flex flex-col gap-2">
      <input
        type="file"
        accept="image/*"
        :disabled="uploading"
        @change="handleFileUpload"
        class="block w-full text-sm text-gray-500 file:mr-4 file:py-2 file:px-4 file:rounded file:border-0 file:text-sm file:font-semibold file:bg-primary/10 file:text-primary hover:file:bg-primary/20 disabled:opacity-50"
      />
      <p class="text-xs text-muted">{{ hint }}</p>
      <div
        v-if="modelValue"
        class="relative group mt-2 p-4 border rounded bg-gray-50 flex justify-center items-center overflow-hidden"
        :class="previewClasses"
      >
        <img
          :src="getFullImageUrl(modelValue)"
          :alt="`${label} preview`"
          class="max-h-full max-w-full object-contain"
          @error="handleImageError"
        />
        <button
          type="button"
          @click="removeLogo"
          class="absolute top-2 right-2 p-1 bg-white/80 rounded-full shadow hover:bg-white text-error"
          title="Remove Logo"
        >
          <span class="material-icons">delete</span>
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from "vue";
import settingsService from "../services/settingsService";
import { getFullImageUrl } from "../utils/imageUtils";

const props = defineProps({
  // Branding slot the image is stored in: "app" or "invoice".
  kind: { type: String, required: true },
  label: { type: String, required: true },
  hint: { type: String, default: "" },
  // "sm" for the header logo, "lg" for the taller invoice logo preview.
  size: { type: String, default: "sm" },
  // The logo URL currently saved in the settings row.
  modelValue: { type: String, default: "" },
});

const emit = defineEmits(["update:modelValue"]);

const uploading = ref(false);

const previewClasses = computed(() => (props.size === "lg" ? "h-48" : "h-32"));

const handleFileUpload = async (event) => {
  const file = event.target.files?.[0];
  if (!file) return;

  uploading.value = true;
  try {
    const response = await settingsService.uploadLogo(file, props.kind);
    emit("update:modelValue", response.data.url);
  } catch (error) {
    console.error("Upload failed:", error);
    alert(error.response?.data?.message || "Failed to upload image.");
  } finally {
    uploading.value = false;
    // Reset so picking the same file again still fires a change event.
    event.target.value = "";
  }
};

const removeLogo = () => emit("update:modelValue", "");

const handleImageError = (e) => {
  console.warn("Invalid image URL:", e.target.src);
};
</script>
