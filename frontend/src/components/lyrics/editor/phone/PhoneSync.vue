<template>
  <!-- The step's own focus point: a tap that lifts the focus off a button
       lands here. -->
  <section class="ps" data-sync-home tabindex="-1" :aria-label="t('publish.step.sync')">
    <!-- Said once, the first time: the rest is learnt by doing. -->
    <p v-if="!tipSeen" class="ps-tip">
      <Icon icon="ph:hand-tap-bold" class="h-5 w-5 shrink-0" />
      <span class="flex-1">{{ t('publish.tipSync') }}</span>
      <button class="ps-tip-ok press" @click="seeTip">{{ t('publish.gotIt') }}</button>
    </p>

    <!-- Nothing timed yet: from the top, the one way to begin. -->
    <button v-if="!editor.timed.value" class="ps-start press" @click="session.playFromStart()">
      <Icon icon="ph:skip-back-fill" class="h-4 w-4" />
      {{ t('publish.fromStart') }}
    </button>

    <!-- The words as the lyrics screen shows them: the line to time large in
         the middle, those done above with their time, those to come below.
         A tap on a line times it next; holding it (or its ⋯) offers the rest. -->
    <ol ref="listEl" class="ps-lines" :aria-label="t('lyrics.title')">
      <li
        v-for="(line, i) in lines"
        :key="line._id"
        class="ps-line"
        :class="{
          'is-active': i === active,
          'is-sung': i === sung && i !== active,
          'is-timed': line.time != null,
          'is-error': quality[i] && quality[i].error,
        }"
        :data-index="i"
        @click="onLine(i)"
        @contextmenu.prevent="openLine($event, i)"
      >
        <!-- A line's time, tapped: put right by hand (LineTimeCard.vue). -->
        <button
          v-if="line.time != null"
          class="ps-time is-set press"
          data-time
          :aria-label="t('publish.time.changeOf', { time: formatShort(line.time) })"
          @click.stop="openTime(i)"
        >
          {{ formatShort(line.time) }}
        </button>
        <span v-else class="ps-time" data-time></span>
        <textarea
          v-if="editing === i"
          v-focus
          class="ps-edit"
          rows="2"
          dir="auto"
          :value="line.text"
          :aria-label="t('publish.editText')"
          @input="onInput(i, $event)"
          @keydown.enter.prevent="editor.stopEdit()"
          @blur="editor.editing.value === i && editor.stopEdit()"
          @click.stop
        ></textarea>
        <span v-else class="ps-text" dir="auto">{{ line.text || '♪' }}</span>
        <button v-if="i === active && editing !== i" class="ps-more press" :aria-label="t('publish.lineTools')" @click.stop="openLine($event, i)">
          <Icon icon="ph:dots-three-bold" class="h-5 w-5" />
        </button>
      </li>
    </ol>

    <!-- Everything a thumb needs, where it is. -->
    <div class="ps-dock">
      <div class="ps-progress">
        <div
          ref="scrubEl"
          class="ps-scrub"
          role="slider"
          tabindex="-1"
          :aria-label="t('publish.position')"
          aria-valuemin="0"
          :aria-valuemax="Math.round(duration)"
          :aria-valuenow="Math.round(now)"
          @pointerdown="onScrubDown"
        >
          <div class="ps-track"><div class="ps-fill" :style="{ width: progress + '%' }" /></div>
          <span v-for="tick in ticks" :key="tick.i" class="ps-tick" :style="{ left: tick.left + '%' }" />
        </div>
        <div class="ps-clock" data-time>
          <span>{{ formatShort(now) }}</span>
          <span class="ps-done">{{ t('publish.timedOf', { done: editor.timed.value, total: lines.length }) }}</span>
          <span>{{ formatShort(duration) }}</span>
        </div>
      </div>

      <div class="ps-ctrls">
        <button class="ps-ctrl press" :disabled="!editor.canUndo.value" :aria-label="plain(t('publish.undoHint'))" @click="editor.undo()">
          <Icon icon="ph:arrow-counter-clockwise-bold" class="h-5 w-5" />
        </button>
        <button class="ps-ctrl press" :aria-label="t('publish.back2')" @click="session.seekBy(-2)">
          <Icon icon="ph:skip-back-bold" class="h-5 w-5" />
          <span>2s</span>
        </button>
        <button class="ps-play press" :aria-label="playing ? t('player.pause') : t('player.play')" @click="togglePlay">
          <Icon :icon="playing ? 'ph:pause-fill' : 'ph:play-fill'" class="h-7 w-7" />
        </button>
        <button class="ps-ctrl press" :aria-label="t('publish.fwd2')" @click="session.seekBy(2)">
          <span>2s</span>
          <Icon icon="ph:skip-forward-bold" class="h-5 w-5" />
        </button>
        <button class="ps-rate press" :aria-label="t('publish.playbackSpeed')" @click="nextRate">{{ rateLabel }}</button>
      </div>

      <!-- The one thing this step is about: stamped as the finger lands,
           never moving under it, and the line just timed set a little
           earlier or later beside it. -->
      <div class="ps-pad">
        <button class="ps-nudge press" :aria-label="t('publish.earlier')" @click="nudgeLast(-NUDGE_STEP)">
          <Icon icon="ph:minus-bold" class="h-4 w-4" />
          <span>0.1s</span>
        </button>
        <button class="ps-tap" @pointerdown.prevent="stampNow" @click="onTapClick">
          <Icon icon="ph:hand-tap-bold" class="h-6 w-6" />
          <span>{{ t('publish.tapNow') }}</span>
        </button>
        <button class="ps-nudge press" :aria-label="t('publish.later')" @click="nudgeLast(NUDGE_STEP)">
          <Icon icon="ph:plus-bold" class="h-4 w-4" />
          <span>0.1s</span>
        </button>
      </div>

      <button class="btn-accent btn-pill press ps-next" :disabled="!s.canReview.value" @click="s.goPhase(REVIEW)">
        <template v-if="s.canReview.value">
          {{ t('publish.next.review') }}
          <Icon icon="ph:arrow-right-bold" class="h-4 w-4" />
        </template>
        <template v-else>{{ t('publish.needTimed', { count: remaining }) }}</template>
      </button>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, inject, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { LYRICS_EDITOR, REVIEW } from '/src/model/lyrics/useLyricsSubmit'
