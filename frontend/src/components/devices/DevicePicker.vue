<template>
  <!-- Where music plays: first where it is right now, with its song and its
       colour, then this device and each of your others with what it is doing
       and what can be done with it. A popover beside its button on a computer,
       a sheet from the bottom on a phone. -->
  <Teleport to="body">
    <div
      v-if="pickerOpen"
      class="dvp-layer"
      :class="{ 'is-sheet': sheet }"
      @mousedown.self="close"
      @click.self="sheet && close()"
      @contextmenu.prevent.self="close"
    >
      <div
        ref="box"
        class="dvp menu-surface"
        :class="{ 'is-sheet': sheet }"
        role="dialog"
        aria-modal="true"
        aria-labelledby="dvp-title"
        tabindex="-1"
        :style="sheet ? null : place"
        @keydown="onBoxKey"
      >
        <span v-if="sheet" class="dvp-grab" aria-hidden="true" />
        <header class="dvp-head">
          <h2 id="dvp-title" class="dvp-title">{{ t('devices.title') }}</h2>
          <button class="icon-btn is-round dvp-close" :title="t('common.close')" :aria-label="t('common.close')" @click="close">
            <Icon icon="ph:x" class="h-4 w-4" />
          </button>
        </header>

        <!-- Said out loud as it changes: where the music is, or what went wrong. -->
        <p class="sr-only" role="status" aria-live="polite">{{ spoken }}</p>

        <div class="dvp-main">
          <section class="dvp-hero" :class="`is-${scene.kind}`" :style="heroStyle">
            <span class="dvp-art">
              <img v-if="scene.track && scene.track.cover" :key="scene.track.cover" :src="scene.track.cover" alt="" draggable="false" />
              <Icon v-else icon="ph:music-notes-simple" class="h-6 w-6" />
            </span>
            <div class="dvp-hero-words">
              <p class="dvp-where">
                <span v-if="scene.kind === 'playing'" class="equalizer dvp-eq" aria-hidden="true"><span /><span /><span /></span>
                <span v-else-if="scene.kind === 'moving' || scene.kind === 'connecting'" class="spinner h-3 w-3 shrink-0" aria-hidden="true" />
                <Icon v-else-if="scene.kind === 'paused'" icon="ph:pause-fill" class="h-3 w-3 shrink-0" />
                <span class="dvp-where-text">{{ whereText }}</span>
              </p>
              <p v-if="scene.track" class="dvp-song" dir="auto">{{ scene.track.title }}</p>
              <p v-if="scene.track && scene.track.artist" class="dvp-artist" dir="auto">{{ scene.track.artist }}</p>
              <p v-else-if="scene.kind === 'none'" class="dvp-artist">{{ t('devices.nothingText') }}</p>
            </div>
            <button
              v-if="canToggle"
              class="dvp-toggle press"
              :title="shownPlaying ? t('player.pause') : t('player.play')"
              :aria-label="shownPlaying ? t('player.pause') : t('player.play')"
              @click="shown.toggle()"
            >
              <Icon :icon="shownPlaying ? 'ph:pause-fill' : 'ph:play-fill'" class="h-5 w-5" />
            </button>
            <span v-if="canToggle" class="dvp-bar" aria-hidden="true"><span :style="{ transform: `scaleX(${barAt})` }" /></span>
          </section>

          <!-- The volume of the device controlled, there. -->
          <div v-if="target && target.state" class="dvp-volume">
            <Icon :icon="volIcon" class="h-[18px] w-[18px] shrink-0" />
            <RangeSlider
              class="dvp-vol-slider"
              :value="target.state.mu ? 0 : target.state.vol"
              :step="0.05"
              :label="t('devices.volumeOn', { name: target.name })"
              :tooltip="(r) => `${Math.round(r * 100)}%`"
              @input="(v) => eng.volumeThere(v)"
            />
          </div>
        </div>

        <div class="dvp-side">
          <p v-if="removedText" class="dvp-band is-warn">
            <Icon icon="ph:info" class="h-4 w-4 shrink-0" />
            <span>{{ removedText }}</span>
          </p>
          <p v-if="waiting" class="dvp-band">
            <span v-if="online" class="spinner h-4 w-4 shrink-0" aria-hidden="true" />
            <Icon v-else icon="ph:wifi-slash" class="h-4 w-4 shrink-0" />
            <span>{{ waiting }}</span>
          </p>

          <ul class="dvp-list">
            <li v-for="row in here" :key="row.id" class="dvp-item" :class="[`is-${row.kind}`, { 'is-current': row.current }]">
              <div class="dvp-row">
                <span class="dvp-icon">
                  <Icon :icon="row.icon" class="h-5 w-5" />
                  <span class="dvp-dot" aria-hidden="true" />
                </span>
                <span class="dvp-words">
                  <span class="dvp-name" dir="auto">{{ row.name }}</span>
                  <span class="dvp-line" dir="auto">{{ row.line }}</span>
                </span>
                <span v-if="row.kind === 'playing'" class="equalizer dvp-row-eq" aria-hidden="true"><span /><span /><span /></span>
                <span v-else-if="row.kind === 'moving' || (row.kind === 'connecting' && row.controlled)" class="spinner h-4 w-4 shrink-0" aria-hidden="true" />
                <span v-if="row.controlled" class="pill-accent dvp-pill">{{ t('devices.controlling') }}</span>
              </div>
              <div v-if="row.actions.length" class="dvp-acts">
                <button
                  v-for="(a, i) in row.actions"
                  :key="i"
                  class="dvp-act press"
                  :class="{ 'is-main': i === 0 && a !== 'release', 'is-solid': a === 'pull', 'is-wait': pendingAct(row, a) }"
                  :aria-label="labelOf(row, a)"
                  :aria-busy="pendingAct(row, a) ? 'true' : null"
                  :aria-disabled="anyPending ? 'true' : null"
                  @click="act(a, row)"
                >
                  <span v-if="pendingAct(row, a)" class="spinner h-3.5 w-3.5" aria-hidden="true" />
                  <Icon v-else :icon="ACT_ICON[a]" class="h-4 w-4" />
                  {{ wordOf(a) }}
                </button>
              </div>
              <p v-if="row.note" class="dvp-note">
                <Icon icon="ph:warning-circle" class="dvp-note-icon h-4 w-4 shrink-0" />
                <span>{{ row.note }}</span>
              </p>
            </li>
          </ul>

          <template v-if="awayRows.length">
            <h3 class="dvp-group">{{ t('devices.awayHead') }}</h3>
            <ul class="dvp-list">
              <li v-for="row in awayRows" :key="row.id" class="dvp-item is-away">
                <div class="dvp-row">
                  <span class="dvp-icon">
                    <Icon :icon="row.icon" class="h-5 w-5" />
                    <span class="dvp-dot" aria-hidden="true" />
                  </span>
                  <span class="dvp-words">
                    <span class="dvp-name" dir="auto">{{ row.name }}</span>
                    <span class="dvp-line">{{ row.line }}</span>
                  </span>
                </div>
                <p v-if="row.note" class="dvp-note">
                  <Icon icon="ph:warning-circle" class="dvp-note-icon h-4 w-4 shrink-0" />
                  <span>{{ row.note }}</span>
                </p>
              </li>
            </ul>
          </template>

          <div v-if="alone" class="dvp-alone">
            <p class="dvp-alone-title">{{ t('devices.alone') }}</p>
            <p class="dvp-alone-text">{{ t('devices.aloneText') }}</p>
            <button class="btn-accent btn-pill dvp-alone-add press" @click="add">
              <Icon icon="ph:plus-bold" class="h-4 w-4" />
              {{ t('devices.add') }}
            </button>
          </div>

          <p v-if="looseNote" class="dvp-note is-loose">
            <Icon icon="ph:warning-circle" class="dvp-note-icon h-4 w-4 shrink-0" />
            <span>{{ looseNote }}</span>
          </p>
        </div>

        <footer class="dvp-foot">
          <button v-if="!alone" class="btn-ghost dvp-foot-btn" @click="add">
            <Icon icon="ph:plus-bold" class="h-4 w-4" />
            {{ t('devices.add') }}
          </button>
          <button class="btn-ghost dvp-foot-btn" @click="manage">
            <Icon icon="ph:gear-six" class="h-4 w-4" />
            {{ t('devices.manage') }}
          </button>
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { useRouter } from 'vue-router'
import { usePlayer } from '/src/model/player'
import { inRoom } from '/src/model/room/state'
import { devices, deviceOf, openPair, pickerAnchor, pickerOpen, targetDevice } from '/src/model/devices/state'
import { useShownPlayer } from '/src/model/devices/view'
import { agoText, glowOf, platIcon, rowActions, rowState, whereMusic } from '/src/model/devices/rows'
import * as eng from '/src/model/devices/engine'
import { pictureTone } from '/src/model/artAccent'
import { confirmDialog } from '/src/model/dialog'
import { rememberFocus, trapTab } from '/src/model/focusTrap'
import { isAndroid, isTv } from '/src/desktop/bridge'
import { useI18n, currentLocale } from '/src/i18n'
import RangeSlider from '/src/components/ui/RangeSlider.vue'

