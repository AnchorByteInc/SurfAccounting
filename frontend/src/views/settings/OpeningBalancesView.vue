<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <p
      v-if="error"
      class="card p-4 bg-error/10 text-error font-bold"
      role="alert"
    >
      {{ error }}
    </p>

    <p
      v-if="message"
      class="card p-4 bg-primary/10 text-primary font-bold"
      role="status"
    >
      {{ message }}
    </p>

    <div v-if="loading" class="flex justify-center py-12">
      <div
        class="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"
      ></div>
    </div>

    <!-- The books are open: what they were opened at, read-only -->
    <template v-else-if="entry">
      <div class="card">
        <div class="flex flex-wrap items-start justify-between gap-4 mb-6">
          <div>
            <h2 class="text-xl font-bold mb-1">The books are open</h2>
            <p class="text-sm text-muted m-0">
              These figures were posted as journal entry {{ entry.id }} on
              {{ formatDate(entry.date) }}, and they appear in the general
              journal like any other entry.
            </p>
          </div>
          <span class="badge bg-success/20 text-success">Posted</span>
        </div>

        <dl class="grid grid-cols-1 sm:grid-cols-3 gap-x-6 gap-y-4 m-0">
          <div>
            <dt class="text-xs font-bold uppercase tracking-wide text-muted">
              As at
            </dt>
            <dd class="m-0 mt-1 text-sm text-on-surface">
              {{ formatDate(entry.date) }}
            </dd>
          </div>
          <div>
            <dt class="text-xs font-bold uppercase tracking-wide text-muted">
              Reference
            </dt>
            <dd class="m-0 mt-1 text-sm text-on-surface">
              {{ entry.reference || "—" }}
            </dd>
          </div>
          <div>
            <dt class="text-xs font-bold uppercase tracking-wide text-muted">
              Memo
            </dt>
            <dd class="m-0 mt-1 text-sm text-on-surface">
              {{ entry.memo || "—" }}
            </dd>
          </div>
        </dl>
      </div>

      <div class="card p-0 overflow-hidden">
        <div class="px-6 py-4 border-b border-divider">
          <h3 class="text-lg font-bold text-on-surface m-0">
            What each account was opened at
          </h3>
        </div>
        <div class="table-scroll">
          <table class="standard-table">
            <thead>
              <tr>
                <th>Account</th>
                <th class="text-right">Debit</th>
                <th class="text-right">Credit</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="line in entryLines" :key="line.id">
                <td class="whitespace-nowrap text-on-surface">
                  {{ line.code }} — {{ line.name }}
                </td>
                <td class="whitespace-nowrap text-right text-on-surface">
                  {{ Number(line.debit) ? money(line.debit) : "" }}
                </td>
                <td class="whitespace-nowrap text-right text-on-surface">
                  {{ Number(line.credit) ? money(line.credit) : "" }}
                </td>
              </tr>
            </tbody>
            <tfoot>
              <tr class="font-bold border-t border-divider">
                <td class="text-right text-muted uppercase text-xs">Totals</td>
                <td class="text-right">
                  {{ money(entryTotals.debits / 100) }}
                </td>
                <td class="text-right">
                  {{ money(entryTotals.credits / 100) }}
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      </div>

      <div class="card">
        <h3 class="text-lg font-bold mb-2">Correcting these figures</h3>
        <p class="text-sm text-muted mb-6">
          The books are opened once. A correction is not a deletion: reversing
          this entry posts the mirror image on the date you reverse it, so what
          was posted stays in the journal and its net effect is nil. The table
          then comes back empty and the corrected set can be entered over it.
        </p>
        <p class="text-sm text-muted m-0">
          The reversal itself is in the menu at the top right of this screen,
          beside the other steps that undo posted work.
        </p>
      </div>
    </template>

    <!-- The books are not open yet: the guided table -->
    <form v-else class="space-y-6" @submit.prevent="postBalances">
      <div class="card">
        <h2 class="text-xl font-bold mb-2">Open the books</h2>
        <p class="text-sm text-muted mb-6">
          Enter what the business already had on the day these books open: cash
          in the bank, what customers owe, what the bank is owed, the value of
          the equipment. Only balance-sheet accounts carry an opening figure —
          profit and loss accounts start the period at nil — and the two sides
          have to agree before anything is posted.
        </p>

        <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
          <div>
            <label class="form-label" for="opening-date">
              The day the books open
            </label>
            <DateInput id="opening-date" v-model="date" required />
          </div>
          <div class="md:col-span-2">
            <label class="form-label" for="opening-memo">Memo</label>
            <input
              id="opening-memo"
              v-model="memo"
              type="text"
              maxlength="255"
              class="form-input"
              :placeholder="defaultMemo"
            />
          </div>
        </div>
      </div>

      <div class="card p-0 overflow-hidden">
        <div class="px-6 py-4 border-b border-divider">
          <h3 class="text-lg font-bold text-on-surface m-0">
            Balance-sheet accounts
          </h3>
          <p class="text-sm text-muted m-0 mt-1">
            Leave the accounts that open at nil blank. A line is a debit or a
            credit, never both. Balances are shown debit-positive, as the ledger
            keeps them, so a credit balance appears negative.
          </p>
        </div>
        <div class="table-scroll">
          <table class="standard-table">
            <thead>
              <tr>
                <th>Account</th>
                <th>Type</th>
                <th class="text-right">Balance today</th>
                <th class="text-right">Debit</th>
                <th class="text-right">Credit</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="account in accounts" :key="account.account_id">
                <td class="whitespace-nowrap text-on-surface">
                  {{ account.code }} — {{ account.name }}
                </td>
                <td class="whitespace-nowrap text-muted">{{ account.type }}</td>
                <td class="whitespace-nowrap text-right text-muted">
                  {{ money(account.current_balance) }}
                </td>
                <td class="p-2">
                  <input
                    v-model="rows[account.account_id].debit"
                    type="number"
                    step="0.01"
                    min="0"
                    class="form-input rounded-[10px] text-right"
                    :aria-label="`Debit for ${account.code} ${account.name}`"
                    placeholder="0.00"
                    @input="clearOpposite(account.account_id, 'debit')"
                  />
                </td>
                <td class="p-2">
                  <input
                    v-model="rows[account.account_id].credit"
                    type="number"
                    step="0.01"
                    min="0"
                    class="form-input rounded-[10px] text-right"
                    :aria-label="`Credit for ${account.code} ${account.name}`"
                    placeholder="0.00"
                    @input="clearOpposite(account.account_id, 'credit')"
                  />
                </td>
              </tr>
              <tr v-if="accounts.length === 0">
                <td colspan="5" class="px-6 py-10 text-center text-muted">
                  There are no balance-sheet accounts yet. Add one under
                  Settings → Chart of Accounts first.
                </td>
              </tr>
            </tbody>
            <tfoot>
              <tr class="font-bold border-t border-divider">
                <td class="text-right text-muted uppercase text-xs" colspan="3">
                  Totals
                </td>
                <td class="text-right" :class="balanced ? '' : 'text-error'">
                  {{ money(totals.debits / 100) }}
                </td>
                <td class="text-right" :class="balanced ? '' : 'text-error'">
                  {{ money(totals.credits / 100) }}
                </td>
              </tr>
              <tr class="border-t border-divider">
                <td class="text-right text-muted uppercase text-xs" colspan="3">
                  Difference
                </td>
                <td
                  class="text-right font-bold"
                  :class="balanced ? 'text-success' : 'text-error'"
                  colspan="2"
                  data-test="difference"
                >
                  {{ money(totals.difference / 100) }}
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      </div>

      <div class="card">
        <p v-if="!balanced" class="text-error text-sm font-bold m-0">
          <span v-if="totals.debits === 0 && totals.credits === 0">
            Enter at least one amount. Debits and credits have to agree before
            the books can be opened.
          </span>
          <span v-else>
            The set does not balance: debits total
            {{ money(totals.debits / 100) }} and credits total
            {{ money(totals.credits / 100) }}, a difference of
            {{ money(Math.abs(totals.difference) / 100) }} more on the
            {{ totals.difference > 0 ? "debit" : "credit" }} side. Nothing is
            posted until the two sides agree.
          </span>
        </p>
        <p v-else class="text-success text-sm font-bold m-0">
          Debits and credits agree at {{ money(totals.debits / 100) }}.
        </p>
      </div>
    </form>
  </div>
