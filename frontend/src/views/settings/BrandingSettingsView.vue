<template>
  <div class="max-w-2xl mx-auto pb-12">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <div class="card">
      <h2 class="text-xl font-bold mb-6">Business & Branding Settings</h2>

      <!--
        Why the last save was refused. The banner sits at the top rather than under
        the form — Save is in the action bar, so a message appended after the last
        field is one nobody sees — and it scrolls itself into view.
      -->
      <FormAlert
        class="mb-4"
        :message="errorMessage"
        @dismiss="errorMessage = ''"
      />

      <form ref="formRef" @submit.prevent="saveSettings" class="space-y-4">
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
            :placeholder="DEFAULT_CURRENCY"
            class="form-input w-24"
          />
          <FormFieldError :errors="errors.default_currency" />
        </div>

        <div class="pt-4 border-t border-divider space-y-4">
          <div>
            <h3 class="text-lg font-bold mb-1 m-0">Documents & compliance</h3>
            <p class="text-sm text-muted m-0">
              What the documents you issue have to carry. These print on every
              invoice, credit note, quote and purchase order.
            </p>
          </div>

          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label class="form-label" for="tax_registration_number">
                Tax registration number
              </label>
              <input
                id="tax_registration_number"
                v-model="settings.tax_registration_number"
                type="text"
                maxlength="60"
                placeholder="e.g. GB123456789"
                class="form-input"
              />
              <p class="text-xs text-muted mt-1">
                Your VAT, GST or sales-tax number, printed on every invoice and
                credit note. A VAT invoice is not valid without it, so leave it
                empty only if you are not registered.
              </p>
              <FormFieldError :errors="errors.tax_registration_number" />
            </div>

            <div>
              <label class="form-label" for="payment_terms_days">
                Payment terms (days)
              </label>
              <input
                id="payment_terms_days"
                v-model.number="settings.payment_terms_days"
                type="number"
                min="0"
                max="365"
                step="1"
                required
                class="form-input"
              />
              <p class="text-xs text-muted mt-1">
                How long a customer has to pay. It defaults an invoice's due
                date and is printed as the terms the document was issued on. 0
                means due on receipt.
              </p>
              <FormFieldError :errors="errors.payment_terms_days" />
            </div>
          </div>

          <div>
            <label class="form-label" for="fiscal_year_start_month">
              Fiscal year starts in
            </label>
            <select
              id="fiscal_year_start_month"
              v-model.number="settings.fiscal_year_start_month"
              class="form-select md:w-64"
            >
              <option
                v-for="month in MONTHS"
                :key="month.value"
                :value="month.value"
              >
                {{ month.label }}
              </option>
            </select>
            <p class="text-xs text-muted mt-1">
              The month your financial year opens in. The year-end close, the
              opening balances and the "this year" column of the reports are all
              cut on it.
            </p>
            <FormFieldError :errors="errors.fiscal_year_start_month" />
          </div>

          <div>
            <label class="form-label" for="invoice_terms">
              Terms & conditions
            </label>
            <textarea
              id="invoice_terms"
              v-model="settings.invoice_terms"
              rows="4"
              class="form-input"
              placeholder="Payment is due within 30 days of the invoice date."
            ></textarea>
            <p class="text-xs text-muted mt-1">
              Printed under the lines of every document, on every page.
            </p>
            <FormFieldError :errors="errors.invoice_terms" />
          </div>

          <div>
            <label class="form-label" for="invoice_footer"
              >Document footer</label
            >
            <textarea
              id="invoice_footer"
              v-model="settings.invoice_footer"
              rows="2"
              class="form-input"
              placeholder="Thank you for your business. Payment by bank transfer to…"
            ></textarea>
            <p class="text-xs text-muted mt-1">
              A closing line printed at the foot of every page — how to pay, a
              thank-you, a legal note.
            </p>
            <FormFieldError :errors="errors.invoice_footer" />
          </div>

          <div>
            <h4 class="text-sm font-bold m-0 mb-1">Number prefixes</h4>
            <p class="text-xs text-muted mb-3">
              The series each kind of document is numbered in. Letters and
              digits only, up to 10 characters. A change affects only documents
              numbered from now on — numbers already issued keep the prefix they
              were issued under.
            </p>
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label class="form-label" for="invoice_number_prefix">
                  Invoice
                </label>
                <input
                  id="invoice_number_prefix"
                  v-model="settings.invoice_number_prefix"
                  type="text"
                  required
                  maxlength="10"
                  pattern="[A-Za-z0-9]+"
                  class="form-input"
                  placeholder="INV"
                />
                <FormFieldError :errors="errors.invoice_number_prefix" />
              </div>
              <div>
                <label class="form-label" for="credit_note_number_prefix">
                  Credit note
                </label>
                <input
                  id="credit_note_number_prefix"
                  v-model="settings.credit_note_number_prefix"
                  type="text"
                  required
                  maxlength="10"
                  pattern="[A-Za-z0-9]+"
                  class="form-input"
                  placeholder="CN"
                />
                <FormFieldError :errors="errors.credit_note_number_prefix" />
              </div>
              <div>
                <label class="form-label" for="quote_number_prefix"
                  >Quote</label
                >
                <input
                  id="quote_number_prefix"
                  v-model="settings.quote_number_prefix"
                  type="text"
                  required
                  maxlength="10"
                  pattern="[A-Za-z0-9]+"
                  class="form-input"
                  placeholder="QUO"
                />
                <FormFieldError :errors="errors.quote_number_prefix" />
              </div>
              <div>
                <label class="form-label" for="purchase_order_number_prefix">
                  Purchase order
                </label>
                <input
                  id="purchase_order_number_prefix"
                  v-model="settings.purchase_order_number_prefix"
                  type="text"
                  required
                  maxlength="10"
                  pattern="[A-Za-z0-9]+"
                  class="form-input"
                  placeholder="PO"
                />
                <FormFieldError :errors="errors.purchase_order_number_prefix" />
              </div>
            </div>
          </div>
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
      </form>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from "vue";
