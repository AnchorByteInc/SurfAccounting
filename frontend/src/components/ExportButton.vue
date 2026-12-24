<template>
  <!--
    The list-or-report export.

    It is a button rather than an entry in a view's `navActions`, because an
    export is the one action that has to know it is still running: a second click
    while the file is being built would start a second download of the same
    figures. `request` is the screen's own service function, so the file is the
    list the screen is filtered to.
  -->
  <button
    type="button"
    :class="classes"
    :disabled="unavailable"
    :title="label"
    :aria-label="label"
    :aria-busy="busy ? 'true' : undefined"
    @click="run"
  >
    <span class="material-icons animate-spin" v-if="busy" :class="iconClass"
      >sync</span
    >
    <span v-else class="material-icons" :class="iconClass">download</span>
    <span v-if="showLabel" class="max-w-[9rem] truncate text-sm font-medium">{{
      label
    }}</span>
  </button>
</template>

<script setup>
import { computed, ref } from "vue";
import { blobErrorMessage } from "../utils/apiErrors";
import { downloadCsv } from "../utils/export";

const props = defineProps({
  /**
   * The screen's own list or report getter, called as `(params, config)`. The
   * export adds `format: "csv"` to `params` and asks for a blob.
   */
  request: { type: Function, required: true },
  /** The filters on screen, without `page`/`per_page`: a file is the list. */
  params: { type: Object, default: () => ({}) },
  /** Used only when the API's `Content-Disposition` names nothing. */
  filename: { type: String, default: "export.csv" },
  label: { type: String, default: "Export CSV" },
  /**
   * Draw the label beside the icon. The action bar has room for icons only, so a
   * caller that puts this button in a card header turns the label on.
   */
  showLabel: { type: Boolean, default: false },
  /**
   * Unavailable, for a screen whose report needs a choice — an account, a party —
   * before there is anything to export. A disabled button is left out of the
   * action bar's menu, which is where a greyed icon would otherwise end up.
   */
  disabled: { type: Boolean, default: false },
  iconClass: { type: String, default: "text-[20px]" },
});

const busy = ref(false);
const unavailable = computed(() => busy.value || props.disabled);

// The same pill as the actions beside it, so the bar reads as one row of buttons.
const classes = computed(() => [
  "flex items-center justify-center gap-2 h-[40px] rounded-full transition-colors min-w-0 text-primary hover:bg-primary/8",
  props.showLabel ? "px-4" : "w-[40px]",
  unavailable.value ? "opacity-50 pointer-events-none" : "",
]);

const run = async () => {
  if (unavailable.value) return;
  busy.value = true;
  try {
    await downloadCsv(props.request, props.params, props.filename);
  } catch (error) {
    // A failed download arrives as a Blob too, so its message has to be read back
    // out of the body. There is nowhere in an action bar for a banner, and the
    // sentence is one line: it is shown the way the other download failures on
    // these screens are.
    console.error("Failed to export the list:", error);
    alert(await blobErrorMessage(error, "The export could not be downloaded."));
  } finally {
    busy.value = false;
  }
};
</script>
