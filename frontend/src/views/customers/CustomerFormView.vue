<template>
  <div class="max-w-2xl mx-auto space-y-6">
    <form @submit.prevent="handleSubmit" class="card space-y-4">
      <FormAlert :message="saveError" @dismiss="saveError = ''" />

      <div class="form-group">
        <label class="form-label">Name *</label>
        <input
          v-model="form.name"
          type="text"
          required
          class="form-input"
          placeholder="Customer name"
        />
        <p v-if="errors.name" class="text-error text-xs mt-1">
          {{ errors.name[0] }}
        </p>
      </div>

      <div class="form-group">
        <label class="form-label">Primary Contact Name</label>
        <input
          v-model="form.primary_contact_name"
          type="text"
          class="form-input"
          placeholder="Primary contact name"
        />
        <p v-if="errors.primary_contact_name" class="text-error text-xs mt-1">
          {{ errors.primary_contact_name[0] }}
        </p>
      </div>

      <div class="form-group">
        <label class="form-label">Email</label>
        <input
          v-model="form.email"
          type="email"
          class="form-input"
          placeholder="email@example.com"
        />
        <p v-if="errors.email" class="text-error text-xs mt-1">
          {{ errors.email[0] }}
        </p>
      </div>

      <div class="form-group">
        <label class="form-label">Phone</label>
        <input
          v-model="form.phone"
          type="text"
          class="form-input"
          placeholder="Phone number"
        />
        <p v-if="errors.phone" class="text-error text-xs mt-1">
          {{ errors.phone[0] }}
        </p>
      </div>

      <div class="form-group">
        <label class="form-label">Website</label>
        <input
          v-model="form.website"
          type="text"
          class="form-input"
          placeholder="https://example.com"
        />
        <p v-if="errors.website" class="text-error text-xs mt-1">
          {{ errors.website[0] }}
        </p>
      </div>

      <div class="form-group">
        <label class="form-label">Billing Address</label>
        <textarea
          v-model="form.billing_address"
          rows="3"
          class="form-input"
          placeholder="Street, City, Zip, Country"
        ></textarea>
        <p v-if="errors.billing_address" class="text-error text-xs mt-1">
          {{ errors.billing_address[0] }}
        </p>
      </div>

      <div class="form-group">
        <label class="form-label">Shipping Address</label>
        <textarea
          v-model="form.shipping_address"
          rows="3"
          class="form-input"
          placeholder="Street, City, Zip, Country"
        ></textarea>
        <p v-if="errors.shipping_address" class="text-error text-xs mt-1">
          {{ errors.shipping_address[0] }}
        </p>
      </div>

      <CurrencySelect
        v-model="form.currency"
        label="Billing Currency"
        hint="Invoices for this customer start in this currency. Leave it as the ledger's currency unless they are billed in another one."
        allow-empty
      />
      <p v-if="errors.currency" class="text-error text-xs -mt-2">
        {{ errors.currency[0] }}
      </p>

      <!-- What the invoice has to carry and what this customer trades on (M-15,
           M-16). The defaults live on the settings row; these override them for
           this customer alone. -->
      <div class="pt-4 border-t border-divider space-y-4">
        <h3 class="text-lg font-bold text-on-surface">Trading Terms</h3>

        <div class="form-group">
          <label class="form-label" for="tax_id">Tax ID</label>
          <input
            id="tax_id"
            v-model="form.tax_id"
            type="text"
            class="form-input"
            placeholder="Their VAT or tax registration number"
          />
          <p class="text-xs text-muted mt-1">
            Printed on the invoices sent to this customer, as a VAT invoice has
            to carry it.
          </p>
          <p v-if="errors.tax_id" class="text-error text-xs mt-1">
            {{ errors.tax_id[0] }}
          </p>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div class="form-group">
            <label class="form-label" for="payment_terms_days"
              >Payment Terms (days)</label
            >
            <input
              id="payment_terms_days"
              v-model.number="form.payment_terms_days"
              type="number"
              min="0"
              max="365"
              class="form-input"
              placeholder="The installation's default"
            />
            <p class="text-xs text-muted mt-1">
              How long this customer has to pay. Leave it blank to use the
              installation's default.
            </p>
            <p v-if="errors.payment_terms_days" class="text-error text-xs mt-1">
              {{ errors.payment_terms_days[0] }}
            </p>
          </div>

          <div class="form-group">
            <label class="form-label" for="credit_limit">Credit Limit</label>
            <input
              id="credit_limit"
              v-model.number="form.credit_limit"
              type="number"
              min="0"
              step="0.01"
              class="form-input"
              placeholder="No limit"
            />
            <p class="text-xs text-muted mt-1">
              The most they may owe at once. Leave it blank for no limit;
              posting past it needs an administrator.
            </p>
            <p v-if="errors.credit_limit" class="text-error text-xs mt-1">
              {{ errors.credit_limit[0] }}
            </p>
          </div>
        </div>
      </div>

      <div class="pt-6 border-t border-divider flex justify-end">
        <button type="submit" :disabled="submitting" class="btn-primary">
          {{ submitting ? "Saving..." : "Save Customer" }}
        </button>
      </div>
    </form>
  </div>
