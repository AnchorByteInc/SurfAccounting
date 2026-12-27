<template>
  <div class="space-y-6">
    <p v-if="errorMessage" class="card text-error text-sm" role="alert">
      {{ errorMessage }}
    </p>

    <!-- The account the statement belongs to, whatever state it is in. -->
    <div v-if="accountDetails.name" class="card">
      <div class="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 class="mb-1">{{ accountDetails.name }}</h2>
          <p class="text-sm text-muted">
            <span v-if="accountDetails.account_code">
              {{ accountDetails.account_code }} -
              {{ accountDetails.account_name }}
            </span>
            <span v-if="accountDetails.account_number">
              · {{ accountDetails.account_number }}
            </span>
            · balance {{ money(accountDetails.balance) }}
          </p>
        </div>
        <StatusPill
          v-if="current"
          :status="current.status"
          :status-classes="reconciliationStatusClasses"
        />
      </div>
    </div>

    <div v-if="loading" class="flex justify-center py-12">
      <div
        class="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"
      ></div>
    </div>

    <template v-else>
      <!-- No reconciliation in progress: start one. -->
      <div v-if="!current" class="card max-w-2xl space-y-6">
        <div>
          <h3 class="mb-2">Start a reconciliation</h3>
          <p class="text-sm text-muted">
            A reconciliation agrees one period of this account with the
            statement the bank sent: import the statement, tick off the ledger
            lines it explains, and the difference between the two has to come to
            zero before the period can be completed. Only one reconciliation can
            be open on an account at a time.
          </p>
        </div>

        <form @submit.prevent="startReconciliation" class="space-y-6">
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-6">
            <div class="form-group">
              <label class="form-label" for="reconciliation_start">
                Start Date
              </label>
              <DateInput
                id="reconciliation_start"
                v-model="startForm.start_date"
              />
            </div>
            <div class="form-group">
              <label class="form-label" for="reconciliation_end">
                End Date
              </label>
              <DateInput id="reconciliation_end" v-model="startForm.end_date" />
            </div>
          </div>

          <div class="form-group">
            <label class="form-label" for="reconciliation_ending_balance">
              Statement Closing Balance
            </label>
            <input
              id="reconciliation_ending_balance"
              v-model="startForm.ending_balance"
              type="number"
              step="0.01"
              required
              class="form-input"
              placeholder="0.00"
            />
            <p class="text-xs text-muted mt-1">
              {{ closingBalanceHint }}
            </p>
          </div>

          <div class="flex justify-end">
            <button type="submit" class="btn-primary" :disabled="starting">
              {{ starting ? "Starting..." : "Start Reconciliation" }}
            </button>
          </div>
        </form>
      </div>

      <template v-else>
        <!-- The arithmetic of the open (or agreed) period. -->
        <div class="card space-y-6">
          <div>
            <h3 class="mb-1">
              {{ current.start_date }} to {{ current.end_date }}
            </h3>
            <p class="text-sm text-muted">
              <template v-if="isDraft">
                In progress: clear the lines the statement explains, then agree
                the period.
              </template>
              <template v-else>
                Agreed on {{ current.completed_date || "—" }}.
              </template>
            </p>
          </div>

          <div class="grid grid-cols-2 lg:grid-cols-5 gap-4">
            <div>
              <p class="text-xs font-bold uppercase tracking-widest text-muted">
                Starting Balance
              </p>
              <p class="font-bold text-on-surface">
                {{ money(current.starting_balance) }}
              </p>
            </div>
            <div>
              <p class="text-xs font-bold uppercase tracking-widest text-muted">
                Cleared Total
              </p>
              <p class="font-bold text-on-surface">
                {{ money(current.cleared_total) }}
              </p>
            </div>
            <div>
              <p class="text-xs font-bold uppercase tracking-widest text-muted">
                Ledger Closing Balance
              </p>
              <p class="font-bold text-on-surface">
                {{ money(current.cleared_balance) }}
              </p>
            </div>
            <div>
              <p class="text-xs font-bold uppercase tracking-widest text-muted">
                Statement Closing Balance
              </p>
              <p class="font-bold text-on-surface">
                {{ money(current.ending_balance) }}
              </p>
            </div>
            <div>
              <p class="text-xs font-bold uppercase tracking-widest text-muted">
                Difference
              </p>
              <p
                class="font-bold"
                :class="isBalanced ? 'text-green-700' : 'text-error'"
              >
                {{ money(current.difference) }}
              </p>
            </div>
          </div>

          <p
            class="rounded-[14px] p-4 text-sm font-bold"
            :class="
              isBalanced
                ? 'bg-green-50 text-green-700'
                : 'bg-error/10 text-error'
            "
          >
            {{ differenceSentence }}
          </p>
        </div>

        <!-- A draft is the only state anything can be changed in. -->
        <div v-if="isDraft" class="card space-y-6">
          <div class="grid grid-cols-1 md:grid-cols-2 gap-6">
            <form @submit.prevent="saveClosingBalance" class="form-group">
              <label class="form-label" for="draft_ending_balance">
                Statement Closing Balance
              </label>
              <div class="flex items-start gap-2">
                <input
                  id="draft_ending_balance"
                  v-model="closingBalance"
                  type="number"
                  step="0.01"
                  class="form-input"
                />
                <button
                  type="submit"
                  class="btn-secondary whitespace-nowrap"
                  :disabled="savingBalance"
                >
                  {{ savingBalance ? "Saving..." : "Save Closing Balance" }}
                </button>
              </div>
              <p class="text-xs text-muted mt-1">
                {{ closingBalanceHint }}
              </p>
            </form>

            <div>
              <button
                type="button"
                class="btn-primary w-full sm:w-auto"
                :disabled="!canComplete || completing"
                @click="complete"
              >
                {{ completing ? "Completing..." : "Complete Reconciliation" }}
              </button>
              <p v-if="!canComplete" class="text-xs text-muted mt-2">
                {{ completeBlockedReason }}
              </p>
            </div>
          </div>

          <div class="pt-6 border-t border-divider flex justify-end">
            <button type="button" class="btn-error" @click="deleteDraft">
              Delete Draft
            </button>
          </div>
        </div>

        <!-- Importing the statement is a draft-only action too. -->
        <div v-if="isDraft" class="card space-y-4">
          <div>
            <h3 class="mb-1">Import the statement</h3>
            <p class="text-sm text-muted">
              Upload the CSV the bank or card issuer sent, unchanged: a header
              row with <code>date</code> and <code>amount</code>, or
              <code>date</code> with <code>debit</code> and <code>credit</code>.
              A <code>description</code> column is optional, and so is
              <code>reference</code>.
            </p>
            <!--
              A card's export prints a purchase as a positive amount, the other
              way round from a bank's. Saying so here is what stops somebody
              "correcting" a file that is already right (M-24).
            -->
            <p v-if="isCreditCard" class="text-xs text-muted">
              A card statement is printed the other way round from a bank's: a
              purchase is a positive amount and paying the card is negative.
              Import it exactly as it came — the amounts are shown here the way
              the statement prints them.
            </p>
          </div>

          <input
            id="statement_file"
            type="file"
            accept=".csv"
            class="form-input"
            :disabled="importing"
            @change="importStatement"
          />

          <p v-if="importing" class="text-sm text-muted">Importing...</p>
          <p v-else-if="importResult" class="text-sm font-bold text-on-surface">
            Imported statement: {{ importResult.imported }} row(s),
            {{ importResult.matched }} matched to the ledger,
            {{ importResult.unmatched }} still to explain.
          </p>

          <details>
            <summary class="cursor-pointer text-sm font-bold text-primary">
              Show an example
            </summary>
            <pre
              class="mt-2 p-4 rounded-[14px] bg-background text-xs overflow-x-auto"
              >{{ statementExample }}</pre>
          </details>
        </div>

        <!-- The two sides: what the bank reported and what the ledger holds. -->
        <div v-if="isDraft" class="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <TableCard>
            <template #header>
              <div class="flex flex-wrap items-center justify-between gap-2">
                <h3>Statement</h3>
                <span class="chip">
                  {{ current.statement_lines.length }} row(s)
                </span>
              </div>
            </template>
            <table class="standard-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Description</th>
                  <th class="text-right">Amount</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in current.statement_lines" :key="row.id">
                  <td class="whitespace-nowrap text-muted">{{ row.date }}</td>
                  <td class="text-on-surface">
                    {{ row.description || row.reference || "—" }}
                  </td>
                  <td class="whitespace-nowrap text-right text-on-surface">
                    {{ money(row.amount) }}
                  </td>
                  <td class="whitespace-nowrap text-right">
                    <span
                      class="badge"
                      :class="
                        row.matched
                          ? 'bg-green-100 text-green-800'
                          : 'bg-error/10 text-error'
                      "
                    >
                      {{ row.matched ? "Matched" : "Unmatched" }}
                    </span>
                  </td>
                </tr>
                <tr v-if="current.statement_lines.length === 0">
                  <td colspan="4" class="px-6 py-10 text-center text-muted">
                    No statement imported yet.
                  </td>
                </tr>
              </tbody>
            </table>
          </TableCard>

          <TableCard>
            <template #header>
              <div class="flex flex-wrap items-center justify-between gap-2">
                <h3>Ledger Lines</h3>
                <span class="chip">
                  {{ clearedCount }} of {{ current.lines.length }} cleared
                </span>
              </div>
            </template>
            <table class="standard-table">
              <thead>
                <tr>
                  <th>Cleared</th>
                  <th>Date</th>
                  <th>Reference / Memo</th>
                  <th class="text-right">Amount</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="line in current.lines"
                  :key="line.journal_entry_line_id"
                >
                  <td>
                    <input
                      type="checkbox"
                      v-model="line.cleared"
                      :aria-label="`Clear ${lineLabel(line)}`"
                      @change="toggleLine(line)"
                    />
                  </td>
                  <td class="whitespace-nowrap text-muted">
                    {{ line.date }}
                    <!--
                      A line this period cleared but that was posted before it
                      started: it is settled here so a later period does not
                      claim it again, but it does not explain this period's
                      movement.
                    -->
                    <span
                      v-if="isEarlierPeriod(line)"
                      class="chip mt-1"
                      title="Outstanding item from an earlier period"
                    >
                      Earlier period
                    </span>
                  </td>
                  <td class="text-on-surface">{{ lineLabel(line) }}</td>
                  <td class="whitespace-nowrap text-right text-on-surface">
                    {{ money(line.amount) }}
                  </td>
                </tr>
                <tr v-if="current.lines.length === 0">
                  <td colspan="4" class="px-6 py-10 text-center text-muted">
                    Nothing was posted to this account by
                    {{ current.end_date }}.
                  </td>
                </tr>
              </tbody>
            </table>
          </TableCard>
        </div>

        <p v-if="isDraft" class="text-xs text-muted">
          Lines dated before {{ current.start_date }} are outstanding items from
          an earlier period: they are cleared here, but only what moved inside
          the period counts towards the cleared total.
        </p>

        <!-- A completed reconciliation is read-only: it is the record of a
             period that was agreed with the bank. -->
        <TableCard v-if="!isDraft">
          <template #header>
            <h3>Lines cleared</h3>
          </template>
          <table class="standard-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Reference / Memo</th>
                <th class="text-right">Amount</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="line in clearedLines"
                :key="line.journal_entry_line_id"
              >
                <td class="whitespace-nowrap text-muted">{{ line.date }}</td>
                <td class="text-on-surface">{{ lineLabel(line) }}</td>
                <td class="whitespace-nowrap text-right text-on-surface">
                  {{ money(line.amount) }}
                </td>
              </tr>
              <tr v-if="clearedLines.length === 0">
                <td colspan="3" class="px-6 py-10 text-center text-muted">
                  No ledger lines were cleared by this reconciliation.
                </td>
              </tr>
            </tbody>
          </table>
        </TableCard>
      </template>

      <!-- The account's history, newest period first. -->
      <TableCard v-if="completed.length">
        <template #header>
          <h3>Completed reconciliations</h3>
        </template>
        <table class="standard-table">
          <thead>
            <tr>
              <th>Period</th>
              <th>Agreed</th>
              <th class="text-right">Statement Balance</th>
              <th class="text-right">Cleared Balance</th>
              <th class="text-right">Difference</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in completed"
              :key="row.id"
              class="cursor-pointer hover:bg-primary/8"
              @click="openCompleted(row)"
            >
              <td class="whitespace-nowrap font-medium text-on-surface">
                {{ row.start_date }} to {{ row.end_date }}
              </td>
              <td class="whitespace-nowrap text-muted">
                {{ row.completed_date || "—" }}
              </td>
              <td class="whitespace-nowrap text-right text-on-surface">
                {{ money(row.ending_balance) }}
              </td>
              <td class="whitespace-nowrap text-right text-on-surface">
                {{ money(row.cleared_balance) }}
              </td>
              <td class="whitespace-nowrap text-right text-on-surface">
                {{ money(row.difference) }}
              </td>
              <td class="whitespace-nowrap text-right">
                <span class="material-icons text-[20px] text-muted">
                  chevron_right
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </TableCard>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import bankAccountService from "../../services/bankAccountService";
import reconciliationService from "../../services/reconciliationService";
import DateInput from "../../components/DateInput.vue";
import StatusPill from "../../components/StatusPill.vue";
import TableCard from "../../components/TableCard.vue";
import { apiErrorMessage } from "../../utils/apiErrors";
import { formatMoney } from "../../utils/currencies";
import { PICKER_PAGE_SIZE } from "../../utils/pagination";
import { useLedgerCurrency } from "../../composables/useLedgerCurrency";

