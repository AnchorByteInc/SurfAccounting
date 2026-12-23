<template>
  <div class="space-y-6">
    <Teleport to="#navbar-actions">
      <NavbarActions :actions="navActions" />
    </Teleport>

    <!-- Table -->
    <TableCard>
      <table class="standard-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Rate</th>
            <th>Description</th>
            <th>Status</th>
            <th class="text-right"></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="tax in taxes"
            :key="tax.id"
            @click="editTax(tax.id)"
            class="cursor-pointer hover:bg-primary/8"
          >
            <td class="whitespace-nowrap font-medium text-on-surface">
              {{ tax.name }}
            </td>
            <td class="whitespace-nowrap text-muted">
              {{ rateToPercent(tax.rate) }}%
            </td>
            <td class="text-muted truncate max-w-xs">
              {{ tax.description || "-" }}
            </td>
            <td class="whitespace-nowrap">
              <span
                class="px-2 py-1 rounded-full text-xs font-bold"
                :class="
                  tax.is_active
                    ? 'bg-success/20 text-success'
                    : 'bg-error/20 text-error'
                "
              >
                {{ tax.is_active ? "Active" : "Inactive" }}
              </span>
            </td>
            <td class="whitespace-nowrap text-right">
              <div class="flex justify-end gap-2">
                <button
                  @click.stop="confirmDelete(tax)"
                  class="p-2 hover:bg-primary/8 rounded-full text-error"
                  title="Delete"
                >
                  <span class="material-icons text-[20px]">delete</span>
                </button>
              </div>
            </td>
          </tr>
          <tr v-if="taxes.length === 0">
            <td colspan="5" class="px-6 py-10 text-center text-muted">
              No taxes defined.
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
  </div>
</template>

<script setup>
import { ref, onMounted } from "vue";
import { useRouter } from "vue-router";
import taxService from "../../services/taxService";
import NavbarActions from "../../components/NavbarActions.vue";
import TableCard from "../../components/TableCard.vue";
import TablePagination from "../../components/TablePagination.vue";
import { rateToPercent } from "../../utils/money";

const router = useRouter();

const navActions = [
  {
    key: "add-tax",
    label: "Add Tax",
    icon: "add",
    to: "/settings/taxes/new",
  },
];

const taxes = ref([]);
const currentPage = ref(1);
const totalPages = ref(1);

const fetchTaxes = async () => {
  try {
    const response = await taxService.getTaxes({
      page: currentPage.value,
      per_page: 10,
    });
    taxes.value = response.data.taxes;
    totalPages.value = response.data.pages;
    currentPage.value = response.data.current_page;
  } catch (error) {
    console.error("Failed to fetch taxes:", error);
  }
};

const changePage = (page) => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  fetchTaxes();
};

const editTax = (id) => {
  router.push(`/settings/taxes/${id}/edit`);
};

const confirmDelete = async (tax) => {
  if (confirm(`Are you sure you want to delete tax "${tax.name}"?`)) {
    try {
      await taxService.deleteTax(tax.id);
      fetchTaxes();
    } catch (error) {
      console.error("Failed to delete tax:", error);
      alert("Failed to delete tax. It may be in use.");
    }
  }
};

onMounted(() => {
  fetchTaxes();
});
</script>
