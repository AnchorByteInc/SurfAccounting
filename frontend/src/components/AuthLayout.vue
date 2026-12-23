<template>
  <div
    class="min-h-screen flex flex-col md:flex-row bg-[var(--color-background)]"
  >
    <!-- Branding Section -->
    <div
      class="md:w-1/3 lg:w-2/5 bg-[var(--bg-deep-wave)] flex flex-col items-center justify-center p-6 md:p-8 text-primary relative overflow-hidden"
    >
      <!-- Decorative background elements -->
      <div
        class="absolute top-[-10%] left-[-10%] w-64 h-64 bg-white opacity-5 rounded-full blur-3xl"
      ></div>
      <div
        class="absolute bottom-[-10%] right-[-10%] w-96 h-96 bg-secondary opacity-10 rounded-full blur-3xl"
      ></div>

      <div class="relative z-10 flex flex-col items-center text-center">
        <img
          :src="logo"
          alt="Surf Accounting Logo"
          class="h-16 w-16 md:h-32 md:w-32 mb-4 md:mb-8"
        />
        <h1
          class="text-3xl md:text-5xl lg:text-6xl font-black tracking-tight mb-2 drop-shadow-md"
        >
          Surf Accounting
        </h1>
        <p class="text-lg md:text-xl text-primary/80 font-medium">
          Ride the wave of your finances
        </p>
      </div>

      <!-- Bottom attribution on desktop -->
      <div class="absolute bottom-8 text-sm text-primary/60 hidden md:block">
        &copy; 2026
        <a
          href="https://anchorbyte.com"
          class="text-primary no-underline hover:underline"
          >AnchorByte Software Innovations Inc.</a
        >
        All rights reserved.
      </div>
    </div>

    <!-- Form Section -->
    <div class="flex-1 flex items-center justify-center p-6 md:p-12">
      <div class="max-w-md w-full">
        <slot />
      </div>
    </div>
  </div>
</template>

<script setup>
// The frame every unauthenticated screen is drawn in: the branding panel beside
// one column of form content. Shared so the sign-in, the first-run setup and the
// password reset read as the same application rather than three screens that
// happen to be nearby.
import logo from "../assets/logo.svg";
</script>
