<template>
  <fieldset class="form-group">
    <legend class="form-label">Modules this account may change</legend>

    <p class="text-xs text-muted mb-3">
      Everybody signed in reads the whole ledger — that is what one company's
      bookkeeping means. These decide who may <em>change</em> each area.
    </p>

    <label
      class="flex items-start gap-3 rounded-[14px] bg-primary/5 px-3 py-2 cursor-pointer"
    >
      <input
        id="module-every"
        type="checkbox"
        class="w-4 h-4 mt-1 text-primary rounded border-divider focus:ring-primary"
        :checked="isEveryModule"
        :disabled="disabled"
        @change="toggleEvery"
      />
      <span class="min-w-0">
        <span class="block text-sm font-bold text-on-surface">
          Every module
        </span>
        <span class="block text-xs text-muted">
          The account is not restricted. A module added later is included
          automatically.
        </span>
      </span>
    </label>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-2">
      <label
        v-for="module in modules"
        :key="module.key"
        class="flex items-center gap-3 rounded-[14px] px-3 py-2 cursor-pointer hover:bg-primary/5"
      >
        <input
          :id="`module-${module.key}`"
          type="checkbox"
          class="w-4 h-4 text-primary rounded border-divider focus:ring-primary"
          :checked="isChecked(module.key)"
          :disabled="disabled"
          @change="toggle(module.key)"
        />
        <span class="text-sm text-on-surface">{{ module.label }}</span>
      </label>
    </div>

    <p v-if="modules.length === 0" class="text-xs text-muted mt-2">
      The list of modules could not be read, so this account keeps the
      unrestricted default. Reload the page to try again.
    </p>
  </fieldset>
</template>

<script setup>
// Which modules an account may write (M-11), as one checkbox per module.
//
// The module list is the API's, not this file's: a permission the API does not
// enforce would read as granted on the screen and do nothing, so the keys and
// their labels arrive from `GET /api/permissions`.
//
// `v-model` is `null` for "every module" — which is what the column means by
// NULL and what every account had before permissions existed — and an array of
// module keys for a restricted account. Ticking the last remaining module emits
// `null` rather than a list of all of them, so an installation that adds a module
// later is not silently withheld from an account that was never meant to be
// limited.
import { computed } from "vue";

const props = defineProps({
  // `[{ key, label }]`, in the order the API lists them.
  modules: { type: Array, default: () => [] },
  // `null` for every module, or the keys this account may change.
  modelValue: { type: Array, default: null },
  disabled: { type: Boolean, default: false },
});

const emit = defineEmits(["update:modelValue"]);

const unrestricted = computed(
  () => props.modelValue === null || props.modelValue === undefined,
);

const selected = computed(
  () => new Set((props.modelValue || []).map((key) => String(key))),
);

const isChecked = (key) => unrestricted.value || selected.value.has(key);

const isEveryModule = computed(
  () =>
    props.modules.length > 0 &&
    props.modules.every((module) => isChecked(module.key)),
);

// The restricted list, in the API's order, or `null` once nothing is left out.
const emitRestricted = (keys) => {
  const restricted = props.modules
    .filter((module) => keys.has(module.key))
    .map((module) => module.key);

  emit(
    "update:modelValue",
    restricted.length === props.modules.length ? null : restricted,
  );
};

const toggle = (key) => {
  if (props.disabled) return;

  const next = new Set(
    props.modules.filter((module) => isChecked(module.key)).map((m) => m.key),
  );
  if (next.has(key)) next.delete(key);
  else next.add(key);

  emitRestricted(next);
};

const toggleEvery = () => {
  if (props.disabled) return;
  // "Every module" off means nothing may be changed; on means no restriction at
  // all, which is `null` and not the list of every current key.
  emit("update:modelValue", isEveryModule.value ? [] : null);
};
</script>
