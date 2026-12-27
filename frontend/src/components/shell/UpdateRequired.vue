<template>
  <GateScreen
    tone="update"
    badge="ph:arrow-down-bold"
    :eyebrow="t('required.badge')"
    :title="t('required.title')"
    :line="t('required.text', { version: versionLabel(need.version) })"
    :ring="updates.downloading.value ? updates.progress.value / 100 : found ? 1 : 0"
    :busy="updates.checking.value"
  >
    <div v-if="notes" class="gate-panel">
      <span class="gate-panel-icon"><Icon icon="ph:info-fill" class="h-5 w-5" /></span>
      <p class="gate-panel-text" dir="auto">{{ notes }}</p>
    </div>
    <div v-if="updates.downloading.value" class="gate-progress" role="progressbar"
         :aria-valuenow="Math.round(updates.progress.value)" aria-valuemin="0" aria-valuemax="100">
      <span class="gate-fill" :style="{ width: `${Math.max(3, updates.progress.value)}%` }" />
    </div>
    <div v-if="failed" class="gate-panel">
      <span class="gate-panel-icon"><Icon icon="ph:wifi-slash" class="h-5 w-5" /></span>
      <p class="gate-panel-text">{{ t('required.offline') }}</p>
    </div>

    <template #actions>
      <button ref="go" class="btn-accent btn-pill press gate-go" :disabled="busy" @click="run">
        <span v-if="busy" class="spinner h-4 w-4" />
        <Icon v-else :icon="updates.manual.value ? 'ph:arrow-square-out' : 'ph:download-simple-bold'" class="h-5 w-5" />
        {{ label }}
      </button>
      <button v-if="failed || updates.manual.value" class="gate-ghost press" @click="updates.openDownloadPage()">
        {{ t('required.page') }}
      </button>
    </template>

    <template #chips>
      <li class="gate-chip"><Icon icon="ph:check-circle" class="h-4 w-4" />{{ versionLabel(need.version) }}</li>
      <li class="gate-chip is-good"><Icon icon="ph:shield-check" class="h-4 w-4" />{{ t('control.chipSafe') }}</li>
      <li class="gate-chip" :class="online ? 'is-good' : 'is-bad'">
        <Icon :icon="online ? 'ph:wifi-high' : 'ph:wifi-slash'" class="h-4 w-4" />
        {{ online ? t('control.online') : t('control.offline') }}
      </li>
    </template>
  </GateScreen>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { Icon } from '@iconify/vue'
import GateScreen from './GateScreen.vue'
import { useUpdates, versionLabel } from '/src/model/updates'
import { useUi } from '/src/model/ui'
import { useConnectivity } from '/src/model/connectivity'
import { isTv } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'

// Shown when the signed live file says this version may no longer be used
// (Backend/dannify/live.py: required). Behind the one gate (model/gate.js),
// it covers everything, cannot be put away, and the music stops and stays
// stopped; its one button updates Dannify, and nothing else works until
// that is done. Android's and the desktops' own installers go on top of it,
// as do the questions it asks.

const { t, locale } = useI18n()
const updates = useUpdates()
const ui = useUi()
const { online } = useConnectivity()
const go = ref(null)
const tried = ref(false)

const need = computed(() => updates.required.value || { version: '', notes: {} })
const notes = computed(() => {
  const texts = need.value.notes || {}
  const lang = String(locale.value || 'en').split('-')[0]
  return texts[lang] || texts.en || ''
})
const found = computed(() => !!updates.info.value.available && updates.info.value.version === need.value.version)
const busy = computed(() => updates.checking.value || updates.downloading.value)
const failed = computed(() => tried.value && !busy.value && !found.value && !updates.manual.value)
const label = computed(() => {
  if (updates.downloading.value) return t('required.downloading', { percent: Math.round(updates.progress.value) })
  if (updates.checking.value) return t('required.looking')
  if (updates.manual.value) return t('required.page')
  if (updates.ready.value) return t('required.install')
  if (failed.value) return t('required.retry')
  return t('required.update')
})

async function run() {
  if (updates.manual.value) return updates.openDownloadPage()
  if (!found.value) {
    tried.value = true
    await updates.check(true)
    if (!found.value) return
  }
  tried.value = true
  if (!updates.ready.value && !(await updates.download({ quiet: true }))) return
  await updates.install({ ask: true })
}

onMounted(async () => {
  updates.check(true).then(() => (tried.value = true))
  await nextTick()
  if (!ui.isTouch.value || isTv) go.value?.focus({ preventScroll: true })
})
</script>