</template>

<script setup>
// Opening balances (M-13): the figures a new set of books starts from.
//
// The table lists every balance-sheet account the API returns and nothing else —
// a Revenue or Expense account starts the period at nil, and the API refuses one
// by name rather than letting the mistake through here.
//
// Three behaviours are deliberate:
//
// * **The totals are live, and a difference is a refusal, not a warning.** The
//   button stays disabled while the two sides disagree, so a set the API would
//   reject is never sent.
// * **The date defaults to the first day of the current fiscal year**, taken from
//   the settings row's `fiscal_year_start_month`, because that is the day the
//   books of a business that started mid-year actually open on.
// * **Once posted, the screen is read-only and offers a reversal.** The books are
//   opened once; a correction is a mirror-image entry, so what was posted stays in
//   the journal rather than being rewritten.
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import openingBalanceService from "../../services/openingBalanceService";
import settingsService from "../../services/settingsService";
import DateInput from "../../components/DateInput.vue";
import NavbarActions from "../../components/NavbarActions.vue";
import { apiErrorMessage } from "../../utils/apiErrors";
import { DEFAULT_CURRENCY, formatMoney } from "../../utils/currencies";
import { formatDate } from "../../utils/dates";
import { saveCancelActions } from "../../utils/navActions";

const router = useRouter();