const { t } = useI18n()
const router = useRouter()
const player = usePlayer()
const shown = useShownPlayer()
const box = ref(null)
const place = ref({})
const sheet = computed(() => !pickerAnchor.value)
const target = computed(() => targetDevice.value)

const online = ref(typeof navigator === 'undefined' || navigator.onLine !== false)
// The lead's words on the line: read with care, they may not be there yet.
const linking = computed(() => !!devices.linking)
const lineDown = computed(() => linking.value || devices.line === 'down' || !online.value)
// What is in the way of seeing them: the line coming up, or no internet.
const waiting = computed(() => {
  if (!online.value) return t('devices.offline')
  if (linking.value) return t('devices.linking')
  if (devices.line === 'down' || (devices.paired && !devices.joined)) return t('devices.connecting')
  return ''
})
const removedText = computed(() => (devices.removedBy ? t('devices.removedBy', { name: devices.removedBy }) : ''))
const alone = computed(() => !devices.list.length && !waiting.value)

const meLabel = computed(() => t(isTv ? 'devices.thisTv' : isAndroid ? 'devices.thisPhone' : 'devices.thisComputer'))
// "on this phone": where the music is, said plainly, never just "here".
const meWhere = computed(() => t(isTv ? 'devices.onThisTv' : isAndroid ? 'devices.onThisPhone' : 'devices.onThisComputer'))
const meIcon = computed(() => (isAndroid ? 'ph:device-mobile' : platIcon((devices.me && devices.me.plat) || 'windows')))

