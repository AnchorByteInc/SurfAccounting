<template>
  <div class="app-layout min-h-screen bg-[var(--color-background)]">
    <div class="header-shadow no-print"></div>

    <!-- Header -->
    <header
      class="pt-3 mb-3 flex items-center z-[1000] h-[56px] w-full no-print"
    >
      <!--
        The desktop logo is not drawn here: it is pinned to the corner of the
        window (below), so it stays reachable however far the page is scrolled.
        This column keeps the header content clear of it, exactly as the logo
        used to.
      -->
      <div
        class="hidden lg:block w-[var(--width-sidenav)] flex-shrink-0"
        aria-hidden="true"
      ></div>

      <!-- Header Content Area -->
      <div
        class="flex-1 flex items-center justify-between px-3 md:px-4 min-w-0"
      >
        <!-- Left: Mobile Toggle + Back + Title -->
        <div class="flex items-center gap-2 min-w-0">
          <div class="lg:hidden">
            <div class="pill-nav flex items-center flex-shrink-0">
              <button
                @click="toggleMobileNav"
                class="w-[40px] h-[40px] flex items-center justify-center rounded-full hover:bg-primary/8"
                aria-label="Toggle navigation"
              >
                <span class="material-icons">menu</span>
              </button>
            </div>
          </div>

          <div class="flex items-center gap-2 min-w-0">
            <div
              v-if="backPath"
              class="pill-nav flex items-center flex-shrink-0"
            >
              <RouterLink
                :to="backPath"
                class="w-[40px] h-[40px] flex items-center justify-center rounded-full hover:bg-primary/8"
                title="Go Back"
              >
                <span class="material-icons text-[22px]">arrow_back</span>
              </RouterLink>
            </div>
            <span class="truncate font-semibold text-lg">{{ pageTitle }}</span>
            <!-- Views teleport title-adjacent content (e.g. a status pill) here -->
            <div
              id="navbar-title"
              class="flex items-center gap-2 flex-shrink-0"
            ></div>
          </div>
        </div>

        <!--
          Right: view actions. Views teleport a `NavbarActions` element in here;
          it collapses to the primary action plus a triple-dot menu on narrow
          screens so the bar never overflows off the viewport.
        -->
        <div
          class="fixed top-0 right-0 mr-3 md:mr-4 mt-3 flex gap-2 items-center z-[1000] max-w-[calc(100vw-1.5rem)]"
        >
          <div
            id="navbar-actions"
            class="flex items-center gap-2 min-w-0"
          ></div>
        </div>
      </div>
    </header>

    <!--
      Pinned desktop logo, in the corner the header logo occupies before the page
      scrolls. Sitting at the same offset as the header's own row means the logo
      does not move as the header slides away; it simply stays put.
    -->
    <div
      class="logo hidden lg:flex fixed top-3 left-0 h-[44px] w-[var(--width-sidenav)] px-6 items-center z-[1000] no-print transition duration-200 ease-out"
      :class="
        logoRetracted
          ? '-translate-x-full opacity-0 pointer-events-none'
          : 'translate-x-0 opacity-100'
      "
      :aria-hidden="logoRetracted || null"
    >
      <BrandLogo :logo-url="settings?.app_logo_url" />
    </div>

    <!--
      Floating back button, in the corner the pinned logo leaves behind. It only
      appears once the header — which carries its own back link next to the page
      title — has scrolled away, so the two are never on screen at once.
    -->
    <div class="fixed flex left-0 mt-3 appear-on-scroll" style="z-index: 1000">
      <div v-if="backPath" class="pill-nav hidden lg:flex items-center">
        <RouterLink
          :to="backPath"
          class="w-[40px] h-[40px] flex items-center justify-center rounded-full hover:bg-primary/8"
          title="Go Back"
        >
          <span class="material-icons text-[22px]">arrow_back</span>
        </RouterLink>
      </div>
    </div>

    <!-- Mobile Drawer Overlay -->
    <div
      v-if="isMobileNavOpen"
      class="fixed inset-0 bg-black/32 z-[1050]"
      @click="closeMobileNav"
    ></div>

    <!--
      Mobile Drawer. A flex column the height of the visible viewport: the links
      scroll on their own and the profile section stays pinned to the bottom of
      the window.
    -->
    <div
      class="fixed top-0 left-0 h-dvh w-[85%] max-w-[300px] bg-white z-[1060] flex flex-col transition-transform duration-300 transform"
      :class="isMobileNavOpen ? 'translate-x-0' : '-translate-x-full'"
    >
      <div class="p-4 flex justify-between items-center gap-2 flex-shrink-0">
        <div class="min-w-0 flex-1">
          <BrandLogo :logo-url="settings?.app_logo_url" />
        </div>
        <button
          @click="closeMobileNav"
          class="w-[40px] h-[40px] flex items-center justify-center rounded-full hover:bg-primary/8"
          aria-label="Close navigation"
        >
          <span class="material-icons">close</span>
        </button>
      </div>
      <nav class="p-2 ps-0 flex-1 overflow-y-auto overscroll-contain">
        <RouterLink
          v-for="link in navLinks"
          :key="link.path"
          :to="link.path"
          class="flex items-center px-4 py-3 rounded-r-[100px] mb-1 hover:bg-primary/5 transition-colors"
          exact-active-class="bg-primary/10 text-primary font-bold"
          @click="closeMobileNav"
        >
          <span class="material-icons mr-4">{{ link.icon }}</span>
          {{ link.label }}
        </RouterLink>
      </nav>
      <div class="flex-shrink-0 pb-[env(safe-area-inset-bottom)]">
        <SidenavProfile
          :username="profile.username"
          :email="profile.email"
          @logout="handleLogout"
          @navigate="closeMobileNav"
        />
      </div>
    </div>

    <main class="flex">
      <!--
        Desktop Sidebar. Same column layout as the drawer: the links scroll and
        the profile section sits against the bottom of the browser window.
      -->
      <div
        class="sidebar hidden lg:flex flex-col w-[var(--width-sidenav)] h-[calc(100dvh-68px)] flex-shrink-0 z-[4] no-print sticky top-[68px]"
      >
        <nav class="p-0 flex-1 overflow-y-auto overscroll-contain">
          <RouterLink
            v-for="link in navLinks"
            :key="link.path"
            :to="link.path"
            class="flex items-center px-6 py-3 rounded-r-[100px] mb-1 text-[var(--color-on-surface)] hover:bg-secondary/10 transition-colors"
            exact-active-class="bg-secondary/10 text-secondary font-bold"
          >
            <span class="material-icons mr-4">{{ link.icon }}</span>
            {{ link.label }}
          </RouterLink>
        </nav>
        <div class="flex-shrink-0">
          <SidenavProfile
            :username="profile.username"
            :email="profile.email"
            @logout="handleLogout"
            @navigate="closeMobileNav"
          />
        </div>
      </div>

      <!-- Content Area -->
      <div class="content flex-1 min-w-0 px-3 md:px-4 pb-4 max-w-full">
        <RouterView v-if="isMounted" />
      </div>
    </main>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from "vue";
