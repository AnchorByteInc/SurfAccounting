<template>
  <!--
    The brand as it appears in the application chrome: the logo an administrator
    uploaded under Settings → Branding, or the shipped mark beside the product
    name when none was uploaded. One component so the top bar, the pinned copy
    that replaces it while scrolling and the mobile drawer cannot drift apart.
  -->
  <img
    v-if="logoUrl"
    :src="getFullImageUrl(logoUrl)"
    alt="Surf Accounting"
    class="max-h-8 max-w-full object-contain"
  />
  <div v-else class="flex items-center gap-3 min-w-0">
    <img
      :src="defaultLogo"
      alt=""
      class="max-h-8 max-w-full object-contain flex-shrink-0"
    />
    <span class="font-bold text-xl truncate">Surf Accounting</span>
  </div>
</template>

<script setup>
import { getFullImageUrl } from "../utils/imageUtils";
import defaultLogo from "../assets/logo.svg";

defineProps({
  // `settings.app_logo_url`: a path relative to the API host, or an absolute URL.
  logoUrl: { type: String, default: null },
});
</script>