const data = ref(null);
const rows = ref({});
const date = ref("");
const memo = ref("");
const currency = ref(DEFAULT_CURRENCY);

const loading = ref(true);
const submitting = ref(false);
const error = ref("");
const message = ref("");

const accounts = computed(() => data.value?.accounts ?? []);
const entry = computed(() => data.value?.entry ?? null);

const money = (amount) => formatMoney(amount, currency.value);

const defaultMemo = computed(() =>
  date.value ? `Opening balances at ${date.value}` : "Opening balances",
);

// ---- The live totals ------------------------------------------------------

// Everything is summed in cents: the inputs are text, and `0.1 + 0.2` is not
// `0.3` in a float, which would leave a "balanced" set one cent short.
const toCents = (value) => {
  const number = Number(value);
  return Number.isFinite(number) ? Math.round(number * 100) : 0;
};

const totals = computed(() => {
  let debits = 0;
  let credits = 0;
  accounts.value.forEach((account) => {
    const row = rows.value[account.account_id] || {};
    debits += toCents(row.debit);
    credits += toCents(row.credit);
  });
  return { debits, credits, difference: debits - credits };
});

const balanced = computed(
  () => totals.value.difference === 0 && totals.value.debits > 0,
);

// The amounts of the entry that stands, joined to the accounts they belong to.
const entryLines = computed(() =>
  (entry.value?.lines ?? []).map((line) => {
    const account = accounts.value.find(
      (candidate) => candidate.account_id === line.account_id,
    );
    return {
      ...line,
      code: account?.code ?? "—",
      name: account?.name ?? "Unknown account",
    };
  }),
);

// The two sides of the entry that was posted, which is a different sum from the
// one the editable table shows: once the books are open there are no inputs left
// to total.
const entryTotals = computed(() => {
  let debits = 0;
  let credits = 0;
  entryLines.value.forEach((line) => {
    debits += toCents(line.debit);
    credits += toCents(line.credit);
  });
  return { debits, credits };
});

// ---- Reading and writing --------------------------------------------------

const resetRows = () => {
  const next = {};
  accounts.value.forEach((account) => {
    next[account.account_id] = { debit: "", credit: "" };
  });
  rows.value = next;
};

const applyPayload = (payload) => {
  data.value = payload || null;
  if (!payload?.entry) resetRows();
};

const fetchBalances = async () => {
  loading.value = true;
  error.value = "";
  try {
    const response = await openingBalanceService.getOpeningBalances();
    applyPayload(response.data);
  } catch (err) {
    console.error("Failed to read the opening balances:", err);
    error.value = apiErrorMessage(
      err,
      "The opening balances could not be read.",
    );
  } finally {
    loading.value = false;
  }
};

/**
 * The first day of the fiscal year that is running today.
 *
 * A business whose year starts in April is, in February, still in the year that
 * began last April, so the year is stepped back when this month comes before the
 * start month.
 */
const firstDayOfFiscalYear = (startMonth) => {
  const month = Math.min(Math.max(Number(startMonth) || 1, 1), 12);
  const today = new Date();
  const year =
    today.getMonth() + 1 >= month
      ? today.getFullYear()
      : today.getFullYear() - 1;
  return `${year}-${String(month).padStart(2, "0")}-01`;
};