import { NUDGE_STEP } from '/src/model/lyrics/timing'
import { formatShort } from '/src/model/lyrics/lrc'
import { openContextMenu } from '/src/model/contextMenu'
import { haptic } from '/src/desktop/bridge'

const RATES = [1, 0.75, 0.5]
const TIP_KEY = 'dn.lyricsSyncTip'

const { t } = useI18n()
const { s, session, player, timeCard } = inject(LYRICS_EDITOR)
const editor = s.editor

const listEl = ref(null)
const scrubEl = ref(null)
const lines = computed(() => editor.lines.value)
const active = computed(() => editor.active.value)
const sung = computed(() => session.sung.value)
const editing = computed(() => editor.editing.value)
const quality = computed(() => editor.quality.value)
const playing = computed(() => player.isPlaying.value)
const now = computed(() => player.currentTime.value || 0)
const duration = computed(() => player.duration.value || 0)
const rate = computed(() => player.playbackRate.value || 1)
const rateLabel = computed(() => `${Math.round(rate.value * 100) / 100}×`)
const progress = computed(() => (duration.value ? Math.min(100, Math.max(0, (now.value / duration.value) * 100)) : 0))
const remaining = computed(() => Math.max(0, s.needTimed.value - editor.timed.value))
const ticks = computed(() =>
  duration.value
    ? lines.value
        .map((l, i) => ({ i, left: l.time != null ? (l.time / duration.value) * 100 : null }))
        .filter((x) => x.left != null && x.left >= 0 && x.left <= 100)
    : []
)

// ─── The tip, once ───
function readTip() {
  try {
    return localStorage.getItem(TIP_KEY) === '1'
  } catch {
    return false
  }
}
const tipSeen = ref(readTip())
function seeTip() {
  tipSeen.value = true
  try {
    localStorage.setItem(TIP_KEY, '1')
  } catch {
    // shown again next time
  }
}

// ─── The line in hand, kept in the middle ───
function centre(smooth) {
  const box = listEl.value
  const row = box?.querySelector(`.ps-line[data-index="${active.value}"]`)
  if (!box || !row) return
  box.scrollTo({ top: Math.max(0, row.offsetTop - box.clientHeight / 2 + row.offsetHeight / 2), behavior: smooth ? 'smooth' : 'auto' })
}
watch([active, () => session.reveal.value], () => nextTick(() => centre(true)))
onMounted(() => nextTick(() => centre(false)))

