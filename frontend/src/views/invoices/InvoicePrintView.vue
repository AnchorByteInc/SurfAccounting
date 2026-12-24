<template>
  <div
    v-if="invoice"
    class="p-4 sm:p-10 max-w-4xl mx-auto bg-white"
    id="printable-area"
  >
    <div
      class="flex flex-col gap-6 sm:flex-row sm:gap-0 sm:justify-between sm:items-start border-b pb-8 mb-8"
    >
      <div class="flex flex-wrap items-start gap-4 sm:gap-6">
        <div class="flex-shrink-0">
          <img
            v-if="settings?.invoice_logo_url"
            :src="getFullImageUrl(settings.invoice_logo_url)"
            :alt="settings.business_name"
            class="max-h-24 max-w-[160px] sm:max-w-[200px] object-contain"
          />
          <img
            v-else
            :src="defaultLogo"
            alt="Surf Accounting"
            class="max-h-24 max-w-[160px] sm:max-w-[200px] object-contain"
          />
        </div>
        <div>
          <h1
            class="text-3xl sm:text-4xl font-bold text-gray-800 uppercase tracking-wide"
          >
            Invoice
          </h1>
          <p class="mt-2 text-gray-600 font-medium">
            # {{ invoice.invoice_number }}
          </p>
        </div>
      </div>
      <div class="sm:text-right">
        <h2 class="text-xl font-bold text-gray-800">
          {{ settings?.business_name || "Your Business Name" }}
        </h2>
        <p class="text-gray-600">
          {{ settings?.address || "123 Business Rd" }}
        </p>
        <p class="text-gray-600">
          {{ settings?.city || "City" }}, {{ settings?.state || "ST" }}
          {{ settings?.zip || "12345" }}
        </p>
        <p class="text-gray-600">
          {{ settings?.email || "email@example.com" }}
        </p>
      </div>
    </div>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-8 mb-12">
      <div>
        <h3 class="text-sm font-bold text-gray-500 uppercase mb-2">Bill To:</h3>
        <p class="text-lg font-bold text-gray-800">
          {{ invoice.customer?.name }}
        </p>
        <p class="text-gray-600">{{ invoice.customer?.email }}</p>
        <p class="text-gray-600">{{ invoice.customer?.phone }}</p>
        <p class="text-gray-600">{{ invoice.customer?.billing_address }}</p>
      </div>
      <div class="sm:text-right">
        <div class="flex gap-4 sm:justify-end">
          <span class="text-gray-500 font-bold uppercase text-xs"
            >Invoice Date:</span
          >
          <span class="text-gray-800">{{ invoice.issue_date }}</span>
        </div>
        <div class="flex gap-4 sm:justify-end mt-1">
          <span class="text-gray-500 font-bold uppercase text-xs"
            >Due Date:</span
          >
          <span class="text-gray-800">{{ invoice.due_date }}</span>
        </div>
        <div class="flex gap-4 sm:justify-end mt-1">
          <span class="text-gray-500 font-bold uppercase text-xs">Status:</span>
          <span class="text-gray-800 font-bold">{{
            invoice.status.toUpperCase()
          }}</span>
        </div>
      </div>
    </div>

    <!-- The column widths shrink on a phone so the description keeps room; the
         printed page is wide enough for the `sm` sizes. -->
    <table class="w-full mb-12">
      <thead>
        <tr class="border-b-2 border-gray-300">
          <th class="py-3 text-left font-bold text-gray-700 uppercase text-sm">
            Description
          </th>
          <th
            class="py-3 text-right font-bold text-gray-700 uppercase text-sm w-14 sm:w-24"
          >
            Qty
          </th>
          <th
            class="py-3 text-right font-bold text-gray-700 uppercase text-sm w-16 sm:w-32"
          >
            Price
          </th>
          <th
            class="py-3 text-right font-bold text-gray-700 uppercase text-sm w-16 sm:w-32"
          >
            Total
          </th>
        </tr>
      </thead>
      <tbody class="divide-y">
        <tr v-for="line in invoice.lines" :key="line.id">
          <td class="py-4 text-gray-800">{{ line.description }}</td>
          <td class="py-4 text-right text-gray-800">
            {{ Number(line.quantity).toFixed(2) }}
          </td>
          <td class="py-4 text-right text-gray-800">
            {{ formatMoney(line.unit_price, ownCurrency) }}
          </td>
          <td class="py-4 text-right text-gray-800 font-medium">
            {{ formatMoney(line.line_total, ownCurrency) }}
          </td>
        </tr>
      </tbody>
    </table>

    <div class="flex justify-end">
      <div class="w-64 space-y-3">
        <div class="flex justify-between text-sm">
          <span class="text-gray-600 font-bold uppercase">Subtotal:</span>
          <span class="text-gray-800 font-medium">{{
            formatMoney(
              invoice.currency_subtotal ?? invoice.subtotal,
              ownCurrency,
            )
          }}</span>
        </div>
        <template v-if="ownTaxBreakdown.length > 1">
          <div
            v-for="tax in ownTaxBreakdown"
            :key="tax.id"
            class="flex justify-between text-sm"
          >
            <span class="text-gray-600 font-bold uppercase"
              >{{ tax.name }}:</span
            >
            <span class="text-gray-800 font-medium">{{
              formatMoney(tax.amount, ownCurrency)
            }}</span>
          </div>
        </template>
        <div v-else class="flex justify-between text-sm">
          <span class="text-gray-600 font-bold uppercase">Tax:</span>
          <span class="text-gray-800 font-medium">{{
            formatMoney(invoice.currency_tax ?? invoice.tax, ownCurrency)
          }}</span>
        </div>
        <div
          class="flex justify-between text-xl border-t-2 border-gray-800 pt-3"
        >
          <span class="font-bold text-gray-800">TOTAL:</span>
          <span class="font-bold text-gray-800">{{
            formatMoney(invoice.currency_total ?? invoice.total, ownCurrency)
          }}</span>
        </div>
        <div
          v-if="ownBalance < Number(invoice.currency_total ?? invoice.total)"
          class="flex justify-between text-sm text-green-600 font-bold"
        >
          <span>Amount Paid:</span>
          <span>-{{ formatMoney(ownPaid, ownCurrency) }}</span>
        </div>
        <div
          class="flex justify-between text-lg font-bold bg-gray-100 p-2 rounded mt-2"
        >
          <span class="text-gray-800">BALANCE DUE:</span>
          <span class="text-gray-900">{{
            formatMoney(ownBalance, ownCurrency)
          }}</span>
        </div>
      </div>
    </div>

    <div v-if="hasNotes" class="mt-12">
      <h3 class="text-sm font-bold text-gray-500 uppercase mb-2">Notes:</h3>
      <p class="text-gray-800 whitespace-pre-line">{{ invoice.notes }}</p>
    </div>

    <div class="mt-20 pt-8 border-t text-center text-gray-500 text-xs">
      <p>Thank you for your business!</p>
      <p class="mt-1">Generated by Surf Accounting</p>
    </div>

    <!-- Actions (hidden when printing) -->
    <div class="mt-12 no-print space-y-4">
      <p
        v-if="actionMessage"
        class="rounded-lg bg-primary/10 p-4 text-sm font-bold text-primary"
        role="status"
      >
        {{ actionMessage }}
      </p>
      <p
        v-if="actionError"
        class="rounded-lg bg-error/10 p-4 text-sm font-bold text-error"
        role="alert"
      >
        {{ actionError }}
      </p>
      <div class="flex flex-wrap justify-center gap-4">
        <button @click="printInvoice" class="btn-primary">
          <span class="material-icons">print</span>
          Print
        </button>
        <!-- The PDF is the API's own rendering, which is the copy the customer is
             sent; printing the screen is still offered for a paper copy. -->
        <button
          @click="downloadPdf"
          :disabled="isDownloading"
          class="btn-secondary"
        >
          <span class="material-icons">picture_as_pdf</span>
          {{ isDownloading ? "Preparing..." : "Download PDF" }}
        </button>
        <button @click="isEmailModalOpen = true" class="btn-secondary">
          <span class="material-icons">mail</span>
          E-mail
        </button>
        <button @click="$router.back()" class="btn-secondary">Go Back</button>
      </div>
    </div>

    <EmailDocumentModal
      :is-open="isEmailModalOpen"
      :invoice="invoice"
      @close="isEmailModalOpen = false"
      @sent="onEmailSent"
    />
  </div>
  <div v-else class="flex justify-center items-center h-64">
    <p class="text-gray-500 animate-pulse">Loading invoice for print...</p>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from "vue";