const fetchSettings = async () => {
  try {
    const response = await settingsService.getSettingsList();
    const settings = response.data?.settings?.[0];
    if (settings?.default_currency) currency.value = settings.default_currency;
    if (!date.value) {
      date.value = firstDayOfFiscalYear(settings?.fiscal_year_start_month);
    }
  } catch (err) {
    // The table is still usable without it: the currency falls back to the
    // default and the date to the first of January.
    console.error("Failed to read the settings:", err);
    if (!date.value) date.value = firstDayOfFiscalYear(1);
  }
};

const clearOpposite = (accountId, field) => {
  const row = rows.value[accountId];
  if (!row) return;
  if (field === "debit" && toCents(row.debit) > 0) row.credit = "";
  else if (field === "credit" && toCents(row.credit) > 0) row.debit = "";
};

//: The lines the API receives: one side per account, and no blank rows.
//
// The amount is sent as the text the person typed rather than as a float, which
// is the form the API documents ("5000.00") and the one it parses exactly.
const linesToPost = () =>
  accounts.value
    .map((account) => {
      const row = rows.value[account.account_id] || {};
      const debit = toCents(row.debit);
      const credit = toCents(row.credit);
      if (debit > 0) {
        return { account_id: account.account_id, debit: String(row.debit) };
      }
      if (credit > 0) {
        return { account_id: account.account_id, credit: String(row.credit) };
      }
      return null;
    })
    .filter(Boolean);

const postBalances = async () => {
  if (!balanced.value || submitting.value) return;

  const lines = linesToPost();
  const confirmed = confirm(
    `Post ${lines.length} opening ${lines.length === 1 ? "figure" : "figures"} ` +
      `totalling ${money(totals.value.debits / 100)} as the entry the books open ` +
      "with? The books are opened once: correcting these figures later means " +
      "reversing this entry and posting a corrected set.",
  );
  if (!confirmed) return;

  submitting.value = true;
  error.value = "";
  message.value = "";
  try {
    const response = await openingBalanceService.postOpeningBalances({
      date: date.value,
      memo: memo.value,
      lines,
    });
    applyPayload(response.data);
    message.value = response.data?.message || "Opening balances posted.";
  } catch (err) {
    console.error("Failed to post the opening balances:", err);
    // The API's own sentence names what is wrong — an unbalanced set, a closed
    // period, books that are already open — and is worth more than a fallback.
    error.value = apiErrorMessage(err, "The opening balances were not posted.");
  } finally {
    submitting.value = false;
  }
};

const reverseBalances = async () => {
  if (submitting.value) return;

  const confirmed = confirm(
    "Reverse the opening entry? This posts the mirror image, dated today, and " +
      "leaves the original entry in the journal: nothing is deleted. The books " +
      "can then be opened again with a corrected set.",
  );
  if (!confirmed) return;

  submitting.value = true;
  error.value = "";
  message.value = "";
  try {
    const response = await openingBalanceService.reverseOpeningBalances();
    applyPayload(response.data);
    message.value = response.data?.message || "Opening balances reversed.";
  } catch (err) {
    console.error("Failed to reverse the opening balances:", err);
    error.value = apiErrorMessage(err, "The opening entry was not reversed.");
  } finally {
    submitting.value = false;
  }
};

onMounted(async () => {
  await Promise.all([fetchBalances(), fetchSettings()]);
});

// One place for what this screen can do. Before the books are open it is a form,
// so it leads with the posting and offers the way out beside it; once they are
// open the screen is read-only and the only step left — the reversal that corrects
// a mistake — is destructive, so it waits behind the overflow menu.
const navActions = computed(() => {
  if (!entry.value) {
    return saveCancelActions({
      onSave: postBalances,
      onCancel: () => router.push("/settings"),
      // Nothing is posted while the two sides disagree, so the action says so by
      // being unavailable rather than failing after the click.
      busy: submitting.value || !balanced.value || !date.value,
      saveLabel: "Post opening balances",
    });
  }

  return [
    {
      key: "back",
      label: "Back",
      icon: "arrow_back",
      primary: true,
      onClick: () => router.push("/settings"),
    },
    {
      key: "reverse",
      label: "Reverse opening balances",
      icon: "undo",
      tone: "error",
      menuOnly: true,
      disabled: submitting.value,
      onClick: reverseBalances,
    },
  ];
});
</script>