// --- Where the music is ---------------------------------------------------------------------

const scene = computed(() => whereMusic(devices, { track: player.currentTrack.value, playing: player.isPlaying.value }))
const whereText = computed(() => {
  const s = scene.value
  const name = s.name
  if (s.kind === 'moving') return t('devices.startingOn', { name })
  if (s.kind === 'connecting') return t('devices.connectingTo', { name })
  if (s.kind === 'idle') return t('devices.idleOn', { name })
  if (s.kind === 'playing') return s.here ? t('devices.hereOn', { where: meWhere.value }) : t('devices.playingOn', { name })
  if (s.kind === 'paused') return s.here ? t('devices.herePaused', { where: meWhere.value }) : t('devices.pausedOn', { name })
  return t('devices.nothing')
})
// Play and pause work where the buttons reach: here, or the device controlled.
const canToggle = computed(() => {
  const s = scene.value
  return (s.kind === 'playing' || s.kind === 'paused') && (s.here || s.d === devices.target)
})
const shownPlaying = computed(() => !!shown.isPlaying.value)
const barAt = computed(() => Math.max(0, Math.min(1, (shown.progressPct.value || 0) / 100)))

// The song's own colour, for the card and the light behind it.
const tone = ref('')
let toneSeq = 0
watch(
  () => (pickerOpen.value && scene.value.track ? scene.value.track.cover : ''),
  async (url) => {
    const mine = ++toneSeq
    const got = url ? await pictureTone(url) : ''
    if (mine === toneSeq) tone.value = got
  },
  { immediate: true }
)
const heroStyle = computed(() => (tone.value ? { '--tone': tone.value, '--glow': glowOf(tone.value) } : null))

// --- The rows -------------------------------------------------------------------------------