import { useRouter } from "vue-router";
import settingsService from "../../services/settingsService";
import LogoUploadField from "../../components/LogoUploadField.vue";
import FormAlert from "../../components/FormAlert.vue";
import FormFieldError from "../../components/FormFieldError.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { apiErrorMessage, fieldErrors } from "../../utils/apiErrors";
import { DEFAULT_CURRENCY } from "../../utils/currencies";
import { submitForm } from "../../utils/forms";
import { saveCancelActions } from "../../utils/navActions";

const router = useRouter();
const submitting = ref(false);
//: The form element, so Save in the action bar submits it — and the browser's own
//: `required` checks still run.
const formRef = ref(null);
const settingsId = ref(null);
const errors = ref({});
const errorMessage = ref("");

// The months of a fiscal year, in the order the calendar runs. The API stores
// the month as an integer 1–12; the picker shows the name.
const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
].map((label, index) => ({ value: index + 1, label }));

const settings = ref({
  business_name: "",
  address: "",
  city: "",
  state: "",
  zip: "",
  email: "",
  default_currency: DEFAULT_CURRENCY,
  app_logo_url: "",
  invoice_logo_url: "",
  // Documents & compliance (M-15). The defaults are the model's own, so a row
  // that has never been saved still offers a valid form rather than an empty one.
  tax_registration_number: "",
  payment_terms_days: 30,
  invoice_terms: "",
  invoice_footer: "",
  fiscal_year_start_month: 1,
  invoice_number_prefix: "INV",
  credit_note_number_prefix: "CN",
  quote_number_prefix: "QUO",
  purchase_order_number_prefix: "PO",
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
        default_currency: s.default_currency || DEFAULT_CURRENCY,
        app_logo_url: s.app_logo_url || "",
        invoice_logo_url: s.invoice_logo_url || "",
        tax_registration_number: s.tax_registration_number || "",
        // `0` is a real value here (due on receipt), so it is not `|| 30`.
        payment_terms_days:
          s.payment_terms_days === null || s.payment_terms_days === undefined
            ? 30
            : s.payment_terms_days,
        invoice_terms: s.invoice_terms || "",
        invoice_footer: s.invoice_footer || "",
        fiscal_year_start_month: s.fiscal_year_start_month || 1,
        invoice_number_prefix: s.invoice_number_prefix || "INV",
        credit_note_number_prefix: s.credit_note_number_prefix || "CN",
        quote_number_prefix: s.quote_number_prefix || "QUO",
        purchase_order_number_prefix: s.purchase_order_number_prefix || "PO",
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

// Save leads the bar and Cancel leaves, both with their word — the same pair every
// other form offers.
const navActions = computed(() =>
  saveCancelActions({
    onSave: submitForm(formRef),
    onCancel: () => router.push("/settings"),
    busy: submitting.value,
  }),
);
</script>
