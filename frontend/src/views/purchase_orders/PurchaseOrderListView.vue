<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- What the last lifecycle step said: the bill a converted order became, or
         why a step was refused. -->
    <p
      v-if="statusMessage"
      class="card text-sm font-bold text-primary"
      role="status"
    >
      {{ statusMessage }}
    </p>

    <p v-if="errorMessage" class="card text-error text-sm" role="alert">
      {{ errorMessage }}
    </p>

    <!-- Filters -->
    <div class="card grid grid-cols-1 md:grid-cols-2 gap-6">
      <div class="mb-0">
        <label class="form-label">Search</label>
        <input
          v-model="filters.q"
          type="search"
          placeholder="Order number or vendor"
          class="form-input"
          @input="handleFilter"
        />
      </div>
      <div class="mb-0">
        <label class="form-label">Status</label>
        <select
          v-model="filters.status"
          class="form-select"
          @change="handleFilter"
        >
          <option
            v-for="option in statusOptions"
            :key="option.value"
            :value="option.value"
          >
            {{ option.label }}
          </option>
        </select>
      </div>
    </div>

    <p v-if="loading" class="card text-sm text-muted">
      Loading purchase orders…
    </p>

    <!-- Table -->
    <TableCard v-else-if="purchaseOrders.length">
      <table class="standard-table">
        <thead>
          <tr>
            <th>Number</th>
            <th>Vendor</th>
            <th>Ordered</th>
            <th>Expected</th>
            <th class="text-right">Total</th>
            <th>Status</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="order in purchaseOrders"
            :key="order.id"
            class="cursor-pointer hover:bg-primary/8"
            @click="editOrder(order.id)"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ order.order_number }}
              <!-- A converted order is finished as an order: the bill it became is
                   the document with anything left to do. -->
              <RouterLink
                v-if="order.bill_id"
                :to="`/bills/${order.bill_id}/edit`"
                class="block text-xs font-normal text-primary hover:opacity-80"
                @click.stop
              >
                {{ order.bill_number }}
              </RouterLink>
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ order.vendor ? order.vendor.name : "N/A" }}
            </td>
            <td class="whitespace-nowrap text-muted">{{ order.order_date }}</td>
            <td class="whitespace-nowrap text-muted">
              <!-- An order with no promised delivery date says so rather than
                   inventing one. -->
              {{ order.expected_date || "Not promised" }}
            </td>
            <td class="whitespace-nowrap font-bold text-right text-on-surface">
              {{ formatMoney(order.total, order.base_currency) }}
              <div
                v-if="order.currency && order.currency !== order.base_currency"
                class="text-xs font-normal text-muted"
              >
                {{ formatMoney(order.currency_total, order.currency) }}
              </div>
            </td>
            <td class="whitespace-nowrap">
              <StatusPill
                :status="order.status"
                :status-classes="purchaseOrderStatusClasses"
              />
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <RowActionsMenu :items="rowActions(order)" />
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

    <EmptyStateCard
      v-else
      title="No purchase orders yet"
      action-to="/purchase-orders/new"
      action-label="Place a purchase order"
    >
      <p>
        A purchase order is what you ask a vendor to supply: the lines, the
        agreed costs and when you expect delivery. It posts nothing to the
        ledger — the money is spent when the bill arrives — so what it buys is a
        record of what was ordered and agreed. Once the goods or services
        arrive, the order becomes a draft bill with one click, and that bill is
        posted through the ordinary bill lifecycle.
      </p>
    </EmptyStateCard>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { RouterLink, useRouter } from "vue-router";
import purchaseOrderService from "../../services/purchaseOrderService";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import StatusPill from "../../components/StatusPill.vue";
import RowActionsMenu from "../../components/RowActionsMenu.vue";
import EmptyStateCard from "../../components/EmptyStateCard.vue";
import { purchaseOrderStatusClasses } from "../../utils/statusStyles";
import {
  ACTIVE_STATUS_FILTER,
  closedStatuses,
  purchaseOrderStatuses,
  resolveStatusFilter,
  statusFilterOptions,
} from "../../utils/statusFilters";
import { apiErrorMessage, blobErrorMessage } from "../../utils/apiErrors";
import { formatMoney } from "../../utils/currencies";
import { filenameFromDisposition, saveBlob } from "../../utils/download";
import {
  PURCHASE_ORDER,
  availableActions,
  availableConversion,
  isEditable,
} from "../../utils/documentLifecycle";
import { exportCsvAction } from "../../utils/navActions";
import { useCsvExport } from "../../composables/useCsvExport";

const router = useRouter();

const purchaseOrders = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);
const loading = ref(true);
const errorMessage = ref("");
const statusMessage = ref("");

// "Active" means an order still in play: a draft nobody has sent, one the vendor
// holds, and one that has arrived but has not been billed yet.
const statusOptions = statusFilterOptions(purchaseOrderStatuses);

const filters = reactive({
  q: "",
  status: ACTIVE_STATUS_FILTER,
});

// The request each lifecycle step makes. The rules about *when* a step is offered
// live in `utils/documentLifecycle.js`, which the order form reads too.
const transitions = {
  send: purchaseOrderService.sendPurchaseOrder,
  receive: purchaseOrderService.receivePurchaseOrder,
  cancel: purchaseOrderService.cancelPurchaseOrder,
};

