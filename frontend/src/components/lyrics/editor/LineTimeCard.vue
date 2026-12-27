<template>
  <!-- One line's time, put right by hand: typed, nudged a tenth or a whole
       second, or taken from where the song is; and, switched on, every line
       after it moved the same way (a verse that comes in late). On a phone
       it comes up from the bottom; on a computer, over the editor's foot. -->
  <transition name="ltc">
    <div v-if="card && line" class="ltc-layer" :class="{ 'is-phone': phone }" @mousedown.self="done">
      <section class="ltc" role="dialog" :aria-label="t('publish.time.title')" @keydown.esc.stop.prevent="done">
        <header class="ltc-head">
          <div class="min-w-0 flex-1">
            <p class="ltc-eyebrow">{{ t('publish.time.lineN', { n: card.index + 1 }) }}</p>
            <p class="ltc-words" dir="auto">{{ line.text || '♪' }}</p>
          </div>
          <button class="icon-btn is-round press" :title="t('common.close')" :aria-label="t('common.close')" @click="done">
            <Icon icon="ph:x-bold" class="h-4 w-4" />
          </button>
        </header>

        <div class="ltc-time">
          <button class="ltc-step press" :aria-label="t('publish.time.earlier', { s: 1 })" :disabled="!timed" @click="nudge(-1)">−1s</button>
          <button class="ltc-step press" :aria-label="t('publish.time.earlier', { s: 0.1 })" :disabled="!timed" @click="nudge(-0.1)">−0.1</button>
          <input
            ref="field"
            v-model="typed"
            class="ltc-field"
            type="text"
            inputmode="decimal"
            spellcheck="false"
            :placeholder="BLANK_STAMP"
            :aria-label="t('publish.time.field')"
            :aria-invalid="bad ? 'true' : undefined"
            @keydown.enter.prevent="commit"
            @blur="commit"
          />
          <button class="ltc-step press" :aria-label="t('publish.time.later', { s: 0.1 })" :disabled="!timed" @click="nudge(0.1)">+0.1</button>
          <button class="ltc-step press" :aria-label="t('publish.time.later', { s: 1 })" :disabled="!timed" @click="nudge(1)">+1s</button>
        </div>
        <p v-if="bad" class="ltc-note is-bad">{{ t('publish.time.notATime') }}</p>
        <p v-else-if="order" class="ltc-note is-warn">
          <Icon icon="ph:warning-bold" class="h-4 w-4 shrink-0" />
          {{ order }}
        </p>

        <div class="ltc-acts">
          <button class="btn btn-pill press" @click="fromSong">
            <Icon icon="ph:timer-bold" class="h-4 w-4" />
            {{ t('publish.time.fromSong', { time: formatLrcTime(now) }) }}
          </button>
          <button class="btn btn-pill press" :disabled="!timed" @click="hear">
            <Icon icon="ph:play-fill" class="h-4 w-4" />
            {{ t('publish.playFromHere') }}
          </button>
        </div>

        <!-- The lines after it, moved along. Said with how many, so a whole
             song is not moved without knowing. -->
        <label v-if="after > 0" class="ltc-rest">
          <span class="min-w-0 flex-1">
            <span class="ltc-rest-title">{{ t('publish.time.rest') }}</span>
            <span class="ltc-rest-text">{{ t('publish.time.restText', { count: after }) }}</span>
          </span>
          <input v-model="card.rest" type="checkbox" class="switch" />
        </label>

        <button class="btn-accent btn-pill press ltc-done" @click="done">{{ t('publish.time.done') }}</button>
      </section>
    </div>
  </transition>
</template>

<script setup>
import { ref, computed, inject, watch, nextTick } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { useUi } from '/src/model/ui'
import { haptic } from '/src/desktop/bridge'
import { LYRICS_EDITOR } from '/src/model/lyrics/useLyricsSubmit'
import { formatLrcTime, parseTypedTime, BLANK_STAMP } from '/src/model/lyrics/lrc'

const { t } = useI18n()
const ui = useUi()
const { s, session, player, timeCard: card } = inject(LYRICS_EDITOR)
const editor = s.editor
const phone = computed(() => ui.isCompact.value)

const field = ref(null)
const typed = ref('')
const bad = ref(false)

const line = computed(() => (card.value ? editor.lines.value[card.value.index] : null))
const timed = computed(() => !!line.value && line.value.time != null)
const now = computed(() => player.currentTime.value || 0)
// How many timed lines come after it, the ones the switch would move.
const after = computed(() =>
  card.value ? editor.lines.value.slice(card.value.index + 1).filter((l) => l.time != null).length : 0
)
// Earlier than the line before it, or later than the one after: shown out
// of order, and said so.
const order = computed(() => {
  const q = card.value ? editor.quality.value[card.value.index] : null
  return q && q.error ? t('publish.time.outOfOrder') : ''
})

