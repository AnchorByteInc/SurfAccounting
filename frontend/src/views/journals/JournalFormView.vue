<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!--
      Why the last save was refused. The banner sits at the top rather than under
      the form — the Save button is in the action bar, so a message appended after
      the last field is one nobody sees — and it scrolls itself into view.
    -->
    <FormAlert :message="error" @dismiss="error = null" />

    <form @submit.prevent="saveEntry" class="space-y-6">
      <div class="card grid grid-cols-1 md:grid-cols-4 gap-6">
        <div class="form-group">
          <label class="form-label">Date</label>
          <DateInput v-model="form.date" required />
        </div>
        <div class="form-group">
          <label class="form-label">Transaction Type</label>
          <select v-model="form.transaction_type" class="form-select">
            <option value="Journal Entry">Journal Entry</option>
            <option value="Expense">Expense</option>
            <option value="Transfer">Transfer</option>
            <option value="Deposit">Deposit</option>
            <option value="Invoice">Invoice</option>
            <option value="Payment">Payment</option>
            <option value="Credit Card Payment">Credit Card Payment</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">Reference</label>
          <input
            v-model="form.reference"
            type="text"
            class="form-input"
            placeholder="Optional ref #"
          />
        </div>
        <div class="form-group">
          <label class="form-label">Memo</label>
          <input
            v-model="form.memo"
            type="text"
            class="form-input"
            placeholder="Global description"
          />
        </div>
      </div>

      <div class="card p-0 overflow-hidden">
        <div class="px-6 py-4 border-b border-divider">
          <h3 class="text-lg font-bold text-on-surface">Journal Lines</h3>
        </div>
        <!-- The lines table is wider than a phone; it scrolls on its own so the
             card's rounded corners do not clip the last column. -->
        <div class="table-scroll">
          <table class="standard-table">
            <thead>
              <tr>
                <th class="w-1/4">Account</th>
                <th class="w-1/4">Line Description</th>
                <th class="text-right">Debit</th>
                <th class="text-right">Credit</th>
                <th class="text-right"></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(line, index) in form.lines" :key="index">
                <td class="p-2">
                  <select
                    v-model="line.account_id"
                    required
                    class="form-select rounded-[10px]"
                  >
                    <option disabled value="">Select an account</option>
                    <option
                      v-for="account in accounts"
                      :key="account.id"
                      :value="account.id"
                    >
                      {{ account.code }} - {{ account.name }}
                    </option>
                  </select>
                </td>
                <td class="p-2">
                  <input
                    v-model="line.description"
                    type="text"
                    class="form-input rounded-[10px]"
                    placeholder="Line details..."
                  />
                </td>
                <td class="p-2">
                  <input
                    v-model.number="line.debit"
                    type="number"
                    step="0.01"
                    min="0"
                    class="form-input rounded-[10px] text-right"
                    placeholder="0.00"
                    @input="clearOpposite(line, 'debit')"
                  />
                </td>
                <td class="p-2">
                  <input
                    v-model.number="line.credit"
                    type="number"
                    step="0.01"
                    min="0"
                    class="form-input rounded-[10px] text-right"
                    placeholder="0.00"
                    @input="clearOpposite(line, 'credit')"
                  />
                </td>
                <td class="p-2 text-right">
                  <button
                    type="button"
                    @click="removeLine(index)"
                    class="p-2 hover:bg-primary/8 rounded-full text-error"
                    :disabled="form.lines.length <= 2"
                    title="Remove"
                  >
                    <span class="material-icons">delete</span>
                  </button>
                </td>
              </tr>
            </tbody>
            <tfoot>
              <tr class="font-bold border-t border-divider">
                <td
                  class="px-6 py-4 text-right text-muted uppercase text-xs"
                  colspan="2"
                >
                  Totals
                </td>
                <td
                  class="px-6 py-4 text-right"
                  :class="{
                    'text-error': !isBalanced,
                    'text-on-surface': isBalanced,
                  }"
                >
                  {{ formatMoney(totalDebits, currency) }}
                </td>
                <td
                  class="px-6 py-4 text-right"
                  :class="{
                    'text-error': !isBalanced,
                    'text-on-surface': isBalanced,
                  }"
                >
                  {{ formatMoney(totalCredits, currency) }}
                </td>
                <td></td>
              </tr>
            </tfoot>
          </table>
        </div>
        <div class="p-6 border-t border-divider">
          <button
            type="button"
            @click="addLine"
            class="h-[40px] px-4 rounded-full text-sm text-primary font-bold hover:bg-primary/8 flex items-center gap-1"
          >
            <span class="material-icons text-[18px]">add</span>
            Add Line
          </button>
        </div>
      </div>

      <div
        v-if="isLedgerOwned"
        class="mx-4 p-4 rounded-lg bg-primary/5 text-sm text-muted"
      >
        This entry was posted by the ledger from
        <strong>{{ sourceModule }}</strong> {{ sourceId }} and is read-only
        here: editing or deleting it would restate a period that has already
        been reported. Change the document or payment it belongs to instead — or
        reverse this entry from the journal list.
      </div>
    </form>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import journalService from "../../services/journalService";
import accountService from "../../services/accountService";
import DateInput from "../../components/DateInput.vue";
import FormAlert from "../../components/FormAlert.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { formatMoney } from "../../utils/currencies";
import { moneyString, sumMoney } from "../../utils/money";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { apiErrorMessage } from "../../utils/apiErrors";
import { saveCancelActions } from "../../utils/navActions";
import { useLedgerCurrency } from "../../composables/useLedgerCurrency";