//: What the list and its export both ask for: the search and the status group,
//: resolved into the statuses the API matches.
const queryParams = () => ({
  q: filters.q,
  status: resolveStatusFilter(
    filters.status,
    purchaseOrderStatuses,
    closedStatuses.purchase_order,
  ),
});

// The export is an entry in the bar's "more" menu, and it asks for the same
// filters the list is showing, read when it is pressed.
const { busy: exportBusy, exportCsv } = useCsvExport({
  request: purchaseOrderService.getPurchaseOrders,
  params: queryParams,
  filename: "purchase_orders.csv",
});

const navActions = computed(() => [
  {
    key: "new-purchase-order",
    label: "New Purchase Order",
    icon: "add",
    primary: true,
    to: "/purchase-orders/new",
  },
  exportCsvAction({ onClick: exportCsv, disabled: exportBusy.value }),
]);

const fetchPurchaseOrders = async () => {
  loading.value = true;
  try {
    const response = await purchaseOrderService.getPurchaseOrders({
      page: currentPage.value,
      per_page: 10,
      ...queryParams(),
    });
    purchaseOrders.value = response.data.purchase_orders;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
    errorMessage.value = "";
  } catch (error) {
    console.error("Failed to fetch purchase orders:", error);
    errorMessage.value = apiErrorMessage(
      error,
      "Failed to load the purchase orders.",
    );
  } finally {
    loading.value = false;
  }
};

// Row actions live behind the row's "more" menu; the row itself opens the order.
// Only a draft can be edited or deleted — once it has been sent it is the record
// of what the vendor was asked to supply.
const rowActions = (order) => {
  const actions = [
    {
      label: "Download PDF",
      icon: "picture_as_pdf",
      onClick: () => downloadPdf(order),
    },
    { label: "Print", icon: "print", to: `/purchase-orders/${order.id}/print` },
  ];

  if (isEditable(PURCHASE_ORDER, order)) {
    actions.push({
      label: "Edit",
      icon: "edit",
      to: `/purchase-orders/${order.id}/edit`,
    });
  }

  availableActions(PURCHASE_ORDER, order).forEach((action) => {
    actions.push({
      label: action.label,
      icon: action.icon,
      tone: action.tone,
      onClick: () => runAction(order, action),
    });
  });

  const conversion = availableConversion(PURCHASE_ORDER, order);
  if (conversion) {
    actions.push({
      label: conversion.label,
      icon: conversion.icon,
      onClick: () => convert(order),
    });
  }

  if (isEditable(PURCHASE_ORDER, order)) {
    actions.push({
      label: "Delete",
      icon: "delete",
      tone: "error",
      onClick: () => confirmDelete(order),
    });
  }

  return actions;
};

const editOrder = (id) => router.push(`/purchase-orders/${id}/edit`);

const handleFilter = () => {
  currentPage.value = 1;
  fetchPurchaseOrders();
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchPurchaseOrders();
};

// ---- Lifecycle -----------------------------------------------------------

const runAction = async (order, action) => {
  if (!confirm(action.confirm(order))) return;

  statusMessage.value = "";
  try {
    await transitions[action.key](order.id);
    fetchPurchaseOrders();
  } catch (error) {
    // A step the API refuses says why in its own words, and that sentence is the
    // one worth showing.
    console.error(`Failed to ${action.key} purchase order:`, error);
    alert(
      apiErrorMessage(error, `Failed to ${action.key} the purchase order.`),
    );
  }
};

const convert = async (order) => {
  const conversion = availableConversion(PURCHASE_ORDER, order);
  if (!conversion) return;
  if (!confirm(conversion.confirm(order))) return;

  statusMessage.value = "";
  try {
    const response = await purchaseOrderService.convertPurchaseOrder(order.id);
    const bill = response.data[conversion.documentKey];
    // The bill is where the work continues, so the list says what the order became
    // and opens it.
    statusMessage.value = `Purchase order ${order.order_number} was converted into bill ${bill.bill_number}.`;
    router.push(conversion.editPath(bill));
  } catch (error) {
    console.error("Failed to convert purchase order:", error);
    alert(apiErrorMessage(error, "Failed to convert the purchase order."));
  }
};

const confirmDelete = async (order) => {
  if (
    !confirm(
      `Are you sure you want to delete purchase order "${order.order_number}"? Only a draft can be deleted; an order that was sent is cancelled instead.`,
    )
  )
    return;

  try {
    await purchaseOrderService.deletePurchaseOrder(order.id);
    fetchPurchaseOrders();
  } catch (error) {
    console.error("Failed to delete purchase order:", error);
    alert(apiErrorMessage(error, "Failed to delete the purchase order."));
  }
};

// ---- Download ------------------------------------------------------------

const downloadPdf = async (order) => {
  try {
    const response = await purchaseOrderService.getPurchaseOrderPdf(order.id);
    saveBlob(
      response.data,
      filenameFromDisposition(response.headers?.["content-disposition"]) ||
        `${order.order_number}.pdf`,
    );
  } catch (error) {
    console.error("Failed to download purchase order:", error);
    alert(
      await blobErrorMessage(
        error,
        "The purchase order could not be downloaded.",
      ),
    );
  }
};

onMounted(fetchPurchaseOrders);
</script>
