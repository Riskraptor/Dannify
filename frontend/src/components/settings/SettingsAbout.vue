<template>
  <section class="ua">
    <h2 class="group-title">{{ t('settings.about') }}</h2>

    <!-- Where updates stand, and the one thing to do now. -->
    <UpdateHero :wide="!ui.isCompact.value" />
    <!-- A phone: allowed ahead to install its updates, each takes a tap. -->
    <InstallPermission v-if="desktop.isAndroid && !(updates.phase.value === 'ready' && updates.permission.value === 'ask')" />

    <!-- The rest in three places, a tap apart rather than one long page. -->
    <div class="ua-tabs" role="tablist" :aria-label="t('settings.about')">
      <button
        v-for="tab in tabs"
        :id="`ua-tab-${tab.id}`"
        :key="tab.id"
        class="ua-tab press"
        :class="{ 'is-on': open === tab.id }"
        role="tab"
        :aria-selected="open === tab.id"
        :tabindex="open === tab.id ? 0 : -1"
        @click="pick(tab.id)"
        @keydown="onTabKey"
      >
        <Icon :icon="tab.icon" class="h-4 w-4" />
        {{ t(tab.label) }}
      </button>
    </div>

    <!-- What is new: in the version on its way, or in this one. -->
    <WhatsNew
      v-if="updates.available.value"
      class="up-notes ua-panel"
      :class="off('new')"
      :version="updates.info.value.version"
      :notes="updates.info.value.notes"
    />
    <div v-else class="up-notes ua-panel ua-newest" :class="off('new')">
      <p class="ua-newest-title">{{ t('updatePage.inThisVersion', { version: versionLabel(version) }) }}</p>
      <ul v-if="highlights.length" class="ua-list">
        <li v-for="h in highlights" :key="h.id">
          <span class="ua-list-icon"><Icon :icon="h.icon" class="h-[18px] w-[18px]" /></span>
          <span class="min-w-0">
            <span class="ua-list-title">{{ t(`tour.${h.id}Title`) }}</span>
            <span class="ua-list-text">{{ t(`tour.${h.id}Text`) }}</span>
          </span>
        </li>
      </ul>
      <p v-else class="ua-list-text">{{ t('update.whatsNewEmpty') }}</p>
      <button v-if="highlights.length" class="btn btn-pill press ua-show" @click="startTour('new')">
        <Icon icon="ph:compass-fill" class="h-4 w-4" />
        {{ t('tour.showMe') }}
      </button>
    </div>

    <!-- Options -->
    <label class="row" :class="off('options')">
      <Icon icon="ph:arrows-clockwise" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('update.autoUpdate') }}</p>
        <p class="row-hint">{{ t(desktop.isAndroid ? 'update.autoUpdateHintAndroid' : 'update.autoUpdateHint') }}</p>
      </div>
      <input
        type="checkbox"
        class="switch"
        :checked="updates.autoUpdate.value"
        @change="updates.setAutoUpdate($event.target.checked)"
      />
    </label>
    <!-- A phone: the notifications Dannify posts. Turned off in Android's
         own settings. -->
    <div v-if="desktop.isAndroid" class="row" :class="off('options')">
      <Icon icon="ph:bell-simple" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('update.notifyRow') }}</p>
        <p class="row-hint">{{ t('update.notifyRowHint') }}</p>
      </div>
      <button class="btn" @click="onNotify">
        {{ notify === 'on' ? t('update.notifyManage') : t('update.notifyTurnOn') }}
      </button>
    </div>
    <label v-if="desktop.isAndroid" class="row" :class="off('options')">
      <Icon icon="ph:chat-circle-dots" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('notices.previewsRow') }}</p>
        <p class="row-hint">{{ t('notices.previewsHint') }}</p>
      </div>
      <input type="checkbox" class="switch" :checked="previewsOn" @change="setPreviews($event.target.checked)" />
    </label>
    <!-- On a computer: Dannify on your phone, a QR code away. -->
    <div v-if="!desktop.isAndroid && !ui.isCompact.value" class="row" :class="off('options')">
      <Icon icon="ph:device-mobile" class="row-icon" />
      <GetOnPhone class="row-text" />
    </div>

    <!-- Help: what Android may say as Dannify installs; reporting a problem. -->
    <InstallHelp v-if="desktop.isAndroid" class="ua-panel ua-help" :class="off('help')" />
    <div class="row" :class="[off('help'), { 'is-disabled': !reporting.status.enabled }]">
      <Icon icon="ph:bug" class="row-icon" />
      <div class="row-text">
        <p class="row-label">
          {{ t('problems.title') }}
          <span v-if="!reporting.status.enabled" class="soon-pill">{{ t('problems.comingSoon') }}</span>
        </p>
        <p class="row-hint">
          {{ reporting.status.enabled ? t('problems.hint') : t('problems.hintSoon') }}
          <template v-if="reporting.status.pending">
            {{ t('problems.waiting', { count: reporting.status.pending }) }}
          </template>
        </p>
      </div>
      <button class="btn" :disabled="!reporting.status.enabled" @click="reporting.openReport()">
        <Icon icon="ph:paper-plane-tilt" class="h-4 w-4" />
        {{ t('problems.report') }}
      </button>
    </div>
    <!-- Errors told to the owner by themselves: what went wrong and where
         in Dannify, never anything about the person (Backend faults.py). -->
    <label class="row" :class="off('help')">
      <Icon icon="ph:lifebuoy" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('sendErrors.label') }}</p>
        <p class="row-hint">{{ t('sendErrors.hint') }}</p>
      </div>
      <input
        type="checkbox"
        class="switch"
        :checked="sm.settings.value.send_errors !== false"
        @change="sm.update({ send_errors: $event.target.checked })"
      />
    </label>
    <!-- This copy's id: for the owner to switch something on or off for
         this copy only (it names the copy, never the person). -->
    <div v-if="installId" class="row" :class="off('help')">
      <Icon icon="ph:fingerprint-simple" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('installId.label') }}</p>
        <p class="row-hint">{{ t('installId.hint') }}</p>
        <p class="row-hint install-id" dir="ltr">{{ installId }}</p>
      </div>
      <button class="btn" @click="copyInstall">
        <Icon :icon="installCopied ? 'ph:check-bold' : 'ph:copy'" class="h-4 w-4" />
        {{ installCopied ? t('installId.copied') : t('installId.copy') }}
      </button>
    </div>
    <div class="row keyboard-only" :class="off('help')">
      <Icon icon="ph:keyboard" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('shortcuts.title') }}</p>
        <p class="row-hint">{{ t('settings.shortcutsHint') }}</p>
      </div>
      <button class="btn" @click="ui.shortcutsOpen.value = true">
        {{ t('settings.showShortcuts') }}
      </button>
    </div>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import API, { appVersion } from '/src/model/api'