function show() {
  typed.value = timed.value ? formatLrcTime(line.value.time) : ''
  bad.value = false
}
watch(
  () => [card.value && card.value.index, line.value && line.value.time],
  show,
  { immediate: true }
)
watch(
  () => card.value && card.value.index,
  async (i) => {
    if (i == null) return
    await nextTick()
    // Not on a phone: the keyboard would cover the buttons it came for.
    if (!phone.value) field.value?.focus({ preventScroll: true })
  },
  { immediate: true }
)

function moveTo(seconds) {
  const i = card.value.index
  if (!timed.value || !card.value.rest) editor.setTime(i, seconds)
  else editor.shift(i, seconds - line.value.time, { rest: true })
}

function nudge(delta) {
  if (!timed.value) return
  editor.shift(card.value.index, delta, { rest: card.value.rest })
  haptic('tick')
}

function commit() {
  if (!card.value) return
  const text = typed.value.trim()
  if (!text || (timed.value && text === formatLrcTime(line.value.time))) {
    bad.value = false
    return
  }
  const seconds = parseTypedTime(text)
  if (seconds == null) {
    bad.value = true
    return
  }
  bad.value = false
  moveTo(seconds)
}

function fromSong() {
  moveTo(now.value)
  haptic('confirm')
}

function hear() {
  session.playFrom(card.value.index)
}

function done() {
  commit()
  if (bad.value) return
  card.value = null
}
</script>

<style scoped>
.ltc-layer {
  position: absolute;
  inset: 0;
  z-index: 20;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  padding: 16px;
  background: rgb(0 0 0 / 0.25);
}
.ltc-layer.is-phone {
  padding: 0;
  background: rgb(0 0 0 / 0.45);
}
.ltc {
  display: grid;
  /* One column that never grows past the card: a text field's own width
     pushed the card off a phone's screen. */
  grid-template-columns: minmax(0, 1fr);
  width: min(460px, 100%);
  gap: 12px;
  padding: 16px;
  border-radius: 16px;
  border: 1px solid rgb(var(--c-tint) / 0.1);
  background: rgb(var(--c-elev));
  box-shadow: var(--shadow-pop);
}
.is-phone .ltc {
  width: 100%;
  border-radius: 20px 20px 0 0;
  border-width: 1px 0 0;
  padding: 18px 16px calc(16px + var(--inset-bottom, 0px));
}
.ltc-head {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}
.ltc-eyebrow {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: rgb(var(--c-accent));
}
.ltc-words {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 16px;
  font-weight: 700;
}
.ltc-time {
  display: grid;
  grid-template-columns: auto auto minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 6px;
}
.ltc-step {
  height: 44px;
  min-width: 48px;
  padding: 0 8px;
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.08);
  font-size: 13px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.ltc-step:disabled {
  opacity: 0.4;
}
.ltc-field {
  width: 100%;
  height: 52px;
  min-width: 0;
  border-radius: 12px;
  border: 1.5px solid rgb(var(--c-tint) / 0.14);
  background: rgb(var(--c-panel));
  color: rgb(var(--c-fg));
  font-size: 22px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  text-align: center;
  outline: none;
}
.ltc-field:focus {
  border-color: rgb(var(--c-accent));
}
.ltc-field[aria-invalid='true'] {
  border-color: rgb(var(--c-danger));
}
.ltc-note {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
}
.ltc-note.is-bad {
  color: rgb(var(--c-danger));
}
.ltc-note.is-warn {
  color: rgb(var(--c-fg) / 0.75);
}
.ltc-note.is-warn svg {
  color: rgb(var(--c-warn));
}
.ltc-acts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.ltc-acts .btn {
  flex: 1 1 auto;
  justify-content: center;
  height: 40px;
}
.ltc-rest {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.06);
  cursor: pointer;
}
.ltc-rest-title {
  display: block;
  font-size: 14px;
  font-weight: 600;
}
.ltc-rest-text {
  display: block;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.6);
}
.ltc-done {
  height: 46px;
  justify-content: center;
  font-size: 15px;
}
.ltc-enter-active,
.ltc-leave-active {
  transition: opacity 0.18s ease;
}
.ltc-enter-active .ltc,
.ltc-leave-active .ltc {
  transition: transform 0.24s var(--ease-out);
}
.ltc-enter-from,
.ltc-leave-to {
  opacity: 0;
}
.ltc-enter-from .ltc,
.ltc-leave-to .ltc {
  transform: translateY(24px);
}
@media (prefers-reduced-motion: reduce) {
  .ltc-enter-active .ltc,
  .ltc-leave-active .ltc {
    transition: none;
  }
}
</style>
