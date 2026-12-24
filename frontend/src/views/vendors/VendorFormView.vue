<template>
  <div class="max-w-2xl mx-auto space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!--
      Why the last save was refused. The banner sits at the top rather than under
      the form — Save is in the action bar, so a message appended after the last
      field is one nobody sees — and it scrolls itself into view.
    -->
    <FormAlert :message="saveError" @dismiss="saveError = ''" />

    <form ref="formRef" @submit.prevent="handleSubmit" class="card space-y-4">
      <div class="form-group">
        <label class="form-label">Name *</label>
        <input
          v-model="form.name"
          type="text"
          required
          class="form-input"
          placeholder="Vendor name"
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
        <label class="form-label">Address</label>
        <textarea
          v-model="form.address"
          rows="3"
          class="form-input"
          placeholder="Street, City, Zip, Country"
        ></textarea>
        <p v-if="errors.address" class="text-error text-xs mt-1">
          {{ errors.address[0] }}
        </p>
      </div>

      <CurrencySelect
        v-model="form.currency"
        label="Billing Currency"
        hint="Bills from this vendor start in this currency. Leave it as the ledger's currency unless they invoice you in another one."
        allow-empty
      />
      <p v-if="errors.currency" class="text-error text-xs -mt-2">
        {{ errors.currency[0] }}
      </p>

      <!-- What the vendor's bills have to be checked against, and what we may owe
           them (M-15, M-16). The defaults live on the settings row; these override
           them for this vendor alone. -->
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
            Kept with the record so the purchase side of a tax return can be
            checked against the vendor's own registration.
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
              How long this vendor gives us to pay. Leave it blank to use the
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
              The most we may owe them at once. Leave it blank for no limit;
              approving past it needs an administrator.
            </p>
            <p v-if="errors.credit_limit" class="text-error text-xs mt-1">
              {{ errors.credit_limit[0] }}
            </p>
          </div>
        </div>
      </div>
    </form>
  </div>
</template>

<script setup>
import { ref, onMounted, computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import vendorService from "../../services/vendorService";
import { apiErrorMessage, fieldErrors } from "../../utils/apiErrors";
import { optionalNumber, submitForm } from "../../utils/forms";
import CurrencySelect from "../../components/CurrencySelect.vue";
import FormAlert from "../../components/FormAlert.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { saveCancelActions } from "../../utils/navActions";

const route = useRoute();
const router = useRouter();

const isEdit = computed(() => !!route.params.id);
const submitting = ref(false);
//: The form element, so Save in the action bar submits it — and the browser's own
//: `required` checks still run.
const formRef = ref(null);
const errors = ref({});
//: A refusal that names no field, shown in the banner at the top of the form.
const saveError = ref("");

const form = ref({
  name: "",
  primary_contact_name: "",
  email: "",
  phone: "",
  address: "",
  // Empty means "the ledger's currency", which is what the API stores as null.
  currency: "",
  // Trading terms (M-15, M-16): `null` is "not set", which is the installation's
  // default terms and no credit limit. An emptied number input holds `""`, so
  // `handleSubmit` normalizes both through `optionalNumber`.
  tax_id: "",
  payment_terms_days: null,
  credit_limit: null,
});

const fetchVendor = async () => {
  if (!isEdit.value) return;
  try {
    const response = await vendorService.getVendor(route.params.id);
    const {
      name,
      primary_contact_name,
      email,
      phone,
      address,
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
      address: address || "",
      currency: currency || "",
      tax_id: tax_id || "",
      payment_terms_days: payment_terms_days ?? null,
      credit_limit:
        credit_limit === null || credit_limit === undefined
          ? null
          : Number(credit_limit),
    };
  } catch (error) {
    console.error("Failed to fetch vendor:", error);
    alert("Failed to load vendor data.");
    router.push("/vendors");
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
      await vendorService.updateVendor(route.params.id, payload);
    } else {
      await vendorService.createVendor(payload);
    }
    router.push("/vendors");
  } catch (error) {
    console.error("Failed to save vendor:", error);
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

onMounted(async () => {
  if (isEdit.value) {
    await fetchVendor();
  }
});

// Save leads the bar and Cancel leaves, both with their word — the same pair every
// other form offers.
const navActions = computed(() =>
  saveCancelActions({
    onSave: submitForm(formRef),
    onCancel: () => router.push("/vendors"),
    busy: submitting.value,
  }),
);
</script>
