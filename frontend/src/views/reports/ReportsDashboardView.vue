<template>
  <div class="space-y-6">
    <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
      <ReportCard
        v-for="report in reports"
        :key="report.to"
        :title="report.title"
        :description="report.description"
        :to="report.to"
        :link-label="report.linkLabel"
      />
    </div>

    <!-- The one write in this area: restating open foreign balances at a closing
         rate is a posting, so it gets its own card rather than a report page. -->
    <PeriodEndRevaluationCard />
  </div>
</template>

<script setup>
import PeriodEndRevaluationCard from "../../components/PeriodEndRevaluationCard.vue";
import ReportCard from "../../components/ReportCard.vue";

const reports = [
  {
    title: "Income Statement",
    description:
      "Shows your revenues, expenses, and net profit over a specific period.",
    to: "/reports/income-statement",
  },
  {
    title: "Balance Sheet",
    description:
      "A snapshot of your assets, liabilities, and equity at a specific point in time.",
    to: "/reports/balance-sheet",
  },
  {
    title: "Statement of Cash Flows",
    description:
      "Shows how changes in balance sheet and income affect cash and cash equivalents.",
    to: "/reports/cash-flow",
  },
  {
    title: "Accounts Receivable Aging",
    description:
      "Summarizes your unpaid customer invoices by how long they have been outstanding.",
    to: "/reports/ar-aging",
  },
  {
    title: "Accounts Payable Aging",
    description:
      "Summarizes your unpaid bills from vendors by how long they have been outstanding.",
    to: "/reports/ap-aging",
  },
  {
    title: "Trial Balance",
    description:
      "Every account's opening balance, debits, credits and closing balance for a period, with the two sides proved against each other.",
    to: "/reports/trial-balance",
  },
  {
    title: "General Ledger",
    description:
      "The postings behind one account's balance, in date order, with a running balance.",
    to: "/reports/general-ledger",
  },
  {
    title: "Tax Return",
    description:
      "Tax collected on sales and paid on purchases for a period, per tax rate.",
    to: "/reports/tax-return",
  },
  {
    title: "Customer Statement",
    description:
      "What one customer was charged and what they paid, with a running balance you can send them.",
    to: "/reports/customer-statement",
  },
  {
    title: "Vendor Statement",
    description:
      "What one vendor billed and what was paid, with a running balance.",
    to: "/reports/vendor-statement",
  },
  {
    title: "Balance Verification",
    description:
      "Perform accounting integrity checks to ensure your books are in balance.",
    to: "/reports/integrity-check",
    linkLabel: "View Dashboard",
  },
];
</script>