const ACT_ICON = {
  pull: 'ph:speaker-simple-high',
  move: 'ph:arrow-square-in',
  ask: 'ph:arrow-square-in',
  control: 'ph:sliders-horizontal',
  release: 'ph:x-circle',
}

const context = computed(() => {
  const st = target.value && target.value.state
  const s = scene.value
  return {
    target: devices.target,
    // A paused song can be moved too: it waits there, paused where it was.
    playing: devices.target ? !!(st && st.tr) : !!player.currentTrack.value,
    inRoom: inRoom.value,
    elsewhere: !devices.target && s.kind === 'playing' && !s.here ? s.d : '',
  }
})

function noteOf(name) {
  const n = devices.note
  return n && n.name && n.name === name ? noteText.value : ''
}
const noteText = computed(() => (devices.note ? t(`devices.note.${devices.note.key}`, { name: devices.note.name }) : ''))
const looseNote = computed(() => {
  const n = devices.note
  if (!n) return ''
  return n.name && devices.list.some((x) => x.name === n.name) ? '' : noteText.value
})

const meRow = computed(() => {
  const cur = player.currentTrack.value
  const words = { kind: 'ready', line: (devices.me && devices.me.name) || t('devices.ready') }
  // The row already says "This phone": its line is just what it is doing.
  if (!devices.target && cur && player.isPlaying.value) {
    words.kind = 'playing'
    words.line = t('devices.playingNow')
  } else if (!devices.target && cur) {
    words.kind = 'paused'
    words.line = t('devices.paused')
  }
  return {
    id: 'me',
    me: true,
    x: null,
    name: meLabel.value,
    icon: meIcon.value,
    ...words,
    current: !devices.target && !!cur,
    controlled: false,
    actions: rowActions(null, { me: true, ...context.value }),
    note: '',
  }
})

const otherRows = computed(() =>
  devices.list.map((x) => {
    const s = rowState(x, { moving: devices.moving, target: devices.target, linking: lineDown.value })
    const name = x.name || t('devices.title')
    return {
      id: x.d,
      x,
      name,
      icon: platIcon(x.plat),
      kind: s.kind,
      line: s.key === 'devices.lastSeen' ? t('devices.lastSeen', { when: agoText(s.since, currentLocale.value) }) : t(s.key, s.params),
      current: x.d === devices.target || x.d === devices.moving,
      controlled: x.d === devices.target,
      actions: lineDown.value ? [] : rowActions(x, context.value),
      note: noteOf(x.name),
    }
  })
)
// With no other device about, "This phone · Playing" under the card that
// already says "Playing on this phone" said it twice: the row shows when
// there are others to set it beside, or when it has something to press.
const here = computed(() => {
  const others = otherRows.value.filter((r) => r.kind !== 'away')
  return others.length || meRow.value.actions.length ? [meRow.value, ...others] : others
})
const awayRows = computed(() =>
  otherRows.value.filter((r) => r.kind === 'away').sort((a, b) => (b.x.last || 0) - (a.x.last || 0))
)

function wordOf(a) {
  if (a === 'pull') return t('devices.playHere')
  if (a === 'move' || a === 'ask') return t('devices.moveHere')
  if (a === 'control') return t('devices.control')
  return t('devices.stopControl')
}
function labelOf(row, a) {
  if (a === 'move' || a === 'ask') return t('devices.moveName', { name: row.name })
  if (a === 'control') return t('devices.controlName', { name: row.name })
  return wordOf(a)
}

const spoken = computed(() => {
  if (devices.note) return noteText.value
  const song = scene.value.track && scene.value.track.title
  return song ? `${whereText.value}: ${song}` : whereText.value
})

// --- Doing it -------------------------------------------------------------------------------

// A press on its way: the music coming here. (One going there is devices.moving.)
const pulling = ref(false)
const anyPending = computed(() => pulling.value || !!devices.moving)
function pendingAct(row, a) {
  if (a === 'pull') return pulling.value
  return (a === 'move' || a === 'ask') && devices.moving === row.id
}

