<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- What the last reminder said — including that it was recorded but not
         e-mailed — and what a run did. -->
    <p v-if="message" class="card text-sm font-bold text-primary" role="status">
      {{ message }}
    </p>

    <p v-if="errorMessage" class="card text-error text-sm" role="alert">
      {{ errorMessage }}
    </p>

    <p v-if="loading" class="card text-sm text-muted">
      Loading the overdue invoices…
    </p>

    <!-- Table -->
    <TableCard v-else-if="invoices.length">
      <table class="standard-table">
        <thead>
          <tr>
            <th>Invoice</th>
            <th>Customer</th>
            <th>Due</th>
            <th class="text-right">Days Overdue</th>
            <th class="text-right">Balance</th>
            <th class="text-right">Reminders</th>
            <th>Last Reminder</th>
            <th>Next Step</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in invoices"
            :key="row.invoice_id"
            class="cursor-pointer hover:bg-primary/8"
            :class="{ 'bg-primary/8': row.invoice_id === selectedId }"
            @click="select(row)"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ row.invoice_number }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ row.customer_name }}
            </td>
            <td class="whitespace-nowrap text-muted">{{ row.due_date }}</td>
            <td class="whitespace-nowrap text-right font-bold text-error">
              {{ daysOverdueLabel(row) }}
            </td>
            <td class="whitespace-nowrap font-bold text-right text-on-surface">
              {{ formatMoney(row.balance, row.currency) }}
            </td>
            <td class="whitespace-nowrap text-right text-muted">
              {{ remindersSent(row) }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ row.last_sent_date || "—" }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ nextStepLabel(row) }}
              <!-- Why no letter may go out today, in the API's own words: too
                   soon after the last one, or nothing outstanding. -->
              <div v-if="refusalReason(row)" class="text-xs">
                {{ refusalReason(row) }}
              </div>
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <RowActionsMenu :items="rowActions(row)" />
              </div>
            </td>
          </tr>
        </tbody>
      </table>

      <template #footer>
        <TablePagination
          :current-page="currentPage"
          :total-pages="totalPages"
          @change="changePage"
        />
      </template>
    </TableCard>

    <!--
      Nothing overdue is good news, so the card says what the screen is for rather
      than showing an empty table.
    -->
    <EmptyStateCard v-else title="Nothing is overdue">
      <p>
        This screen chases invoices nobody has paid. An invoice appears here
        once it is posted, still owes something and its due date has passed —
        "overdue" is worked out from today's date rather than stored as a
        status.
      </p>
      <p>
        Each reminder is recorded against the invoice, so "we chased this three
        times" is a fact rather than somebody's memory. A letter is never a
        ledger entry: the receivable is unchanged by asking for the money.
      </p>
    </EmptyStateCard>

    <!--
      The reminder history of the invoice that was selected: every letter, what it
      asked for, where it went and whether it was delivered.
    -->
    <div v-if="selected" class="card space-y-4">
      <div class="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h3>Reminder history — {{ selected.invoice_number }}</h3>
          <p class="text-sm text-muted">
            {{ selected.customer_name }} · due {{ selected.due_date }} ·
            {{ daysOverdueLabel(selected) }} overdue ·
            {{ formatMoney(selected.balance, selected.currency) }} outstanding
          </p>
        </div>
        <div class="flex flex-wrap gap-2">
          <RouterLink
            :to="`/invoices/${selected.invoice_id}/edit`"
            class="btn-secondary py-2 px-4 text-sm"
          >
            Open invoice
          </RouterLink>
          <button
            v-if="selected.can_send"
            type="button"
            class="btn-primary py-2 px-4 text-sm"
            @click="openReminder(selected)"
          >
            Send reminder
          </button>
        </div>
      </div>

      <p v-if="refusalReason(selected)" class="text-sm text-muted">
        {{ refusalReason(selected) }}
      </p>

      <ul v-if="selected.letters.length" class="space-y-3">
        <li
          v-for="letter in selected.letters"
          :key="letter.level"
          class="rounded-[10px] bg-background p-4 space-y-2"
        >
          <div class="flex flex-wrap items-baseline justify-between gap-2">
            <span class="font-bold text-on-surface">
              {{ reminderLabel(letter.level) }} · {{ letter.sent_date }}
            </span>
            <span class="flex items-center gap-2 text-xs text-muted">
              <span class="chip">
                {{ formatMoney(letter.amount, selected.currency) }}
              </span>
              <!-- A letter the mail provider refused is still on record, and
                   saying so is the honest reading of the history. -->
              <span
                class="badge"
                :class="
                  letter.delivered
                    ? 'bg-green-100 text-green-800'
                    : 'bg-amber-100 text-amber-800'
                "
              >
                {{ letter.delivered ? "E-mailed" : "Not delivered" }}
              </span>
            </span>
          </div>
          <p class="text-xs text-muted">
            To {{ letter.recipient || "no address on file" }}
          </p>
          <p class="whitespace-pre-line text-sm">{{ letter.message }}</p>
        </li>
      </ul>
      <p v-else class="text-sm text-muted">
        No reminder has been sent for this invoice yet.
      </p>
    </div>

    <SendReminderModal
      :is-open="reminderTarget !== null"
      :row="reminderTarget"
      @close="reminderTarget = null"
      @sent="onReminderSent"
    />

    <!--
      Sending every due reminder asks twice: a dry run lists the letters a run
      would send, and only a confirmation sends them.
    -->
    <DryRunConfirmModal
      :is-open="runModal.open"
      title="Send all due reminders"
      intro="This is what a run would send today. Nothing has been sent yet."
      items-heading="Will be reminded"
      confirm-label="Send these reminders"
      busy-label="Sending..."
      :items="runModal.items"
      :skipped="runModal.skipped"
      :busy="runModal.busy"
      :error="runModal.error"
      empty-message="No invoice can be reminded today, so there is nothing to send."
      @close="closeRunModal"
      @confirm="confirmRun"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { RouterLink } from "vue-router";
