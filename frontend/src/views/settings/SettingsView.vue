<template>
  <div class="space-y-6">
    <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
      <SettingsCard
        v-for="section in visibleSections"
        :key="section.key"
        :icon="section.icon"
        :title="section.title"
        :description="section.description"
        :to="section.to"
        :action="section.action"
      />
    </div>
  </div>
</template>

<script setup>
import { computed } from "vue";
import SettingsCard from "../../components/SettingsCard.vue";
import { useAuthStore } from "../../stores/auth";

const authStore = useAuthStore();

/**
 * The settings index.
 *
 * `adminOnly` mirrors the routes and the API: a member does the bookkeeping, so
 * they keep the chart of accounts, the tax rates and their own password, and
 * the tiles for the things only an administrator may change are not shown to
 * them at all. Hiding a tile is a courtesy, not the control — the guard and the
 * API refuse the route regardless.
 */
const sections = [
  {
    key: "branding",
    icon: "business",
    title: "Branding & Business",
    description:
      "Set your business name, address, currency, and company logos.",
    to: "/settings/branding",
    action: "Manage Branding",
    adminOnly: true,
  },
  {
    key: "accounts",
    icon: "account_balance",
    title: "Chart of Accounts",
    description: "Manage your accounts, their codes, types, and hierarchy.",
    to: "/settings/accounts",
    action: "Manage Accounts",
  },
  {
    key: "accounting-periods",
    icon: "calendar_today",
    title: "Accounting Periods",
    description:
      "Open and close accounting periods to lock transactions for specific date ranges.",
    to: "/settings/accounting-periods",
    action: "Manage Periods",
    adminOnly: true,
  },
  {
    key: "taxes",
    icon: "percent",
    title: "Taxes",
    description:
      "Configure tax rates and settings for your sales and purchases.",
    to: "/settings/taxes",
    action: "Manage Taxes",
  },
  {
    key: "users",
    icon: "people",
    title: "Users",
    description: "Manage system users, their credentials and access levels.",
    to: "/settings/users",
    action: "Manage Users",
    adminOnly: true,
  },
  {
    key: "api-keys",
    icon: "vpn_key",
    title: "API Keys",
    description:
      "Create and manage API keys for external integrations and the MCP server.",
    to: "/settings/api-keys",
    action: "Manage API Keys",
    adminOnly: true,
  },
  {
    key: "data-transfer",
    icon: "import_export",
    title: "Data Transfer",
    description:
      "Export a snapshot of this database and restore one into another environment.",
    to: "/settings/data-transfer",
    action: "Manage Data Transfer",
    adminOnly: true,
  },
  {
    key: "opening-balances",
    icon: "flag",
    title: "Opening Balances",
    description:
      "Enter what the business already had when these books were opened, and post it as one balanced entry.",
    to: "/settings/opening-balances",
    action: "Open Opening Balances",
  },
  {
    key: "audit-log",
    icon: "history",
    title: "Audit Trail",
    description:
      "Every change, who made it, through which credential, and the before and after of each field.",
    to: "/settings/audit-log",
    action: "Read the Trail",
    adminOnly: true,
  },
  {
    key: "account",
    icon: "account_circle",
    title: "Your Account",
    description:
      "Your profile, your password, and signing out of this browser.",
    to: "/settings/account",
    action: "Open Account Settings",
  },
];

const visibleSections = computed(() =>
  sections.filter((section) => !section.adminOnly || authStore.isAdmin),
);
</script>