// ─── Timing ───
function stampNow() {
  session.stamp()
  haptic('tap')
}
// A click with no pointer behind it (a keyboard's Enter): the pointer's own
// press has stamped already.
function onTapClick(e) {
  if (e.detail === 0) stampNow()
}
// The line just timed: the one in hand if it has its time, else the one
// before it (a tap moves on to the next line, still untimed).
function nudgeLast(delta) {
  const at = active.value
  const here = lines.value[at]
  const i = here && here.time != null ? at : at - 1
  const line = lines.value[i]
  if (!line || line.time == null) return
  if (i !== at) editor.setActive(i)
  session.nudge(delta)
  if (i !== at) editor.setActive(at)
  haptic('tick')
}
// Play from where the song is; from the top when it has played to its end
// (timing there stamped every line at the last second).
function togglePlay() {
  if (!playing.value && duration.value && now.value >= duration.value - 0.5) session.playFromStart()
  else player.toggle()
}
function nextRate() {
  const at = RATES.findIndex((r) => Math.abs(r - rate.value) < 0.01)
  session.setRate(RATES[(at + 1) % RATES.length])
}

// ─── A line ───
function onLine(i) {
  if (editing.value === i) return
  session.select(i)
}
const vFocus = {
  mounted(el) {
    el.focus({ preventScroll: true })
    el.setSelectionRange(el.value.length, el.value.length)
  },
}
// One line is one line: a line break typed or pasted becomes a space.
function onInput(i, e) {
  const text = e.target.value
  editor.setText(i, text.includes('\n') ? text.replace(/\s*\n\s*/g, ' ') : text)
}
// The computer's words name its keys ("Add a line below (or press Enter)"):
// a phone's sheet says what the item does, no more.
function plain(text) {
  const bare = String(text || '').replace(/\s*\([^)]*\)\s*$/, '')
  return bare ? bare.charAt(0).toUpperCase() + bare.slice(1) : bare
}
// One line's time by hand; with `rest`, the lines after it move along.
function openTime(i, rest = false) {
  session.select(i)
  timeCard.value = { index: i, rest }
}
function openLine(e, i) {
  const line = lines.value[i]
  if (!line) return
  session.select(i)
  openContextMenu(e, [
    { sheetHead: { title: line.text || '♪', sub: line.time != null ? formatShort(line.time) : t('publish.lineOf', { n: i + 1, total: lines.value.length }) } },
    line.time != null && { label: plain(t('publish.playFromHere')), icon: 'ph:play-fill', action: () => session.playFrom(i) },
    line.time != null && { label: t('publish.time.change'), icon: 'ph:clock-clockwise-bold', action: () => openTime(i) },
    line.time != null &&
      i < lines.value.length - 1 && { label: t('publish.time.moveRest'), icon: 'ph:arrows-down-up-bold', action: () => openTime(i, true) },
    { label: plain(t('publish.loopLine')), icon: 'ph:repeat-bold', checked: session.loopIndex.value === i, action: () => session.toggleLoop(i) },
    { label: plain(t('publish.editText')), icon: 'ph:pencil-simple-bold', action: () => editor.startEdit(i) },
    { label: plain(t('publish.addLineBelow')), icon: 'ph:plus-bold', action: () => session.insertBelow(i) },
    { label: plain(t('publish.deleteLine')), icon: 'ph:trash-bold', danger: true, action: () => session.remove(i) },
    // Every time taken off, to time the song again from nothing (undo brings
    // them back).
    editor.timed.value > 0 && { label: t('publish.clearTimes'), icon: 'ph:clock-counter-clockwise-bold', danger: true, action: () => session.clearAll() },
  ])
}

// ─── The song's place, dragged ───
function scrubAt(clientX) {
  const rect = scrubEl.value?.getBoundingClientRect()
  if (!rect || !rect.width || !duration.value) return
  session.seekTo(duration.value * Math.max(0, Math.min(1, (clientX - rect.left) / rect.width)))
}
let stopDrag = null
function onScrubDown(e) {
  scrubAt(e.clientX)
  const move = (ev) => scrubAt(ev.clientX)
  const up = () => stopDrag?.()
  stopDrag = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', up)
    stopDrag = null
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', up)
}
onBeforeUnmount(() => stopDrag?.())
</script>

<style scoped>
.ps {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  outline: none;
}
.ps-tip {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0 16px 8px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgb(var(--c-accent) / 0.1);
  font-size: 13px;
  line-height: 1.45;
}
.ps-start {
  display: inline-flex;
  align-self: center;
  align-items: center;
  gap: 8px;
  height: 40px;
  margin-bottom: 4px;
  padding: 0 18px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.1);
  font-size: 14px;
  font-weight: 700;
}
.ps-tip svg {
  color: rgb(var(--c-accent));
}
.ps-tip-ok {
  flex-shrink: 0;
  font-weight: 700;
  color: rgb(var(--c-accent));
}
/* The lyrics screen's look: big, left-aligned, the line in hand bright. */
.ps-lines {
  position: relative;
  min-height: 0;
  flex: 1;
  margin: 0;
  padding: 0 16px;
  overflow-y: auto;
  list-style: none;
  scrollbar-width: none;
}
/* Room above the first line and below the last, so either can come to the
   middle: as content that scrolls, not padding, which the column could not
   shrink below and which pushed the buttons off the foot of the screen. */