async function act(a, row) {
  if (anyPending.value) return
  devices.note = null
  switch (a) {
    case 'pull':
      pulling.value = true
      try {
        if (!devices.target && context.value.elsewhere) eng.control(context.value.elsewhere)
        await eng.pullHere()
      } catch {
        eng.say('noSong', target.value ? target.value.name : '')
      } finally {
        pulling.value = false
      }
      break
    case 'move':
      eng.moveTo(row.id)
      break
    case 'ask': {
      const yes = await confirmDialog({
        title: t('devices.askTitle'),
        message: t('devices.askText', { name: row.name }),
        confirmText: t('devices.askYes'),
        icon: 'ph:devices',
      })
      if (yes) eng.moveTo(row.id)
      break
    }
    case 'control':
      eng.control(row.id)
      break
    case 'release':
      eng.backHere()
      break
  }
}

// A device taken up for control that never says what it is doing: back to
// this one with a word why, rather than left waiting on nothing.
const ANSWER_WAIT = 8000
let answerTimer = 0
watch(
  () => [pickerOpen.value, devices.target, !!(target.value && target.value.state)],
  ([open, d, known]) => {
    clearTimeout(answerTimer)
    answerTimer = 0
    if (!open || !d || known) return
    answerTimer = setTimeout(() => {
      const x = deviceOf(d)
      if (devices.target === d && x && !x.state) eng.backHere('silent', x.name)
    }, ANSWER_WAIT)
  }
)

function add() {
  openPair('door')
}
function manage() {
  close()
  router.push({ name: 'Settings', query: { pane: 'devices' } })
}
function close() {
  pickerOpen.value = false
}

// --- Focus and placing ------------------------------------------------------------------------

function firstButton() {
  return box.value ? box.value.querySelector('.dvp-act, .dvp-toggle, .dvp-foot-btn, .dvp-alone-add') : null
}
// A button that went away with what it did (control became stop): the focus
// stays in here, for a keyboard or a remote.
watch(
  () => [devices.target, devices.moving, pulling.value],
  () => {
    if (!pickerOpen.value || !box.value || box.value.contains(document.activeElement)) return
    const first = firstButton()
    if (first) first.focus({ preventScroll: true })
    else box.value.focus({ preventScroll: true })
  },
  { flush: 'post' }
)

function onBoxKey(e) {
  trapTab(e, box.value)
}

// Escape, and a phone's back, close it (a question asked over it first).
function onKey(e) {
  if (e.key !== 'Escape' || document.querySelector('.cm-layer, .dlg-layer, [role="alertdialog"], .pd-layer')) return
  e.preventDefault()
  e.stopPropagation()
  close()
}
function onLine() {
  online.value = navigator.onLine !== false
}
function placeIt() {
  const r = pickerAnchor.value ? pickerAnchor.value.getBoundingClientRect() : null
  const width = Math.min(400, window.innerWidth - 16)
  const right = r ? Math.max(8, window.innerWidth - r.right - 40) : 16
  const bottom = r ? Math.max(8, window.innerHeight - r.top + 10) : 96
  place.value = {
    right: `${Math.min(right, window.innerWidth - width - 8)}px`,
    bottom: `${bottom}px`,
    width: `${width}px`,
    maxHeight: `${Math.max(240, window.innerHeight - bottom - 8)}px`,
  }
}
function unlisten() {
  window.removeEventListener('keydown', onKey, true)
  window.removeEventListener('online', onLine)
  window.removeEventListener('offline', onLine)
  window.removeEventListener('resize', placeIt)
}

let giveBack = null
watch(
  pickerOpen,
  async (open) => {
    unlisten()
    if (!open) {
      const back = giveBack
      giveBack = null
      back?.()
      return
    }
    giveBack = rememberFocus()
    devices.note = null
    onLine()
    window.addEventListener('keydown', onKey, true)
    window.addEventListener('online', onLine)
    window.addEventListener('offline', onLine)
    window.addEventListener('resize', placeIt)
    await nextTick()
    placeIt()
    // A remote has only the focus to go by: it starts on the first choice.
    const first = document.documentElement.classList.contains('is-tv') ? firstButton() : null
    if (first) first.focus({ preventScroll: true })
    else if (box.value) box.value.focus({ preventScroll: true })
  },
  // Fetched the first time it opens (App.vue), and so already open then.
  { immediate: true }
)
onBeforeUnmount(() => {
  unlisten()
  clearTimeout(answerTimer)
})
</script>

