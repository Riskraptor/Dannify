<template>
  <!-- A phone: whether Dannify may install its updates. Android asks once,
       on a page of its own; allowed ahead, every update takes one tap. -->
  <div
    v-if="state === 'on' || state === 'ask'"
    class="ip"
    :class="[`is-${state}`, { 'is-row': row }]"
    data-tour="update-install"
  >
    <span class="ip-icon" aria-hidden="true">
      <Icon :icon="state === 'on' ? 'ph:shield-check-fill' : 'ph:hand-tap-fill'" class="h-5 w-5" />
    </span>
    <div class="ip-words">
      <p class="ip-title">{{ t('android.install.title') }}</p>
      <p class="ip-text">{{ t(state === 'on' ? 'android.install.textOn' : 'android.install.textAsk') }}</p>
    </div>
    <button v-if="state === 'ask'" class="btn btn-pill press ip-go" :disabled="asking" @click="allow">
      <span v-if="asking" class="spinner h-4 w-4" />
      {{ t('android.install.allow') }}
    </button>
    <span v-else class="ip-on"><Icon icon="ph:check-bold" class="h-3.5 w-3.5" />{{ t('android.install.on') }}</span>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { Icon } from '@iconify/vue'
import { useUpdates } from '/src/model/updates'
import { useI18n } from '/src/i18n'
import { haptic } from '/src/desktop/bridge'

defineProps({
  // As a quiet row among the options, rather than a card asking.
  row: { type: Boolean, default: false },
})

const { t } = useI18n()
const updates = useUpdates()
const state = computed(() => updates.permission.value)
const asking = ref(false)

async function allow() {
  asking.value = true
  try {
    if (await updates.allowInstall()) haptic('confirm')
  } finally {
    asking.value = false
  }
}
</script>

<style scoped>
.ip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px 14px;
  margin: 0 0 12px;
  padding: 14px 16px;
  border-radius: 18px;
  background:
    radial-gradient(90% 140% at 0% 0%, rgb(var(--c-accent) / 0.14), transparent 65%),
    rgb(var(--c-tint) / 0.045);
  box-shadow: inset 0 0 0 1px rgb(var(--c-accent) / 0.22);
}
.ip.is-on,
.ip.is-row {
  background: rgb(var(--c-tint) / 0.04);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.08);
}
.ip-icon {
  display: grid;
  width: 40px;
  height: 40px;
  flex: none;
  place-items: center;
  border-radius: 12px;
  color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.14);
}
.ip-words {
  min-width: 0;
  flex: 1 1 150px;
}
.ip-title {
  font-size: 14.5px;
  font-weight: 700;
}
.ip-text {
  margin-top: 2px;
  font-size: 12.5px;
  line-height: 1.45;
  color: rgb(var(--c-fg) / var(--fg-60, 0.62));
}
.ip-go {
  height: 38px;
  gap: 6px;
  padding: 0 18px;
  font-weight: 700;
  color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.14);
}
.ip-on {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 11px;
  border-radius: 999px;
  font-size: 12.5px;
  font-weight: 700;
  color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.12);
}
/* A phone: the button the card's width, under the words. */
html.is-compact .ip.is-ask .ip-go {
  width: 100%;
  height: 44px;
  justify-content: center;
  font-size: 15px;
}
</style>
