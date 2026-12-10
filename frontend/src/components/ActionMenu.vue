<template>
  <div class="inline-flex">
    <button
      ref="trigger"
      type="button"
      @click.stop="toggle"
      :class="triggerClass"
      :title="title"
      aria-haspopup="menu"
      :aria-expanded="isOpen"
      :aria-label="title"
    >
      <span class="material-icons" :class="iconClass">{{ icon }}</span>
    </button>

    <!--
      The menu is teleported to the body: cards use `overflow-hidden` to clip
      their rounded corners, which would cut an in-flow dropdown off. It is
      positioned `fixed` against the trigger instead, and re-anchored whenever
      the viewport is resized.
    -->
    <Teleport to="body">
      <div
        v-if="isOpen"
        class="fixed z-[1000] w-44 max-h-[70vh] overflow-y-auto bg-white rounded-[14px] shadow-lg border border-gray-100 py-1"
        :style="menuStyle"
        role="menu"
        @click.stop
      >
        <template v-for="(item, index) in items" :key="index">
          <RouterLink
            v-if="item.to"
            :to="item.to"
            role="menuitem"
            class="w-full text-left px-4 py-2 text-sm text-gray-700 hover:bg-primary/5 flex items-center gap-2"
            @click="close"
          >
            <span class="material-icons text-[18px]">{{ item.icon }}</span>
            <span>{{ item.label }}</span>
          </RouterLink>
          <button
            v-else
            type="button"
            role="menuitem"
            class="w-full text-left px-4 py-2 text-sm hover:bg-primary/5 flex items-center gap-2"
            :class="item.tone === 'error' ? 'text-error' : 'text-gray-700'"
            @click="run(item)"
          >
            <span class="material-icons text-[18px]">{{ item.icon }}</span>
            <span>{{ item.label }}</span>
          </button>
        </template>
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { onBeforeUnmount, ref } from "vue";
import { RouterLink } from "vue-router";

defineProps({
  // Each item is either a link (`to`) or an action (`onClick`), plus a
  // material icon name, a label and an optional tone ("error" for destructive
  // entries).
  items: { type: Array, default: () => [] },
  title: { type: String, default: "More Actions" },
  icon: { type: String, default: "more_vert" },
  // Styling of the trigger and its icon, so callers can match their context
  // (a dense table row, a floating nav pill, ...).
  triggerClass: {
    type: String,
    default: "p-2 hover:bg-primary/8 rounded-full",
  },
  iconClass: { type: String, default: "text-[20px]" },
});

const MENU_WIDTH = 176; // matches w-44
const VIEWPORT_MARGIN = 8;

const trigger = ref(null);
const isOpen = ref(false);
const menuStyle = ref({});

const close = () => {
  if (!isOpen.value) return;
  isOpen.value = false;
  document.removeEventListener("click", close);
  document.removeEventListener("keydown", onKeydown);
  window.removeEventListener("scroll", close, true);
  window.removeEventListener("resize", positionMenu);
};

const positionMenu = () => {
  if (!trigger.value) return;
  const rect = trigger.value.getBoundingClientRect();
  // Right-align the menu with the trigger, but keep it inside the viewport.
  const maxLeft = window.innerWidth - MENU_WIDTH - VIEWPORT_MARGIN;
  menuStyle.value = {
    top: `${rect.bottom + 4}px`,
    left: `${Math.max(VIEWPORT_MARGIN, Math.min(rect.right - MENU_WIDTH, maxLeft))}px`,
  };
};

const onKeydown = (event) => {
  if (event.key === "Escape") close();
};

const open = () => {
  isOpen.value = true;
  positionMenu();
  document.addEventListener("click", close);
  document.addEventListener("keydown", onKeydown);
  // Closing on scroll is simpler (and safer) than re-anchoring to a moving row.
  window.addEventListener("scroll", close, true);
  window.addEventListener("resize", positionMenu);
};

const toggle = () => (isOpen.value ? close() : open());

const run = (item) => {
  close();
  item.onClick?.();
};

onBeforeUnmount(close);
</script>