import { RouterLink, RouterView, useRouter, useRoute } from "vue-router";
import { useAuthStore } from "../stores/auth";
import settingsService from "../services/settingsService";
import BrandLogo from "./BrandLogo.vue";
import SidenavProfile from "./SidenavProfile.vue";

const router = useRouter();
const route = useRoute();
const authStore = useAuthStore();

const profile = computed(() => authStore.user || {});
const pageTitle = ref("Dashboard");
const backPath = computed(() => route.meta?.backPath || null);
const isMobileNavOpen = ref(false);
const isMounted = ref(false);
const settings = ref(null);

const fetchSettings = async () => {
  try {
    const response = await settingsService.getSettingsList();
    if (response.data.settings && response.data.settings.length > 0) {
      settings.value = response.data.settings[0];
    }
  } catch (error) {
    console.error("Failed to fetch settings:", error);
  }
};

// Scroll state
const scrollY = ref(0);
const handleScroll = () => {
  scrollY.value = window.scrollY;
};

const scrollPastHeader = computed(() => (scrollY.value >= 80 ? 1 : 0));
const scrollOpacity = computed(() =>
  Math.min(scrollY.value / 80, 1).toFixed(2),
);

// The pinned logo and the floating back button want the same corner, and the
// back button only wins it once the header (with its own back link) is gone. A
// page with nowhere to go back to keeps the logo there instead of showing an
// empty corner.
const logoRetracted = computed(
  () => Boolean(backPath.value) && scrollPastHeader.value === 1,
);

onMounted(() => {
  isMounted.value = true;
  window.addEventListener("scroll", handleScroll);

  fetchSettings();

  watch(
    [scrollPastHeader, scrollOpacity],
    ([newPastHeader, newOpacity]) => {
      document.documentElement.style.setProperty(
        "--scroll-past-header",
        newPastHeader,
      );
      document.documentElement.style.setProperty(
        "--scroll-opacity",
        newOpacity,
      );
    },
    { immediate: true },
  );
});

onUnmounted(() => {
  window.removeEventListener("scroll", handleScroll);
  document.documentElement.style.removeProperty("--scroll-past-header");
  document.documentElement.style.removeProperty("--scroll-opacity");
  document.body.classList.remove("nav-open");
});

const handleLogout = async () => {
  // Ending the session server-side is part of signing out; the store clears the
  // local state either way.
  await authStore.logout();
  router.push("/login");
};

const toggleMobileNav = () => {
  isMobileNavOpen.value = !isMobileNavOpen.value;
};

const closeMobileNav = () => {
  isMobileNavOpen.value = false;
};

// Keep the page behind the drawer from scrolling while it is open.
watch(isMobileNavOpen, (isOpen) => {
  document.body.classList.toggle("nav-open", isOpen);
});

// A link inside the drawer changes the route; the drawer has to go with it.
watch(() => route.fullPath, closeMobileNav);

watch(
  () => route.meta,
  (meta) => {
    pageTitle.value = meta?.pageTitle || "Dashboard";
  },
  { immediate: true },
);

const navLinks = [
  { path: "/", label: "Dashboard", icon: "dashboard" },
  { path: "/customers", label: "Customers", icon: "people" },
  { path: "/vendors", label: "Vendors", icon: "store" },
  { path: "/items", label: "Products & Services", icon: "inventory_2" },
  { path: "/quotes", label: "Quotes", icon: "request_quote" },
  { path: "/invoices", label: "Invoices", icon: "description" },
  { path: "/credit-notes", label: "Credit Notes", icon: "assignment_return" },
  { path: "/purchase-orders", label: "Purchase Orders", icon: "shopping_cart" },
  { path: "/bills", label: "Bills", icon: "receipt_long" },
  { path: "/payments", label: "Payments", icon: "payments" },
  { path: "/recurring", label: "Recurring", icon: "autorenew" },
  { path: "/dunning", label: "Dunning", icon: "notification_important" },
  { path: "/bank-accounts", label: "Banking", icon: "account_balance" },
  { path: "/journals", label: "Journals", icon: "book" },
  { path: "/reports", label: "Reports", icon: "assessment" },
  { path: "/settings", label: "Settings", icon: "settings" },
];
</script>