import { copyText } from '/src/model/clipboard'
import { useSettingsManager } from '/src/model/settings'
import { useUi } from '/src/model/ui'
import { useUpdates, versionLabel } from '/src/model/updates'
import { useReporting } from '/src/model/problems'
import { previewsOn, setPreviews } from '/src/model/notify'
import { desktop, updateNotice } from '/src/desktop/bridge'
import { startTour } from '/src/model/tour'
import { useI18n } from '/src/i18n'
import GetOnPhone from '/src/components/GetOnPhone.vue'
import WhatsNew from '/src/components/ui/WhatsNew.vue'
import UpdateHero from '/src/components/update/UpdateHero.vue'
import InstallPermission from '/src/components/update/InstallPermission.vue'
import InstallHelp from '/src/components/update/InstallHelp.vue'
import { highlightsOf } from '/src/components/tour/steps'

// About is where updates are: how they stand (UpdateHero), then what is
// new, the options and help, as tabs.

const { t } = useI18n()
const ui = useUi()
const updates = useUpdates()
const version = appVersion
const sm = useSettingsManager()

// This copy's id (Backend /api/install), and whether it was just copied.
const installId = ref('')
const installCopied = ref(false)
API.getInstall()
  .then((res) => (installId.value = (res && res.data && res.data.id) || ''))
  .catch(() => {})
async function copyInstall() {
  if (!installId.value) return
  if (await copyText(installId.value)) {
    installCopied.value = true
    setTimeout(() => (installCopied.value = false), 2000)
  }
}

// "Report a problem": written and sent in the app (model/problems.js).
const reporting = useReporting()