import dunningService from "../../services/dunningService";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import EmptyStateCard from "../../components/EmptyStateCard.vue";
import SendReminderModal from "../../components/SendReminderModal.vue";
import DryRunConfirmModal from "../../components/DryRunConfirmModal.vue";
import { apiErrorMessage } from "../../utils/apiErrors";
import { formatMoney } from "../../utils/currencies";
import {
  daysOverdueLabel,
  nextStepLabel,
  refusalReason,
  reminderLabel,
  remindersSent,
} from "../../utils/dunning";

const invoices = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const loading = ref(true);
const errorMessage = ref("");
const message = ref("");
//: The invoice whose history is open, and the one a reminder is being written for.
const selectedId = ref(null);
const reminderTarget = ref(null);

const selected = computed(
  () =>
    invoices.value.find((row) => row.invoice_id === selectedId.value) || null,
);

// The bulk run's dialog: what the dry run reported, and the run itself once it is
// confirmed.
const runModal = reactive({
  open: false,
  items: [],
  skipped: [],
  busy: false,
  error: "",
});

const navActions = computed(() => [
  {
    key: "send-due-reminders",
    label: "Send all due reminders",
    icon: "campaign",
    primary: true,
    disabled: runModal.busy,
    onClick: openRun,
  },
]);

const fetchDunning = async () => {
  loading.value = true;
  try {
    const response = await dunningService.getDunning({
      page: currentPage.value,
      per_page: 10,
    });
    invoices.value = response.data.invoices;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
    errorMessage.value = "";
  } catch (error) {
    console.error("Failed to fetch the dunning list:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to load the overdue invoices.",
    );
  } finally {
    loading.value = false;
  }
};

