<template>
  <!--
    The nested line editor shared by the quote, purchase order and recurring
    template forms.

    Every priced document is written the same way — an item, a description, an
    account, a quantity, a unit amount and the taxes that apply — so the table
    lives here once instead of being copied into three forms that would drift
    apart. A purchase order's line calls its amount `unit_cost`, which is why the
    field name and its column label are props.
  -->
  <div class="card p-0 overflow-hidden">
    <div class="px-6 py-4 border-b border-divider">
      <h3 class="text-lg font-bold text-on-surface">{{ heading }}</h3>
    </div>

    <!-- The table is wider than a phone; it scrolls on its own so the card's
         rounded corners do not clip the last column. -->
    <div class="table-scroll">
      <table class="standard-table">
        <thead>
          <tr>
            <th class="w-48">Product/Service</th>
            <th>Description</th>
            <th>Account</th>
            <th class="w-24">Qty</th>
            <th class="w-32">{{ unitLabel }}</th>
            <th class="w-48">Taxes</th>
            <th class="text-right w-32">Total</th>
            <th class="w-16"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(line, index) in lines" :key="index">
            <td class="p-2">
              <select
                v-model="line.item_id"
                class="form-select rounded-[10px]"
                @change="applyItemDefaults(line)"
              >
                <option :value="null">-- Select --</option>
                <option v-for="item in items" :key="item.id" :value="item.id">
                  {{ item.name }}
                </option>
              </select>
            </td>
            <td class="p-2">
              <input
                v-model="line.description"
                type="text"
                required
                class="form-input rounded-[10px]"
              />
            </td>
            <td class="p-2">
              <select
                v-model="line.account_id"
                required
                class="form-select rounded-[10px]"
              >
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
                v-model.number="line.quantity"
                type="number"
                step="0.01"
                min="0.01"
                required
                class="form-input rounded-[10px]"
              />
            </td>
            <td class="p-2">
              <input
                v-model.number="line[unitAmountField]"
                type="number"
                step="0.01"
                min="0"
                required
                class="form-input rounded-[10px]"
              />
            </td>
            <td class="p-2">
              <div class="flex flex-wrap gap-x-3 gap-y-1">
                <label
                  v-for="tax in taxes"
                  :key="tax.id"
                  class="inline-flex items-center text-xs cursor-pointer hover:bg-primary/8 p-1 rounded"
                >
                  <input
                    v-model="line.tax_ids"
                    type="checkbox"
                    :value="tax.id"
                    class="w-3 h-3 rounded text-primary focus:ring-primary mr-1"
                  />
                  {{ tax.name }}
                </label>
              </div>
              <div v-if="taxes.length === 0" class="text-xs text-muted italic">
                No taxes defined
              </div>
            </td>
            <td class="px-6 py-2 text-right font-bold text-on-surface">
              {{ formatMoney(lineAmount(line), currency) }}
            </td>
            <td class="p-2 text-center">
              <button
                type="button"
                class="p-2 hover:bg-primary/8 rounded-full text-error"
                :disabled="lines.length === 1"
                title="Remove"
                @click="emit('remove', index)"
              >
                <span class="material-icons">delete</span>
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="p-6 border-t border-divider">
      <button
        type="button"
        class="h-[40px] px-4 rounded-full text-sm text-primary font-bold hover:bg-primary/8 flex items-center gap-1"
        @click="emit('add')"
      >
        <span class="material-icons text-[18px]">add</span>
        Add Line Item
      </button>
    </div>
  </div>
</template>

<script setup>
import { formatMoney } from "../utils/currencies";
import { DEFAULT_UNIT_AMOUNT_FIELD, lineTotal } from "../utils/documentTotals";

const props = defineProps({
  //: The lines of the document being written. They are the parent's own reactive
  //: objects: a field is edited in place, while adding and removing a row is the
  //: parent's decision (it owns the array), which is why those are events.
  lines: { type: Array, required: true },
  accounts: { type: Array, default: () => [] },
  taxes: { type: Array, default: () => [] },
  items: { type: Array, default: () => [] },
  //: The currency the amounts are entered in, used for the line total.
  currency: { type: String, default: "" },
  //: `unit_price` on a quote or a template, `unit_cost` on a purchase order.
  unitAmountField: { type: String, default: DEFAULT_UNIT_AMOUNT_FIELD },
  unitLabel: { type: String, default: "Price" },
  heading: { type: String, default: "Lines" },
  //: Which account an item defaults to: income on a sale, expense on a purchase.
  itemAccountField: { type: String, default: "income_account_id" },
});

const emit = defineEmits(["add", "remove"]);

const lineAmount = (line) =>
  lineTotal(line, {
    currency: props.currency,
    unitAmountField: props.unitAmountField,
  });

/**
 * Fill the blanks of a line from the item that was picked.
 *
 * The item's own price and taxes are what the line is normally worth, so they are
 * copied in; its account is only a default, and the line keeps whatever the user
 * chose when the item names none.
 */
const applyItemDefaults = (line) => {
  if (!line.item_id) return;
  const item = props.items.find((entry) => entry.id === line.item_id);
  if (!item) return;

  line.description = item.description || item.name;
  // The item's price is copied into the line's amount field, not computed from
  // it: the field holds a number for the input to edit, and the line's total is
  // rounded in the document's currency when it is worked out (Q-08).
  // eslint-disable-next-line no-restricted-syntax
  line[props.unitAmountField] = Number(item.price) || 0;
  if (item[props.itemAccountField]) {
    line.account_id = item[props.itemAccountField];
  }
  // Resynced rather than merged, so the taxes of a previously chosen item do not
  // linger on the line.
  line.tax_ids = (item.sales_taxes || []).map((tax) => tax.id);
};
</script>