const tabs = [
  { id: 'new', label: 'update.whatsNew', icon: 'ph:sparkle' },
  { id: 'options', label: 'updatePage.tabOptions', icon: 'ph:sliders-horizontal' },
  { id: 'help', label: 'updatePage.tabHelp', icon: 'ph:lifebuoy' },
]
const open = ref('new')
function pick(id) {
  open.value = id
}
function off(id) {
  return { 'ua-off': open.value !== id }
}
// Left and right move along the tabs, as tabs do.
function onTabKey(e) {
  const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
  if (!step) return
  e.preventDefault()
  const at = tabs.findIndex((tab) => tab.id === open.value)
  const to = tabs[(at + step + tabs.length) % tabs.length].id
  pick(to)
  nextTick(() => document.getElementById(`ua-tab-${to}`)?.focus())
}
// Stopped by Play Protect: the way through is under Help.
watch(
  () => updates.failure.value && updates.failure.value.reason,
  (reason) => {
    if (reason === 'blocked') pick('help')
  }
)

// What this version brought, in Dannify's own words.
const highlights = computed(() => highlightsOf(version.value, ui.isCompact.value))

// A phone's notifications: on, or asked for; once refused twice Android no
// longer asks, and its own settings are where they are turned on. Read again
// on coming back from there.
const notify = ref('')
function readNotify() {
  if (document.visibilityState === 'visible') updateNotice.state().then((state) => (notify.value = state))
}
async function onNotify() {
  if (notify.value === 'on') return updateNotice.openSettings()
  if (await updateNotice.ask()) notify.value = 'on'
  else updateNotice.openSettings()
}
if (desktop.isAndroid) {
  readNotify()
  updates.refreshPermission()
  onMounted(() => document.addEventListener('visibilitychange', readNotify))
  onBeforeUnmount(() => document.removeEventListener('visibilitychange', readNotify))
}
</script>

<style scoped>
.ua-tabs {
  display: flex;
  gap: 6px;
  margin: 4px 0 12px;
  padding: 4px;
  overflow-x: auto;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.06);
  scrollbar-width: none;
}
.ua-tab {
  display: inline-flex;
  flex: 1 0 auto;
  align-items: center;
  justify-content: center;
  gap: 7px;
  height: 38px;
  padding: 0 14px;
  border-radius: 999px;
  font-size: 13.5px;
  font-weight: 650;
  white-space: nowrap;
  color: rgb(var(--c-fg) / 0.7);
  transition:
    background-color 0.2s ease,
    color 0.2s ease;
}
.ua-tab:hover {
  color: rgb(var(--c-fg));
}
.ua-tab.is-on {
  color: rgb(var(--c-accent-fg));
  background: rgb(var(--c-accent));
}
.ua-panel {
  animation: ua-in 0.28s cubic-bezier(0.2, 0.8, 0.2, 1) both;
}
@keyframes ua-in {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
}
.ua-newest {
  display: grid;
  gap: 12px;
  padding: 16px;
  border-radius: 18px;
  background: rgb(var(--c-tint) / 0.04);
}
.ua-newest-title {
  font-size: 15px;
  font-weight: 750;
}
.ua-list {
  display: grid;
  gap: 12px;
}
.ua-list li {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.ua-list-icon {
  display: grid;
  width: 36px;
  height: 36px;
  flex: none;
  place-items: center;
  border-radius: 11px;
  color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.13);
}
.ua-list-title,
.ua-list-text {
  display: block;
}
.ua-list-title {
  font-size: 14px;
  font-weight: 650;
}
.ua-list-text {
  margin-top: 2px;
  font-size: 12.5px;
  line-height: 1.45;
  color: rgb(var(--c-fg) / var(--fg-60, 0.62));
}
.ua-show {
  justify-self: start;
  gap: 7px;
}
html.is-compact .ua-show {
  justify-self: stretch;
  justify-content: center;
  height: 44px;
}
@media (prefers-reduced-motion: reduce) {
  .ua-panel {
    animation: none;
  }
}
.install-id {
  margin-top: 2px;
  font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace;
  font-size: 12px;
  overflow-wrap: anywhere;
  user-select: all;
}
</style>

<style>
/* The tabs' rows stay in the page, so the search finds them all: hidden only
   while nothing is searched, and the tabs and the guide with them. */
.setx:not(.is-searching) .ua .ua-off {
  display: none !important;
}
.setx.is-searching .ua .ua-tabs,
.setx.is-searching .ua .ua-help {
  display: none;
}
</style>