<style scoped>
.dvp-layer {
  position: fixed;
  inset: 0;
  z-index: 1040;
}
.dvp {
  position: fixed;
  display: flex;
  flex-direction: column;
  max-height: calc(100vh - 110px);
  padding-bottom: 4px;
  overflow-y: auto;
  overscroll-behavior: contain;
  outline: none;
  border-radius: 18px;
}
.dvp-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 8px 6px 16px;
}
.dvp-title {
  font-size: 16px;
  font-weight: 700;
}

/* --- Where the music is: the song's own colour, and a slow light behind it,
   moved by transform and opacity alone. White words: --tone is dark enough
   for them on any cover, in either theme. */
.dvp-main {
  flex-shrink: 0;
}
.dvp-hero {
  position: relative;
  isolation: isolate;
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 0 12px 8px;
  padding: 12px;
  overflow: hidden;
  border-radius: 16px;
  background: rgb(var(--tone, 38 40 48));
  color: #fff;
}
.dvp-hero::before {
  content: '';
  position: absolute;
  inset: -20%;
  z-index: -1;
  background: radial-gradient(60% 75% at 18% 35%, rgb(var(--glow, 96 100 116) / 0.75), transparent 72%);
  opacity: 0.7;
}
.dvp-hero.is-playing::before,
.dvp-hero.is-moving::before {
  animation: dvp-breathe 3.4s ease-in-out infinite alternate;
  will-change: transform, opacity;
}
@keyframes dvp-breathe {
  from {
    opacity: 0.55;
    transform: scale(0.94);
  }
  to {
    opacity: 1;
    transform: scale(1.1);
  }
}
.dvp-hero.is-none,
.dvp-hero.is-idle,
.dvp-hero.is-connecting {
  background: rgb(var(--c-tint) / 0.06);
  color: rgb(var(--c-fg));
}
.dvp-hero.is-none::before,
.dvp-hero.is-idle::before,
.dvp-hero.is-connecting::before {
  display: none;
}
.dvp-art {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 64px;
  height: 64px;
  overflow: hidden;
  border-radius: 10px;
  background: rgb(var(--c-tint) / 0.08);
  box-shadow: 0 6px 16px rgb(0 0 0 / 0.32);
}
.dvp-hero.is-none .dvp-art,
.dvp-hero.is-idle .dvp-art,
.dvp-hero.is-connecting .dvp-art {
  box-shadow: none;
  color: rgb(var(--c-fg) / 0.66);
}
.dvp-art img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  animation: dvp-in 0.3s ease both;
}
@keyframes dvp-in {
  from {
    opacity: 0;
    transform: scale(1.06);
  }
}
.dvp-hero-words {
  flex: 1;
  min-width: 0;
}
.dvp-where {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12.5px;
  font-weight: 700;
  line-height: 1.3;
}
.dvp-where-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dvp-eq {
  flex-shrink: 0;
}
.dvp-eq span {
  background: currentColor;
}
.dvp-song {
  margin-top: 3px;
  overflow: hidden;
  font-size: 15px;
  font-weight: 700;
  line-height: 1.3;
  letter-spacing: -0.005em;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dvp-artist {
  margin-top: 1px;
  overflow: hidden;
  opacity: 0.82;
  font-size: 12.5px;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dvp-hero.is-none .dvp-artist {
  white-space: normal;
}
.dvp-toggle {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 44px;
  height: 44px;
  border-radius: 999px;
  background: #fff;
  color: #101014;
}
.dvp-toggle:focus-visible {
  outline-color: #fff;
}
.dvp-bar {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 3px;
  background: rgb(255 255 255 / 0.18);
}
.dvp-bar span {
  display: block;
  height: 100%;
  background: #fff;
  transform-origin: left;
  transition: transform 0.25s linear;
}
.dvp-volume {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 36px;
  margin: 0 22px 6px;
  color: rgb(var(--c-fg) / 0.75);
}
.dvp-vol-slider {
  flex: 1;
}

/* --- The devices ------------------------------------------------------------------ */
.dvp-side {
  min-width: 0;
}
.dvp-band {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin: 2px 12px 6px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.06);
  color: rgb(var(--c-fg) / 0.82);
  font-size: 12.5px;
  line-height: 1.4;
}
.dvp-band.is-warn {
  background: rgb(var(--c-warn) / 0.14);
  color: rgb(var(--c-fg));
}
.dvp-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 0 8px;
}
.dvp-item {
  padding: 8px 8px;
  border-radius: 14px;
}
.dvp-item.is-current {
  background: rgb(var(--c-accent) / 0.1);
  box-shadow: inset 0 0 0 1px rgb(var(--c-accent) / 0.32);
}
.dvp-row {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.dvp-icon {
  position: relative;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  flex-shrink: 0;
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg) / 0.82);
}
.dvp-item.is-current .dvp-icon,
.dvp-item.is-playing .dvp-icon {
  background: rgb(var(--c-accent) / 0.16);
  color: rgb(var(--c-accent));
}
.dvp-dot {
  position: absolute;
  right: -2px;
  bottom: -2px;
  width: 12px;
  height: 12px;
  border: 2px solid rgb(var(--c-elev));
  border-radius: 999px;
  background: rgb(var(--c-accent));
}
.dvp-item.is-paused .dvp-dot,
.dvp-item.is-openApp .dvp-dot {
  background: rgb(var(--c-warn));
}
.dvp-item.is-room .dvp-dot {
  background: rgb(var(--c-fg) / 0.6);
}
.dvp-item.is-away .dvp-dot {
  background: rgb(var(--c-elev));
  box-shadow: inset 0 0 0 1.5px rgb(var(--c-fg) / 0.45);
}
.dvp-item.is-moving .dvp-dot,
.dvp-item.is-connecting .dvp-dot {
  animation: dvp-blink 1s ease-in-out infinite alternate;
}
@keyframes dvp-blink {
  from {
    opacity: 0.35;
  }
}
.dvp-words {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}
.dvp-name {
  overflow: hidden;
  font-size: 14px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dvp-line {
  overflow: hidden;
  color: rgb(var(--c-fg) / 0.68);
  font-size: 12.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dvp-item.is-playing .dvp-line {
  color: rgb(var(--c-fg) / 0.86);
}
.dvp-item.is-away .dvp-icon {
  color: rgb(var(--c-fg) / 0.55);
}
.dvp-item.is-away .dvp-name {
  color: rgb(var(--c-fg) / 0.78);
}
.dvp-row-eq {
  flex-shrink: 0;
}
.dvp-pill {
  flex-shrink: 0;
}
.dvp-acts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 8px 0 2px 52px;
}
.dvp-act {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  padding: 0 12px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg));
  font-size: 12.5px;
  font-weight: 600;
  white-space: nowrap;
}
.dvp-act:hover {
  background: rgb(var(--c-tint) / 0.13);
}
.dvp-act.is-main {
  background: rgb(var(--c-accent) / 0.16);
  color: rgb(var(--c-accent));
}
.dvp-act.is-main:hover {
  background: rgb(var(--c-accent) / 0.24);
}
.dvp-act.is-solid,
.dvp-act.is-solid:hover {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
.dvp-act[aria-disabled='true'] {
  opacity: 0.6;
  cursor: default;
}
.dvp-act.is-wait {
  opacity: 1;
}
[data-mode='light'] .dvp-act.is-main:not(.is-solid) {
  background: rgb(var(--c-accent) / 0.12);
}
.dvp-group {
  margin: 10px 18px 2px;
  color: rgb(var(--c-fg) / 0.66);
  font-size: 12px;
  font-weight: 600;
}
.dvp-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 8px 0 2px 52px;
  color: rgb(var(--c-fg) / 0.88);
  font-size: 12.5px;
  line-height: 1.4;
  animation: dvp-note-in 0.2s ease both;
}
.dvp-note.is-loose {
  margin: 6px 18px;
}
.dvp-note-icon {
  margin-top: 1px;
  color: rgb(var(--c-warn));
}
[data-mode='light'] .dvp-note-icon {
  color: rgb(var(--c-danger));
}
@keyframes dvp-note-in {
  from {
    opacity: 0;
    transform: translateY(-3px);
  }
}
.dvp-alone {
  margin: 8px 18px 10px;
}
.dvp-alone-title {
  font-size: 13.5px;
  font-weight: 600;
}
.dvp-alone-text {
  margin-top: 2px;
  color: rgb(var(--c-fg) / 0.68);
  font-size: 12.5px;
  line-height: 1.4;
}
.dvp-alone-add {
  margin-top: 10px;
}
.dvp-foot {
  position: sticky;
  bottom: -4px;
  z-index: 1;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px;
  margin-top: 6px;
  padding: 6px 10px 4px;
  border-top: 1px solid rgb(var(--c-tint) / 0.08);
  background: rgb(var(--c-elev));
}