</template>

<script setup>
import { ref, onMounted, computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import customerService from "../../services/customerService";
import CurrencySelect from "../../components/CurrencySelect.vue";
import FormAlert from "../../components/FormAlert.vue";
import { apiErrorMessage, fieldErrors } from "../../utils/apiErrors";
import { optionalNumber } from "../../utils/forms";

const route = useRoute();
const router = useRouter();

const isEdit = computed(() => !!route.params.id);
const submitting = ref(false);
const errors = ref({});
//: A refusal that names no field, shown in the banner at the top of the form.
const saveError = ref("");

const form = ref({
  name: "",
  primary_contact_name: "",
  email: "",
  phone: "",
  website: "",
  billing_address: "",
  shipping_address: "",
  // Empty means "the ledger's currency", which is what the API stores as null.
  currency: "",
  // Trading terms (M-15, M-16). `null` means "not set": the installation's
  // default terms, and no credit limit. An emptied number input holds `""`, so
  // `handleSubmit` normalizes both through `optionalNumber`.
  tax_id: "",
  payment_terms_days: null,
  credit_limit: null,
});

const fetchCustomer = async () => {
  if (!isEdit.value) return;
  try {
    const response = await customerService.getCustomer(route.params.id);
    const {
      name,
      primary_contact_name,
      email,
      phone,
      website,
      billing_address,
      shipping_address,
      currency,
      tax_id,
      payment_terms_days,
      credit_limit,
    } = response.data;
    form.value = {
      name,
      primary_contact_name: primary_contact_name || "",
      email: email || "",
      phone: phone || "",
      website: website || "",
      billing_address: billing_address || "",
      shipping_address: shipping_address || "",
      currency: currency || "",
      tax_id: tax_id || "",
      payment_terms_days: payment_terms_days ?? null,
      credit_limit:
        credit_limit === null || credit_limit === undefined
          ? null
          : Number(credit_limit),
    };
  } catch (error) {
    console.error("Failed to fetch customer:", error);
    alert("Failed to load customer data.");
    router.push("/customers");
  }
};

const handleSubmit = async () => {
  submitting.value = true;
  errors.value = {};
  saveError.value = "";
  // A cleared number input holds `""`, and the API stores "not set" as `null`
  // (M-16): the installation's default terms, and no credit limit.
  const payload = {
    ...form.value,
    payment_terms_days: optionalNumber(form.value.payment_terms_days),
    credit_limit: optionalNumber(form.value.credit_limit),
  };
  try {
    if (isEdit.value) {
      await customerService.updateCustomer(route.params.id, payload);
    } else {
      await customerService.createCustomer(payload);
    }
    router.push("/customers");
  } catch (error) {
    console.error("Failed to save customer:", error);
    // Field messages are shown next to their input; a 400 that names no field
    // (a duplicate email, say) has to be told instead of silently dropped.
    errors.value = fieldErrors(error);
    if (Object.keys(errors.value).length === 0) {
      saveError.value = apiErrorMessage(
        error,
        "An error occurred while saving.",
      );
    }
  } finally {
    submitting.value = false;
  }
};

onMounted(fetchCustomer);
</script>