.ps-lines::before,
.ps-lines::after {
  content: '';
  display: block;
  height: 26vh;
}
.ps-lines::-webkit-scrollbar {
  display: none;
}
.ps-line {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr) auto;
  align-items: baseline;
  gap: 4px;
  padding: 8px 0;
  font-size: 19px;
  font-weight: 700;
  line-height: 1.3;
  color: rgb(var(--c-fg) / 0.35);
  transition:
    color 0.2s ease,
    font-size 0.2s ease;
}
.ps-line.is-timed {
  color: rgb(var(--c-fg) / 0.55);
}
.ps-line.is-sung .ps-text {
  color: rgb(var(--c-accent));
}
.ps-line.is-active {
  font-size: 25px;
  color: rgb(var(--c-fg));
}
.ps-line.is-error .ps-time {
  color: rgb(var(--c-danger));
}
.ps-time {
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.45);
}
/* A time is a button: a finger's room to tap it, and a hint of a field. */
.ps-time.is-set {
  justify-self: start;
  margin: -6px 0 -6px -6px;
  padding: 6px;
  border-radius: 8px;
  text-decoration: underline dotted rgb(var(--c-fg) / 0.3);
  text-underline-offset: 3px;
}
.ps-time.is-set:active {
  background: rgb(var(--c-tint) / 0.1);
}
.ps-line.is-active .ps-time {
  color: rgb(var(--c-accent));
}
.ps-text {
  overflow-wrap: anywhere;
}
.ps-edit {
  width: 100%;
  resize: none;
  padding: 6px 8px;
  border-radius: 10px;
  border: 1px solid rgb(var(--c-accent) / 0.6);
  background: rgb(var(--c-tint) / 0.05);
  color: rgb(var(--c-fg));
  font: inherit;
  outline: none;
}
.ps-more {
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  align-self: center;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.7);
}
.ps-dock {
  display: flex;
  flex-shrink: 0;
  flex-direction: column;
  gap: 8px;
  padding: 8px 16px 12px;
  border-top: 1px solid rgb(var(--c-tint) / 0.08);
  background: rgb(var(--c-panel));
}
.ps-scrub {
  position: relative;
  display: flex;
  align-items: center;
  height: 22px;
  touch-action: none;
}
.ps-track {
  width: 100%;
  height: 4px;
  overflow: hidden;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.14);
}
.ps-fill {
  height: 100%;
  background: rgb(var(--c-fg));
}
.ps-tick {
  position: absolute;
  top: 50%;
  width: 2px;
  height: 10px;
  margin: -5px 0 0 -1px;
  border-radius: 1px;
  background: rgb(var(--c-accent));
  pointer-events: none;
}
.ps-clock {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.6);
}
.ps-done {
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.8);
}
.ps-ctrls {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.ps-ctrl {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
  min-width: 48px;
  height: 48px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  color: rgb(var(--c-fg) / 0.85);
}
.ps-ctrl:disabled {
  opacity: 0.35;
}
.ps-ctrl:active {
  background: rgb(var(--c-tint) / 0.1);
}
.ps-play {
  display: grid;
  place-items: center;
  width: 60px;
  height: 60px;
  border-radius: 999px;
  background: rgb(var(--c-fg));
  color: rgb(var(--c-panel));
}
.ps-rate {
  min-width: 52px;
  height: 36px;
  padding: 0 12px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.08);
  font-size: 13px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.ps-pad {
  display: flex;
  align-items: stretch;
  gap: 8px;
}
.ps-tap {
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 72px;
  border-radius: 22px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
  font-size: 17px;
  font-weight: 800;
  touch-action: manipulation;
  transition: transform 0.08s ease;
}
.ps-tap:active {
  transform: scale(0.97);
}
.ps-nudge {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  width: 60px;
  border-radius: 16px;
  background: rgb(var(--c-tint) / 0.08);
  font-size: 12px;
  font-weight: 700;
  color: rgb(var(--c-fg) / 0.85);
  touch-action: manipulation;
}
.ps-next {
  height: 46px;
  justify-content: center;
  font-size: 15px;
}
.ps-next:disabled {
  opacity: 1;
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg) / 0.6);
}
</style>