const route = useRoute();
const accountId = Number(route.params.id);

//: `StatusPill` takes the palette from its caller; the two states a
//: reconciliation has are its own.
const reconciliationStatusClasses = {
  draft: "bg-primary/10 text-primary",
  completed: "bg-green-100 text-green-800",
};

const loading = ref(true);
const starting = ref(false);
const savingBalance = ref(false);
const completing = ref(false);
const importing = ref(false);
const errorMessage = ref("");

const account = ref(null);
//: The full summary of the reconciliation on screen, draft or completed.
const current = ref(null);
//: The account's completed reconciliations, as the list endpoint returns them.
const completed = ref([]);
const closingBalance = ref("");
const importResult = ref(null);

//: The payload carries amounts already in the ledger's currency but not the
//: currency code itself, so they are formatted in the currency the settings row
//: records rather than in a hardcoded one (Q-09).
const { currency: ledgerCurrency, load: loadCurrency } = useLedgerCurrency();
const money = (amount) => formatMoney(amount, ledgerCurrency.value);

const today = () => new Date().toISOString().slice(0, 10);
const firstOfMonth = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-01`;
};

//: An example of what the import reads: a header row naming the columns, then
//: one row per statement line, with money out written as a negative amount.
const statementExample = `date,description,amount
2026-03-05,Customer payment INV-1,1000.00
2026-03-09,Bank fee,-12.00`;

//: A period usually follows the statement, so the form opens on the month to
//: date; both dates stay editable.
const startForm = ref({
  start_date: firstOfMonth(),
  end_date: today(),
  ending_balance: "",
});

const accountDetails = computed(
  () => current.value?.bank_account || account.value || {},
);
//: A card statement is printed the other way round from a bank's, so the screen
//: words itself for the kind of account it is looking at (M-24).
const isCreditCard = computed(
  () => accountDetails.value.kind === "credit_card",
);
//: What the closing balance means, in this account's own terms. Both kinds are
//: typed as the statement prints them; the API translates (M-24).
const closingBalanceHint = computed(() =>
  isCreditCard.value
    ? "The balance the card statement says is owed, as it prints it."
    : "The balance the statement ends on, not the ledger's.",
);
const isDraft = computed(() => current.value?.status === "draft");
const isBalanced = computed(() => Number(current.value?.difference ?? 0) === 0);
const unmatchedCount = computed(
  () => current.value?.unmatched_statement_lines ?? 0,
);
const canComplete = computed(
  () => isBalanced.value && unmatchedCount.value === 0,
);
const clearedLines = computed(() =>
  (current.value?.lines || []).filter((line) => line.cleared),
);
const clearedCount = computed(() => clearedLines.value.length);

const differenceSentence = computed(() =>
  isBalanced.value
    ? "Cleared — nothing outstanding"
    : `${money(current.value.difference)} still unexplained`,
);

//: Why the period cannot be agreed yet, in the words of the two conditions the
//: API checks before it will complete one.
const completeBlockedReason = computed(() => {
  const reasons = [];
  if (!isBalanced.value) {
    reasons.push(
      `the cleared balance is ${money(current.value.difference)} away from the ` +
        "statement's closing balance",
    );
  }
  if (unmatchedCount.value) {
    const lines = unmatchedCount.value === 1 ? "line has" : "lines have";
    reasons.push(
      `${unmatchedCount.value} statement ${lines} not been matched to the ledger`,
    );
  }
  return reasons.length ? `Cannot complete yet: ${reasons.join(" and ")}.` : "";
});

const lineLabel = (line) =>
  [line.reference, line.memo].filter(Boolean).join(" · ") ||
  line.description ||
  "—";

const isEarlierPeriod = (line) =>
  Boolean(current.value?.start_date) && line.date < current.value.start_date;

const openReconciliation = async (id) => {
  const response = await reconciliationService.getReconciliation(id);
  current.value = response.data;
};

//: The list endpoint answers with the figures but no lines, so it is what tells
//: the screen whether a draft is open and which periods are already agreed.
const fetchReconciliations = async () => {
  const response = await reconciliationService.getReconciliations({
    bank_account_id: accountId,
    per_page: PICKER_PAGE_SIZE,
  });
  const rows = response.data.reconciliations || [];
  completed.value = rows.filter((row) => row.status === "completed");

  const draft = rows.find((row) => row.status === "draft");
  if (draft && !current.value) await openReconciliation(draft.id);
};

const load = async () => {
  loading.value = true;
  errorMessage.value = "";
  try {
    const response = await bankAccountService.getBankAccount(accountId);
    account.value = response.data;
    await fetchReconciliations();
  } catch (error) {
    console.error("Failed to load the bank account:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to load this bank account.",
    );
  } finally {
    loading.value = false;
  }
};

//: The closing balance field follows whichever reconciliation is on screen.
watch(
  current,
  (value) => {
    closingBalance.value = value?.ending_balance ?? "";
  },
  { immediate: true },
);

const startReconciliation = async () => {
  starting.value = true;
  errorMessage.value = "";
  importResult.value = null;

  try {
    const response = await reconciliationService.createReconciliation({
      bank_account_id: accountId,
      start_date: startForm.value.start_date,
      end_date: startForm.value.end_date,
      // A number input hands back a number; money travels as a decimal string so
      // the API never sees a binary float.
      ending_balance: String(startForm.value.ending_balance || "0"),
    });
    current.value = response.data;
  } catch (error) {
    // "Already has an unfinished reconciliation… Complete or delete it first."
    console.error("Failed to start the reconciliation:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to start the reconciliation.",
    );
  } finally {
    starting.value = false;
  }
};

const importStatement = async (event) => {
  const file = event.target.files?.[0];
  if (!file) return;

  importing.value = true;
  errorMessage.value = "";
  importResult.value = null;

  try {
    const response = await reconciliationService.importStatement(
      current.value.id,
      file,
    );
    current.value = response.data;

    const rows = response.data.statement_lines || [];
    const unmatched = response.data.unmatched_statement_lines ?? 0;
    importResult.value = {
      imported: rows.length,
      matched: rows.length - unmatched,
      unmatched,
    };
  } catch (error) {
    console.error("Failed to import the statement:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to import the statement.",
    );
  } finally {
    importing.value = false;
    // Let the same file be picked again after a refusal.
    event.target.value = "";
  }
};

const toggleLine = async (line) => {
  // `v-model` has already flipped the line, so the ids below are the complete
  // set the screen shows — which is exactly what the endpoint replaces.
  const ids = current.value.lines
    .filter((entry) => entry.cleared)
    .map((entry) => entry.journal_entry_line_id);
  const previous = current.value.lines.map((entry) => ({
    id: entry.journal_entry_line_id,
    cleared: entry.cleared,
  }));

  errorMessage.value = "";
  try {
    const response = await reconciliationService.setClearedLines(
      current.value.id,
      ids,
    );
    current.value = response.data;
  } catch (error) {
    // Put the tick box back where the API says it is: the lines on screen are
    // still the ones the reconciliation holds.
    console.error("Failed to save the cleared lines:", error);
    current.value.lines.forEach((entry) => {
      const before = previous.find(
        (item) => item.id === entry.journal_entry_line_id,
      );
      if (before) entry.cleared = before.cleared;
    });
    errorMessage.value = apiErrorMessage(
      error,
      `Failed to save line ${line.journal_entry_line_id} as cleared.`,
    );
  }
};

const saveClosingBalance = async () => {
  savingBalance.value = true;
  errorMessage.value = "";

  try {
    const response = await reconciliationService.updateReconciliation(
      current.value.id,
      { ending_balance: String(closingBalance.value || "0") },
    );
    current.value = response.data;
  } catch (error) {
    console.error("Failed to save the closing balance:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to save the closing balance.",
    );
  } finally {
    savingBalance.value = false;
  }
};

const complete = async () => {
  completing.value = true;
  errorMessage.value = "";

  try {
    const response = await reconciliationService.completeReconciliation(
      current.value.id,
    );
    current.value = response.data;
    await fetchReconciliations();
  } catch (error) {
    console.error("Failed to complete the reconciliation:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to complete the reconciliation.",
    );
  } finally {
    completing.value = false;
  }
};

const deleteDraft = async () => {
  const label = accountDetails.value.name || "this account";
  if (
    !confirm(
      `Delete the draft reconciliation for ${label} ` +
        `(${current.value.start_date} to ${current.value.end_date})? ` +
        "The ledger lines it cleared are released.",
    )
  ) {
    return;
  }

  errorMessage.value = "";
  try {
    await reconciliationService.deleteReconciliation(current.value.id);
    current.value = null;
    importResult.value = null;
    await fetchReconciliations();
  } catch (error) {
    console.error("Failed to delete the draft:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to delete the draft reconciliation.",
    );
  }
};

const openCompleted = async (row) => {
  errorMessage.value = "";
  try {
    await openReconciliation(row.id);
  } catch (error) {
    console.error("Failed to load the reconciliation:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to load that reconciliation.",
    );
  }
};

onMounted(() => {
  loadCurrency();
  load();
});
</script>