const route = useRoute();
const router = useRouter();

const isEdit = computed(() => !!route.params.id);
const loading = ref(false);
const error = ref(null);
const accounts = ref([]);
//: A journal entry has no currency of its own: its lines are posted in the
//: ledger's, which is what the settings row records.
const { currency, load: loadCurrency } = useLedgerCurrency();
//: Where an entry came from when the ledger posted it itself; those are
//: read-only here, so the form says so before the save is refused.
const sourceModule = ref("");
const sourceId = ref(null);
const isLedgerOwned = computed(() => !!sourceModule.value);

const form = ref({
  date: new Date().toISOString().substr(0, 10),
  transaction_type: "Journal Entry",
  reference: "",
  memo: "",
  lines: [
    { account_id: "", description: "", debit: null, credit: null },
    { account_id: "", description: "", debit: null, credit: null },
  ],
});

// Both totals are summed the way the ledger sums them — rounded to the currency's
// minor unit — so a total that reads as balanced here is the total the API posts
// rather than one that is a cent away from it (Q-08).
const totalDebits = computed(() =>
  sumMoney(
    form.value.lines.map((line) => line.debit),
    currency.value,
  ),
);

const totalCredits = computed(() =>
  sumMoney(
    form.value.lines.map((line) => line.credit),
    currency.value,
  ),
);

const isBalanced = computed(
  () => totalDebits.value > 0 && totalDebits.value === totalCredits.value,
);

/**
 * A debit or credit as the API stores it: the typed decimal string, and `null`
 * for a zero, which is the side of the entry the line does not use.
 *
 * No float is involved either way: a `parseFloat` round trip is how an amount
 * reaches the ledger as a different number than the one that was typed.
 */
const postedAmount = (value) => {
  const text = moneyString(value);
  return text && /[1-9]/.test(text) ? text : null;
};

const fetchAccounts = async () => {
  try {
    // A picker, not a page: every account has to be offered, up to the API's
    // ceiling on one page (Q-01).
    const response = await accountService.getAccounts({
      per_page: PICKER_PAGE_SIZE,
    });
    accounts.value = response.data.accounts;
  } catch (err) {
    console.error("Failed to fetch accounts:", err);
  }
};

const fetchEntry = async () => {
  if (!isEdit.value) return;
  try {
    const response = await journalService.getJournalEntry(route.params.id);
    const data = response.data;
    form.value = {
      date: data.date,
      transaction_type: data.transaction_type || "Journal Entry",
      reference: data.reference || "",
      memo: data.memo || "",
      lines: data.lines.map((line) => ({
        id: line.id,
        account_id: line.account_id,
        description: line.description || "",
        // The API's own decimal strings, so an unchanged line is saved back
        // exactly as it was stored.
        debit: postedAmount(line.debit),
        credit: postedAmount(line.credit),
      })),
    };
    sourceModule.value = data.source_module || "";
    sourceId.value = data.source_id ?? null;
  } catch (err) {
    console.error("Failed to fetch entry:", err);
    error.value = apiErrorMessage(err, "Failed to load journal entry.");
  }
};

const addLine = () => {
  form.value.lines.push({
    account_id: "",
    description: "",
    debit: null,
    credit: null,
  });
};

const removeLine = (index) => {
  form.value.lines.splice(index, 1);
};

const clearOpposite = (line, field) => {
  if (field === "debit" && line.debit > 0) {
    line.credit = null;
  } else if (field === "credit" && line.credit > 0) {
    line.debit = null;
  }
};

const saveEntry = async () => {
  if (!isBalanced.value) {
    error.value = "Journal entry must be balanced and have non-zero amounts.";
    return;
  }

  loading.value = true;
  error.value = null;

  try {
    const payload = {
      ...form.value,
      lines: form.value.lines
        .map((line) => ({
          ...line,
          debit: postedAmount(line.debit),
          credit: postedAmount(line.credit),
        }))
        .filter((line) => line.debit !== null || line.credit !== null),
    };

    if (isEdit.value) {
      await journalService.updateJournalEntry(route.params.id, payload);
    } else {
      await journalService.createJournalEntry(payload);
    }
    router.push("/journals");
  } catch (err) {
    console.error("Save error:", err);
    // The API's own sentence is the useful one: it names the closed period, the
    // document the entry belongs to, or the line-level refusal it is answering.
    error.value = apiErrorMessage(err, "Failed to save journal entry.");
  } finally {
    loading.value = false;
  }
};

// Save leads the bar and Cancel leaves, both with their word — the same pair every
// other form offers. An entry the ledger posted itself cannot be rewritten here, so
// there is nothing to offer: the way back is the header's own back link, which this
// route already carries (`meta.backPath`), and an action bar is allowed to be empty.
const navActions = computed(() => {
  if (isLedgerOwned.value) return [];

  return saveCancelActions({
    onSave: saveEntry,
    onCancel: () => router.push("/journals"),
    // A journal entry that does not balance cannot be saved, so the action says so
    // by being unavailable rather than failing after the click.
    busy: loading.value || !isBalanced.value,
  });
});

onMounted(() => {
  loadCurrency();
  fetchAccounts();
  fetchEntry();
});
</script>