import { useRoute } from "vue-router";
import invoiceService from "../../services/invoiceService";
import settingsService from "../../services/settingsService";
import EmailDocumentModal from "../../components/EmailDocumentModal.vue";
import { getFullImageUrl } from "../../utils/imageUtils";
import { blobErrorMessage } from "../../utils/apiErrors";
import { filenameFromDisposition, saveBlob } from "../../utils/download";
import { DEFAULT_CURRENCY, formatMoney } from "../../utils/currencies";
import { roundMoney } from "../../utils/money";
import defaultLogo from "../../assets/logo.svg";

const route = useRoute();
const invoice = ref(null);
const settings = ref(null);
const isEmailModalOpen = ref(false);
const isDownloading = ref(false);
//: What the last download or delivery said, in the API's own words where it has
//: some. They are shown instead of an `alert`, so the message sits next to the
//: buttons that produced it.
const actionMessage = ref("");
const actionError = ref("");

// Notes are optional: only render the block when the user actually wrote something.
const hasNotes = computed(() => Boolean(invoice.value?.notes?.trim()));

// What the customer is billed in. The ledger keeps its own figures next to these
// (`subtotal`, `total`, `balance`), converted at the invoice's rate. The printed
// document is the customer's, so every figure on it is in the customer's
// currency — the ledger's own amounts are what gets posted, not what gets sent.
const ownCurrency = computed(() => invoice.value?.currency || DEFAULT_CURRENCY);