/* --- A finger's size wherever a finger is what presses. */
@media (pointer: coarse) {
  .dvp-act,
  .dvp-close,
  .dvp-foot-btn {
    min-height: 44px;
  }
  .dvp-close {
    min-width: 44px;
  }
  .dvp-alone-add {
    min-height: 44px;
  }
}

/* A phone: a sheet from the bottom, its rows a finger's size. */
.dvp-layer.is-sheet {
  background: rgb(0 0 0 / 0.5);
  animation: dvp-fade 0.22s ease both;
}
@keyframes dvp-fade {
  from {
    opacity: 0;
  }
}
.dvp.is-sheet {
  left: 0;
  right: 0;
  bottom: 0;
  max-width: 640px;
  max-height: 88dvh;
  margin: 0 auto;
  padding-bottom: 0;
  border-radius: 24px 24px 0 0;
  animation: dvp-up 0.32s cubic-bezier(0.05, 0.7, 0.1, 1) both;
}
.dvp.is-sheet .dvp-foot {
  bottom: 0;
  padding-bottom: calc(6px + var(--inset-bottom, env(safe-area-inset-bottom, 0px)));
}
.dvp.is-sheet .dvp-title {
  font-size: 18px;
}
.dvp.is-sheet .dvp-art {
  width: 72px;
  height: 72px;
}
.dvp.is-sheet .dvp-close,
.dvp.is-sheet .dvp-foot-btn,
.dvp.is-sheet .dvp-act {
  min-height: 44px;
}
.dvp.is-sheet .dvp-close {
  min-width: 44px;
}
@keyframes dvp-up {
  from {
    transform: translateY(100%);
  }
}
.dvp-grab {
  display: block;
  flex-shrink: 0;
  width: 36px;
  height: 4px;
  margin: 10px auto 0;
  border-radius: 999px;
  background: rgb(var(--c-fg) / 0.3);
}

