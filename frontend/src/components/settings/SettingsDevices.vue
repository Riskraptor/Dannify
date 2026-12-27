<template>
  <section v-if="!isOff('devices')">
    <h2 class="group-title">{{ t('devices.title') }}</h2>
    <p v-if="removedText" class="dvs-band" role="status">
      <Icon icon="ph:info" class="h-4 w-4 shrink-0" />
      <span>{{ removedText }}</span>
    </p>

    <!-- This device: its name, changed where it is read. -->
    <div class="row dvs-row">
      <span class="dvs-tile is-me">
        <Icon :icon="isAndroid ? 'ph:device-mobile' : platIcon((devices.me && devices.me.plat) || 'windows')" class="h-6 w-6" />
      </span>
      <form v-if="renaming" class="dvs-name" @submit.prevent="saveName">
        <input
          ref="nameBox"
          v-model="name"
          class="field dvs-name-input"
          type="text"
          maxlength="32"
          autocomplete="off"
          dir="auto"
          :aria-label="t('devices.settings.name')"
          :placeholder="(devices.me && devices.me.name) || ''"
          @keydown.esc="stopRename"
        />
        <button class="btn" type="submit" :disabled="!nameChanged || saving">
          <span v-if="saving" class="spinner h-3.5 w-3.5" aria-hidden="true" />
          {{ t('devices.settings.save') }}
        </button>
        <button class="btn" type="button" @click="stopRename">{{ t('common.cancel') }}</button>
      </form>
      <template v-else>
        <div class="row-text">
          <p class="row-label" dir="auto">{{ (devices.me && devices.me.name) || t('devices.settings.thisDevice') }}</p>
          <p class="row-hint" :class="{ 'dvs-bad': nameFailed }" role="status">
            {{ nameFailed ? t('devices.settings.saveFailed') : savedNow ? t('devices.settings.saved') : t('devices.settings.thisDevice') }}
          </p>
        </div>
        <button class="dvs-pen" type="button" :aria-label="t('devices.settings.rename')" :title="t('devices.settings.rename')" @click="startRename">
          <Icon icon="ph:pencil-simple" class="h-5 w-5" />
        </button>
      </template>
    </div>

    <!-- The others, each with what it is doing. -->
    <div v-for="x in devices.list" :key="x.d" class="row dvs-row">
      <span class="dvs-tile" :class="`is-${stateOf(x).kind}`">
        <Icon :icon="platIcon(x.plat)" class="h-6 w-6" />
        <span class="dvs-dot" aria-hidden="true" />
      </span>
      <div class="row-text">
        <p class="row-label" dir="auto">{{ x.name || t('devices.title') }}</p>
        <p class="row-hint" :class="{ 'dvs-bad': failedFor === x.d }" role="status">
          {{ failedFor === x.d ? t('devices.settings.removeFailed', { name: x.name }) : lineOf(x) }}
        </p>
      </div>
      <button class="dvs-pen is-word" type="button" :disabled="removing === x.d" :aria-label="`${t('devices.settings.remove')}: ${x.name}`" @click="remove(x)">
        <span v-if="removing === x.d" class="spinner h-3.5 w-3.5" aria-hidden="true" />
        {{ t('devices.settings.remove') }}
      </button>
    </div>

    <!-- Adding one. With none yet, what they are for, in a line. -->
    <div class="row dvs-add">
      <p v-if="waiting || !devices.list.length" class="row-hint dvs-say" role="status">{{ waiting || t('devices.settings.text') }}</p>
      <button class="btn btn-accent" type="button" :disabled="devices.line !== 'up'" @click="openPair('door')">
        <Icon icon="ph:plus-bold" class="h-4 w-4" />
        {{ t('devices.add') }}
      </button>
      <button class="btn" type="button" :disabled="devices.line !== 'up'" @click="openPair('join')">
        <Icon icon="ph:keyboard" class="h-4 w-4" />
        {{ t('devices.settings.enterCode') }}
      </button>
    </div>

    <!-- For when something is wrong: what each does is asked before it is done. -->
    <template v-if="devices.paired && devices.list.length">
      <button class="row dvs-row dvs-link" type="button" :disabled="busy === 'leave'" @click="leave">
        <Icon icon="ph:sign-out" class="dvs-link-icon h-5 w-5" />
        <span class="row-text">
          <span class="row-label">{{ t('devices.settings.leave') }}</span>
          <span v-if="failed === 'leave'" class="row-hint dvs-bad" role="status">{{ t('devices.settings.failed') }}</span>
        </span>
        <span v-if="busy === 'leave'" class="spinner h-3.5 w-3.5" aria-hidden="true" />
        <Icon v-else icon="ph:caret-right" class="dvs-link-go h-4 w-4" />
      </button>
      <button class="row dvs-row dvs-link" type="button" :disabled="busy === 'startOver'" @click="startOver">
        <Icon icon="ph:arrows-clockwise" class="dvs-link-icon h-5 w-5" />
        <span class="row-text">
          <span class="row-label">{{ t('devices.settings.startOver') }}</span>
          <span v-if="failed === 'startOver'" class="row-hint dvs-bad" role="status">{{ t('devices.settings.failed') }}</span>
        </span>
        <span v-if="busy === 'startOver'" class="spinner h-3.5 w-3.5" aria-hidden="true" />
        <Icon v-else icon="ph:caret-right" class="dvs-link-go h-4 w-4" />
      </button>
    </template>
  </section>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { devices, openPair, engine } from '/src/model/devices/state'