//: The rate the invoice was converted at, or 1 for a document already in the
//: ledger's currency (and for one whose rate is not known yet).
const exchangeRate = computed(() => {
  const rate = Number(invoice.value?.exchange_rate);
  return rate > 0 ? rate : 1;
});

//: The per-tax breakdown in the customer's currency, so the printed column adds
//: up to the printed total. The API's `tax_breakdown` is in the ledger's
//: currency because that is what is posted; `currency_tax_breakdown` is the same
//: grouping unconverted.
const ownTaxBreakdown = computed(
  () => invoice.value?.currency_tax_breakdown || [],
);

//: What is still owed, restated in the customer's currency. `balance` is in the
//: ledger's, and dividing it by the rate the invoice was posted at gives the
//: outstanding amount the customer recognises.
const ownBalance = computed(() => {
  const balance = Number(invoice.value?.balance ?? 0);
  return roundMoney(balance / exchangeRate.value, ownCurrency.value);
});

//: What has been paid, in the customer's currency: the difference between what
//: was billed and what is still owed.
const ownPaid = computed(() =>
  roundMoney(
    Number(invoice.value?.currency_total ?? 0) - ownBalance.value,
    ownCurrency.value,
  ),
);

const fetchInvoice = async () => {
  try {
    const response = await invoiceService.getInvoice(route.params.id);
    invoice.value = response.data;
  } catch (error) {
    console.error("Failed to fetch invoice:", error);
  }
};

const fetchSettings = async () => {
  try {
    const response = await settingsService.getSettingsList();
    if (response.data.settings.length > 0) {
      settings.value = response.data.settings[0];
    }
  } catch (error) {
    console.error("Failed to fetch settings:", error);
  }
};

const printInvoice = () => {
  window.print();
};

// The API renders the invoice, so this is the same document the customer is
// e-mailed rather than a print of the screen.
const downloadPdf = async () => {
  if (!invoice.value) return;

  isDownloading.value = true;
  actionMessage.value = "";
  actionError.value = "";
  try {
    const response = await invoiceService.getInvoicePdf(invoice.value.id);
    const filename =
      filenameFromDisposition(response.headers?.["content-disposition"]) ||
      `${invoice.value.invoice_number}.pdf`;
    saveBlob(response.data, filename);
    actionMessage.value = `Downloaded ${filename}.`;
  } catch (error) {
    // A download's error body arrives as a Blob as well, so its message has to be
    // read back out of it.
    console.error("Failed to download invoice:", error);
    actionError.value = await blobErrorMessage(
      error,
      "The invoice could not be downloaded.",
    );
  } finally {
    isDownloading.value = false;
  }
};

// A delivery the API accepted is what moved an `approved` invoice to `sent`, so
// the document is reloaded rather than assumed.
const onEmailSent = async (result) => {
  actionError.value = "";
  actionMessage.value = result?.message || "The invoice was e-mailed.";
  await fetchInvoice();
};

onMounted(async () => {
  await Promise.all([fetchInvoice(), fetchSettings()]);
  // Optionally auto-trigger print dialog if preferred:
  // setTimeout(() => window.print(), 500);
});
</script>