/* A phone on its side: two panes, the music on the left, the devices beside
   it, rather than one tall list in a slot of a screen. */
@media (max-height: 480px) {
  .dvp.is-sheet {
    display: grid;
    grid-template-columns: minmax(240px, 2fr) 3fr;
    grid-template-rows: auto 1fr auto;
    grid-template-areas:
      'head side'
      'main side'
      'foot side';
    max-width: 780px;
    max-height: 94dvh;
    overflow: hidden;
    border-radius: 20px 20px 0 0;
  }
  .dvp.is-sheet .dvp-grab {
    display: none;
  }
  .dvp.is-sheet .dvp-head {
    grid-area: head;
  }
  .dvp.is-sheet .dvp-main {
    grid-area: main;
    min-height: 0;
    overflow-y: auto;
  }
  .dvp.is-sheet .dvp-side {
    grid-area: side;
    min-height: 0;
    padding-top: 10px;
    overflow-y: auto;
    overscroll-behavior: contain;
  }
  .dvp.is-sheet .dvp-foot {
    grid-area: foot;
    margin-top: 0;
    padding-top: 2px;
    border-top: 0;
  }
  .dvp.is-sheet .dvp-art {
    width: 52px;
    height: 52px;
  }
  .dvp.is-sheet .dvp-hero {
    gap: 10px;
    padding: 10px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .dvp.is-sheet,
  .dvp-layer.is-sheet,
  .dvp-hero.is-playing::before,
  .dvp-hero.is-moving::before,
  .dvp-art img,
  .dvp-note {
    animation: none;
  }
}
</style>