import { agoText, platIcon, rowState } from '/src/model/devices/rows'
import { isOff } from '/src/model/control'
import { confirmDialog } from '/src/model/dialog'
import { isAndroid } from '/src/desktop/bridge'
import { useI18n, currentLocale } from '/src/i18n'

// Your devices: this one's name, the others (each can be asked to leave),
// adding one, leaving, and setting the link up again when one was lost. What
// is under way says so while it is, and what fails says so where it failed.
const { t } = useI18n()

const waiting = computed(() => {
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return t('devices.offline')
  if (devices.linking) return t('devices.linking')
  if (devices.line === 'up') return ''
  return t('devices.connecting')
})
const removedText = computed(() => (devices.removedBy ? t('devices.removedBy', { name: devices.removedBy }) : ''))

const name = ref('')
const nameBox = ref(null)
const renaming = ref(false)
const saving = ref(false)
const savedNow = ref(false)
const nameFailed = ref(false)
watch(
  () => devices.me && devices.me.name,
  (now) => {
    if (!saving.value) name.value = now || ''
  },
  { immediate: true }
)
const nameChanged = computed(() => !!name.value.trim() && name.value.trim() !== ((devices.me && devices.me.name) || ''))
function startRename() {
  nameFailed.value = false
  renaming.value = true
  nextTick(() => nameBox.value && nameBox.value.select())
}
function stopRename() {
  renaming.value = false
  name.value = (devices.me && devices.me.name) || ''
}
async function saveName() {
  if (!nameChanged.value) return
  saving.value = true
  nameFailed.value = false
  const m = await engine()
  const ok = await m.rename(name.value.trim())
  saving.value = false
  renaming.value = false
  if (ok) {
    savedNow.value = true
    setTimeout(() => (savedNow.value = false), 2000)
  } else {
    nameFailed.value = true
  }
}

function stateOf(x) {
  return rowState(x, { moving: devices.moving, target: devices.target, linking: !!devices.linking })
}
function lineOf(x) {
  const w = stateOf(x)
  if (w.key === 'devices.lastSeen') return t('devices.lastSeen', { when: agoText(w.since, currentLocale.value) })
  return t(w.key, w.params)
}