// A row is selected to read its history; the invoice itself is opened from the
// link in the row menu or in the panel.
const select = (row) => {
  selectedId.value = row.invoice_id;
};

const rowActions = (row) => {
  const actions = [
    {
      label: "Open invoice",
      icon: "open_in_new",
      to: `/invoices/${row.invoice_id}/edit`,
    },
  ];

  if (row.can_send) {
    actions.push({
      label: "Send reminder",
      icon: "campaign",
      onClick: () => openReminder(row),
    });
  }

  return actions;
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchDunning();
};

// ---- One reminder --------------------------------------------------------

const openReminder = (row) => {
  message.value = "";
  reminderTarget.value = row;
};

/**
 * Take what the API answered about a reminder.
 *
 * Its sentence says whether the letter was e-mailed or only recorded, which is the
 * difference the sender needs to know. The row is replaced with the state the
 * answer carries, and the list is reloaded because a letter changes whether the
 * invoice can be reminded again.
 */
const onReminderSent = (result) => {
  message.value = result?.message || "The reminder was recorded.";
  const updated = result?.invoice;
  if (updated) {
    const index = invoices.value.findIndex(
      (row) => row.invoice_id === updated.invoice_id,
    );
    if (index !== -1) invoices.value.splice(index, 1, updated);
    selectedId.value = updated.invoice_id;
  }
  fetchDunning();
};

// ---- The bulk run --------------------------------------------------------

const closeRunModal = () => {
  runModal.open = false;
  runModal.items = [];
  runModal.skipped = [];
  runModal.error = "";
};

/**
 * The currency an invoice's amount is in.
 *
 * The run report carries amounts but no currency — every figure in it is in the
 * ledger's currency — so it is read from the row the list already holds rather
 * than assumed. A row that is not on this page falls back to the first one, which
 * is the same ledger.
 */
const currencyFor = (invoiceId) =>
  invoices.value.find((row) => row.invoice_id === invoiceId)?.currency ||
  invoices.value[0]?.currency ||
  "";

/**
 * Ask what a run would send, and show it before sending anything.
 *
 * The dry run writes nothing and sends nothing, so the list is exactly what the
 * real run will do — at which level, to whom and for how much.
 */
const openRun = async () => {
  message.value = "";
  errorMessage.value = "";
  runModal.items = [];
  runModal.skipped = [];
  runModal.error = "";
  runModal.busy = true;

  try {
    const response = await dunningService.runReminders({ dryRun: true });
    runModal.items = (response.data.sent || []).map((entry, index) => ({
      key: `${entry.invoice_id}-${index}`,
      label: `${entry.invoice_number} · ${reminderLabel(entry.level)}`,
      detail: `${formatMoney(entry.amount, currencyFor(entry.invoice_id))} · ${entry.recipient || "no address on file"}`,
    }));
    runModal.skipped = (response.data.skipped || []).map((entry, index) => ({
      key: `${entry.invoice_id}-${index}`,
      label: entry.invoice_number,
      reason: entry.reason,
    }));
    runModal.open = true;
  } catch (error) {
    console.error("Failed to check which reminders are due:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to check which reminders are due.",
    );
  } finally {
    runModal.busy = false;
  }
};

const confirmRun = async () => {
  if (runModal.busy) return;

  runModal.busy = true;
  runModal.error = "";
  try {
    const response = await dunningService.runReminders({});
    const sent = response.data.sent || [];
    const skipped = response.data.skipped || [];
    message.value = sent.length
      ? `Sent ${sent.length} reminder${sent.length === 1 ? "" : "s"}${skipped.length ? `, and skipped ${skipped.length}` : ""}.`
      : "No reminder could be sent.";
    closeRunModal();
    fetchDunning();
  } catch (error) {
    console.error("Failed to send the reminders:", error);
    runModal.error = apiErrorMessage(error, "Failed to send the reminders.");
  } finally {
    runModal.busy = false;
  }
};

onMounted(fetchDunning);
</script>
