<template>
  <!--
    The printable copy of a document.

    One screen serves every document the application sends out: an invoice, a
    quote, a purchase order, a bill and a credit note share the layout, and
    `utils/printableDocuments.js` says what differs between them. Keeping one view
    rather than five means the paper a customer receives looks the same whichever
    document produced it — and the buttons below it behave the same way too:
    print, download the API's own PDF, e-mail it (invoices only) and go back.
  -->
  <div
    v-if="document"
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
            {{ config.title }}
          </h1>
          <p class="mt-2 text-gray-600 font-medium"># {{ number }}</p>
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
        <h3 class="text-sm font-bold text-gray-500 uppercase mb-2">
          {{ config.partyLabel }}:
        </h3>
        <p class="text-lg font-bold text-gray-800">{{ party?.name }}</p>
        <p v-if="party?.email" class="text-gray-600">{{ party.email }}</p>
        <p v-if="party?.phone" class="text-gray-600">{{ party.phone }}</p>
        <p v-if="partyAddress" class="text-gray-600">{{ partyAddress }}</p>
      </div>
      <div class="sm:text-right">
        <div
          v-for="date in dates"
          :key="date.label"
          class="flex gap-4 sm:justify-end mt-1"
        >
          <span class="text-gray-500 font-bold uppercase text-xs"
            >{{ date.label }}:</span
          >
          <span class="text-gray-800">{{ date.value }}</span>
        </div>
        <div v-if="showStatus" class="flex gap-4 sm:justify-end mt-1">
          <span class="text-gray-500 font-bold uppercase text-xs">Status:</span>
          <span class="text-gray-800 font-bold">{{
            (document.status || "").toUpperCase()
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
        <tr v-for="line in document.lines" :key="line.id">
          <td class="py-4 text-gray-800">{{ line.description }}</td>
          <td class="py-4 text-right text-gray-800">
            {{ Number(line.quantity).toFixed(2) }}
          </td>
          <td class="py-4 text-right text-gray-800">
            {{ formatMoney(unitAmount(line), ownCurrency) }}
          </td>
          <td class="py-4 text-right text-gray-800 font-medium">
            {{ formatMoney(line.line_total, ownCurrency) }}
          </td>
        </tr>
      </tbody>
    </table>

    <div class="flex justify-end">
      <div class="w-64 space-y-3">
        <div
          v-for="(row, index) in totals"
          :key="index"
          class="flex justify-between text-sm"
          :class="row.emphasis ? 'border-t-2 border-gray-800 pt-3' : ''"
        >
          <span
            class="text-gray-600 font-bold uppercase"
            :class="row.emphasis ? 'text-base text-gray-800' : ''"
            >{{ row.label }}{{ row.value === "" ? "" : ":" }}</span
          >
          <span
            class="text-gray-800 font-medium"
            :class="row.emphasis ? 'text-base font-bold text-gray-800' : ''"
            >{{ row.value }}</span
          >
        </div>
      </div>
    </div>

    <div v-if="hasNotes" class="mt-12">
      <h3 class="text-sm font-bold text-gray-500 uppercase mb-2">Notes:</h3>
      <p class="text-gray-800 whitespace-pre-line">{{ notes }}</p>
    </div>

    <div v-if="hasTerms" class="mt-8">
      <h3 class="text-sm font-bold text-gray-500 uppercase mb-2">Terms:</h3>
      <p class="text-gray-800 whitespace-pre-line">{{ terms }}</p>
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
        <button @click="printDocument" class="btn-primary">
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
        <button
          v-if="config.email"
          @click="isEmailModalOpen = true"
          class="btn-secondary"
        >
          <span class="material-icons">mail</span>
          E-mail
        </button>
        <button @click="goBack" class="btn-secondary">Go Back</button>
      </div>
    </div>

    <EmailDocumentModal
      v-if="config.email"
      :is-open="isEmailModalOpen"
      :invoice="document"
      @close="isEmailModalOpen = false"
      @sent="onEmailSent"
    />
  </div>
  <div v-else class="flex justify-center items-center h-64">
    <p class="text-gray-500 animate-pulse">
      Loading {{ config.title.toLowerCase() }} for print...
    </p>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import settingsService from "../../services/settingsService";
import EmailDocumentModal from "../../components/EmailDocumentModal.vue";
import { getFullImageUrl } from "../../utils/imageUtils";
import { blobErrorMessage } from "../../utils/apiErrors";
import { filenameFromDisposition, saveBlob } from "../../utils/download";
import { DEFAULT_CURRENCY, formatMoney } from "../../utils/currencies";
import { printableDocument } from "../../utils/printableDocuments";
import defaultLogo from "../../assets/logo.svg";

const props = defineProps({
  //: Which document this route prints — `invoice`, `quote`, `purchase_order`,
  //: `bill` or `credit_note`, as `utils/printableDocuments.js` names them.
  kind: { type: String, required: true },
});

const route = useRoute();
const router = useRouter();
const document = ref(null);
const settings = ref(null);
const isEmailModalOpen = ref(false);
const isDownloading = ref(false);
//: What the last download or delivery said, in the API's own words where it has
//: some. They are shown instead of an `alert`, so the message sits next to the
//: buttons that produced it.
const actionMessage = ref("");
const actionError = ref("");

const config = computed(() => printableDocument(props.kind));

const number = computed(() =>
  document.value ? config.value.number(document.value) : "",
);

const party = computed(() =>
  document.value ? config.value.party(document.value) : null,
);

// A customer keeps a billing address and a vendor keeps one address; the printed
// document is addressed to whichever the record has.
const partyAddress = computed(
  () => party.value?.billing_address || party.value?.address || "",
);

const dates = computed(() =>
  (config.value.dates(document.value || {}) || []).filter(
    (entry) => entry.value,
  ),
);

const showStatus = computed(
  () => config.value.showStatus && Boolean(document.value?.status),
);

// What the counterparty was given. The ledger keeps its own figures next to these,
// converted at the document's rate; the printed document is theirs, so every
// figure on it is in their currency.
const ownCurrency = computed(
  () => document.value?.currency || DEFAULT_CURRENCY,
);

const totals = computed(() =>
  document.value ? config.value.totals(document.value) : [],
);

// The free text the document carries: an invoice's notes, a quote's notes and
// terms, a credit note's reason.
const notes = computed(() =>
  document.value ? config.value.notes(document.value) : "",
);
const terms = computed(() =>
  document.value && config.value.terms
    ? config.value.terms(document.value)
    : "",
);

// Notes are optional: only render the block when the user actually wrote something.
const hasNotes = computed(() => Boolean(String(notes.value || "").trim()));
const hasTerms = computed(() => Boolean(String(terms.value || "").trim()));

// A bill and a purchase order price their lines with `unit_cost`; everything else
// with `unit_price`.
const unitAmount = (line) => line[config.value.unitAmountField || "unit_price"];

const fetchDocument = async () => {
  try {
    const response = await config.value.fetch(route.params.id);
    document.value = response.data;
  } catch (error) {
    console.error(`Failed to fetch ${props.kind} for print:`, error);
    actionError.value = "The document could not be loaded for printing.";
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

const printDocument = () => {
  window.print();
};

// Back to the screen the print was opened from — the document's own form, in
// practice — without pushing a history entry that would make "back" mean "print
// it again".
const goBack = () => router.back();

// The API renders the document, so this is the same file the customer is e-mailed
// rather than a print of the screen.
const downloadPdf = async () => {
  if (!document.value) return;

  isDownloading.value = true;
  actionMessage.value = "";
  actionError.value = "";
  try {
    const response = await config.value.pdf(document.value.id);
    const filename =
      filenameFromDisposition(response.headers?.["content-disposition"]) ||
      `${number.value}.pdf`;
    saveBlob(response.data, filename);
    actionMessage.value = `Downloaded ${filename}.`;
  } catch (error) {
    // A download's error body arrives as a Blob as well, so its message has to be
    // read back out of it.
    console.error(`Failed to download ${props.kind}:`, error);
    actionError.value = await blobErrorMessage(
      error,
      `The ${props.kind.replace("_", " ")} could not be downloaded.`,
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
  await fetchDocument();
};

onMounted(async () => {
  await Promise.all([fetchDocument(), fetchSettings()]);
});
</script>