const removing = ref('')
const failedFor = ref('')
async function remove(x) {
  const yes = await confirmDialog({
    title: t('devices.settings.removeTitle', { name: x.name }),
    message: t('devices.settings.removeText', { name: x.name }),
    confirmText: t('devices.settings.remove'),
    icon: 'ph:devices',
  })
  if (!yes) return
  removing.value = x.d
  failedFor.value = ''
  const ok = await (await engine()).drop(x.d)
  removing.value = ''
  if (!ok) failedFor.value = x.d
}

const busy = ref('')
const failed = ref('')
async function run(what, fn) {
  busy.value = what
  failed.value = ''
  const ok = await fn(await engine())
  busy.value = ''
  if (!ok) failed.value = what
}
async function leave() {
  const yes = await confirmDialog({
    title: t('devices.settings.leaveTitle'),
    message: t('devices.settings.leaveText'),
    confirmText: t('devices.settings.leave'),
    icon: 'ph:sign-out',
  })
  if (yes) run('leave', (m) => m.leave())
}
async function startOver() {
  const yes = await confirmDialog({
    title: t('devices.settings.startOverTitle'),
    message: t('devices.settings.startOverText'),
    confirmText: t('devices.settings.startOver'),
    danger: true,
    icon: 'ph:arrows-clockwise',
  })
  if (yes) run('startOver', (m) => m.startOver())
}
</script>

<style scoped>
.dvs-row {
  flex-wrap: nowrap;
}
.dvs-add {
  gap: 8px;
}
/* A row's controls sit at its end (settings.css); these are laid out here. */
.dvs-tile,
.dvs-link-icon {
  margin-left: 0 !important;
}
.dvs-add .btn {
  flex: 1 1 0 !important;
  justify-content: center;
  min-height: 44px;
  margin-left: 0 !important;
  white-space: nowrap;
}
.dvs-say {
  flex: 1 1 100% !important;
  margin-left: 0 !important;
}
.dvs-name {
  display: flex;
  flex: 1 1 0% !important;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
  margin-left: 0 !important;
}
.dvs-name-input {
  flex: 1 1 140px;
  min-width: 0;
}
.dvs-band {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgb(var(--c-warn) / 0.14);
  font-size: 13px;
  line-height: 1.4;
}
.dvs-bad {
  color: rgb(var(--c-danger));
}
/* A device's mark: what it is, and a dot for what it is doing. The words beside
   it say the same, so the colour is never the only sign. */
.dvs-tile {
  position: relative;
  display: inline-grid;
  flex-shrink: 0;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg) / 0.85);
}
.dvs-tile.is-me {
  background: rgb(var(--c-accent) / 0.16);
  color: rgb(var(--c-accent));
}
.dvs-dot {
  position: absolute;
  right: -2px;
  bottom: -2px;
  width: 12px;
  height: 12px;
  border: 2px solid rgb(var(--c-panel));
  border-radius: 999px;
  background: rgb(var(--c-accent));
}
.dvs-tile.is-paused .dvs-dot,
.dvs-tile.is-openApp .dvs-dot {
  background: rgb(var(--c-warn));
}
.dvs-tile.is-room .dvs-dot {
  background: rgb(var(--c-fg) / 0.6);
}
.dvs-tile.is-away .dvs-dot {
  background: rgb(var(--c-panel));
  box-shadow: inset 0 0 0 1.5px rgb(var(--c-fg) / 0.45);
}
.dvs-pen {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-width: 44px;
  min-height: 44px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.7);
}
.dvs-pen:hover {
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg));
}
.dvs-pen.is-word {
  padding: 0 14px;
  font-size: 13.5px;
  font-weight: 600;
}
.dvs-link {
  width: 100%;
  min-height: 56px;
  color: inherit;
  text-align: start;
}
.dvs-link .row-text {
  display: flex;
  flex-direction: column;
}
.dvs-link-icon,
.dvs-link-go {
  flex-shrink: 0;
  color: rgb(var(--c-fg) / 0.55);
}
.dvs-link:hover {
  background: rgb(var(--c-tint) / 0.08);
}
</style>
