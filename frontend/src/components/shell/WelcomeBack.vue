<template>
  <!-- Back from the owner's pause: a moment of joy that asks nothing. The
       confetti falls through the window without catching a click, the card
       goes by itself (not while the pointer or the focus is on it), and the
       music that was playing is a press away. -->
  <div class="wb" :class="{ 'is-calm': calm, 'is-leaving': leaving, 'is-compact': ui.isCompact.value }">
    <div v-if="!calm" class="wb-confetti" aria-hidden="true">
      <i v-for="p in pieces" :key="p.id" class="wb-bit" :class="p.shape" :style="p.style" />
    </div>
    <section
      ref="card"
      class="wb-card"
      role="status"
      aria-live="polite"
      :aria-label="t('welcomeBack.title')"
      @mouseenter="hold(true)"
      @mouseleave="hold(false)"
      @focusin="hold(true)"
      @focusout="hold(false)"
      @keydown.esc.stop="close"
    >
      <div class="wb-hands" aria-hidden="true">
        <span class="wb-spark is-a" /><span class="wb-spark is-b" /><span class="wb-spark is-c" />
        <Icon icon="ph:hands-clapping-fill" class="wb-hands-icon" />
      </div>
      <div class="wb-words">
        <p class="wb-eyebrow">{{ t('welcomeBack.eyebrow') }}</p>
        <h2 class="wb-title">{{ t('welcomeBack.title') }}</h2>
        <p class="wb-line" dir="auto">{{ line }}</p>
        <div class="wb-acts">
          <button v-if="canResume" class="btn-accent btn-pill press wb-go" @click="resume">
            <Icon icon="ph:play-fill" class="h-4 w-4" />{{ t('welcomeBack.resume') }}
          </button>
          <button class="press wb-ok" :class="{ 'is-main': !canResume }" @click="close">{{ t('welcomeBack.go') }}</button>
        </div>
      </div>
      <button class="wb-close" :title="t('common.dismiss')" :aria-label="t('common.dismiss')" @click="close">
        <Icon icon="ph:x" class="h-4 w-4" />
      </button>
      <span class="wb-time" :style="{ animationDuration: `${STAY}ms`, animationPlayState: held ? 'paused' : 'running' }" aria-hidden="true" />
    </section>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Icon } from '@iconify/vue'
import { celebration, dismissCelebration, ownerWords } from '/src/model/control'
import { wasPlaying } from '/src/model/gate'
import { usePlayer } from '/src/model/player'
import { useUi } from '/src/model/ui'
import { useI18n } from '/src/i18n'

// The welcome back after the owner's pause (model/control.js decides when:
// once per welcome the owner sent, else once per pause that ended). The
// owner's own words when they sent some, Dannify's otherwise; confetti and
// a short, soft round of applause made on the spot (nothing is fetched).
// Calm and silent for whoever asks the system for less motion.

const STAY = 9000

const { t } = useI18n()
const player = usePlayer()
const ui = useUi()
const card = ref(null)
const held = ref(false)
const leaving = ref(false)

const calm = (() => {
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
})()

const line = computed(() => ownerWords(celebration.value && celebration.value.text) || t('welcomeBack.line'))
const canResume = computed(() => wasPlaying.value && !!player.currentTrack.value && !player.isPlaying.value)

const COLOURS = ['#3BEA80', '#9BFF3C', '#1CD3B0', '#7DF79A', '#FFD166', '#FF7AA2', '#8EC5FF', '#FFFFFF']
const SHAPES = ['is-rect', 'is-rect', 'is-round', 'is-strip']
const pieces = Array.from({ length: 72 }, (_, id) => {
  const side = id % 2 ? 1 : -1
  const spread = 8 + Math.random() * 46
  const style = {
    '--x': `${side * spread}vw`,
    '--up': `${-(8 + Math.random() * 22)}vh`,
    '--fall': `${48 + Math.random() * 50}vh`,
    '--turn': `${(Math.random() * 2 - 1) * 900}deg`,
    '--size': `${6 + Math.random() * 6}px`,
    background: COLOURS[id % COLOURS.length],
    animationDelay: `${Math.random() * 260}ms`,
    animationDuration: `${2200 + Math.random() * 1600}ms`,
  }
  return { id, shape: SHAPES[id % SHAPES.length], style }
})

// --- The applause, made here -------------------------------------------------
// A two-note chime, then claps: short bursts of noise, each through its own
// band of the spectrum, thick in the middle and thinning out. Quiet, under
// the music's own volume, and nothing at all when Dannify is muted or the
// page may not make a sound.
function applaud() {
  const volume = player.isMuted.value ? 0 : Number(player.volume.value)
  if (!(volume > 0)) return
  const Context = window.AudioContext || window.webkitAudioContext
  if (!Context) return
  let ctx
  try {
    ctx = new Context()
  } catch {
    return
  }
  const run = () => {
    if (ctx.state !== 'running') {
      ctx.close().catch(() => {})
      return
    }
    const level = 0.18 * Math.min(1, volume)
    const out = ctx.createGain()
    out.gain.value = level
    out.connect(ctx.destination)
    const start = ctx.currentTime + 0.05
    for (const [at, freq] of [
      [0, 1046.5],
      [0.11, 1568],
    ]) {
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.type = 'sine'
      osc.frequency.value = freq
      gain.gain.setValueAtTime(0.0001, start + at)
      gain.gain.exponentialRampToValueAtTime(0.5, start + at + 0.012)
      gain.gain.exponentialRampToValueAtTime(0.0001, start + at + 0.9)
      osc.connect(gain).connect(out)
      osc.start(start + at)
      osc.stop(start + at + 1)
    }
    const noise = ctx.createBuffer(1, Math.floor(ctx.sampleRate * 0.25), ctx.sampleRate)
    const data = noise.getChannelData(0)
    for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1
    const claps = 64
    for (let i = 0; i < claps; i += 1) {
      // Spread over about 1.8 s, most of them early: a burst, then the last few.
      const when = start + 0.18 + Math.pow(Math.random(), 1.6) * 1.8
      const swell = Math.sin(Math.min(1, (when - start) / 1.9) * Math.PI) * 0.8 + 0.2
      const source = ctx.createBufferSource()
      source.buffer = noise
      const band = ctx.createBiquadFilter()
      band.type = 'bandpass'
      band.frequency.value = 900 + Math.random() * 1800
      band.Q.value = 0.7 + Math.random() * 0.9
      const gain = ctx.createGain()
      const peak = (0.35 + Math.random() * 0.4) * swell
      gain.gain.setValueAtTime(0.0001, when)
      gain.gain.exponentialRampToValueAtTime(peak, when + 0.003)
      gain.gain.exponentialRampToValueAtTime(0.0001, when + 0.04 + Math.random() * 0.06)
      source.connect(band).connect(gain).connect(out)
      source.start(when, Math.random() * 0.15, 0.12)
    }
    setTimeout(() => ctx.close().catch(() => {}), 2800)
  }
  if (ctx.state === 'running') run()
  else Promise.resolve(ctx.resume && ctx.resume()).then(run, () => ctx.close().catch(() => {}))
}

// --- Going -----------------------------------------------------------------------
let timer = 0
let left = STAY
let since = 0
function countdown() {
  clearTimeout(timer)
  since = Date.now()
  timer = setTimeout(close, left)
}
function hold(on) {
  if (on === held.value) return
  held.value = on
  if (on) {
    clearTimeout(timer)
    left = Math.max(1500, left - (Date.now() - since))
  } else countdown()
}

function close() {
  if (leaving.value) return
  leaving.value = true
  clearTimeout(timer)
  setTimeout(dismissCelebration, calm ? 0 : 320)
}

function resume() {
  player.play()
  close()
}

function onVisible() {
  if (document.visibilityState === 'visible') start()
}

let started = false
function start() {
  if (started || document.visibilityState === 'hidden') return
  started = true
  document.removeEventListener('visibilitychange', onVisible)
  countdown()
  if (document.hasFocus()) applaud()
}

onMounted(() => {
  // Out of sight when the pause ended (a window put away, a phone in a
  // pocket): the moment waits until it can be seen.
  if (document.visibilityState === 'hidden') document.addEventListener('visibilitychange', onVisible)
  else start()
})
onBeforeUnmount(() => {
  clearTimeout(timer)
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<style scoped>
.wb {
  position: fixed;
  inset: 0;
  /* Over everything that may come back with it (the tour, a question),
     for the few seconds it stays; it never takes a click from them. */
  z-index: 1350;
  pointer-events: none;
  overflow: hidden;
}
.wb-confetti {
  position: absolute;
  top: calc(var(--titlebar-h, 44px) + var(--inset-top, 0px) + 70px);
  left: 50%;
  width: 0;
  height: 0;
}
.wb-bit {
  position: absolute;
  top: 0;
  left: 0;
  width: var(--size);
  height: calc(var(--size) * 0.55);
  border-radius: 2px;
  opacity: 0;
  animation-name: wb-burst;
  animation-timing-function: cubic-bezier(0.15, 0.6, 0.35, 1);
  animation-fill-mode: forwards;
  will-change: transform, opacity;
}
.wb-bit.is-round {
  height: var(--size);
  border-radius: 50%;
}
.wb-bit.is-strip {
  width: calc(var(--size) * 0.35);
  height: calc(var(--size) * 1.6);
}
@keyframes wb-burst {
  0% {
    opacity: 1;
    transform: translate(0, 0) rotate(0) scale(0.4);
  }
  22% {
    opacity: 1;
    transform: translate(calc(var(--x) * 0.55), var(--up)) rotate(calc(var(--turn) * 0.3)) scale(1);
  }
  80% {
    opacity: 1;
  }
  100% {
    opacity: 0;
    transform: translate(var(--x), var(--fall)) rotate(var(--turn)) scale(0.9);
  }
}

.wb-card {
  position: absolute;
  top: calc(var(--titlebar-h, 44px) + var(--inset-top, 0px) + 18px);
  left: 50%;
  display: flex;
  width: min(460px, calc(100% - 32px));
  align-items: flex-start;
  gap: 14px;
  padding: 18px 44px 20px 18px;
  overflow: hidden;
  border-radius: 22px;
  border: 1px solid rgb(var(--c-accent) / 0.35);
  background:
    radial-gradient(120% 140% at 0% 0%, rgb(var(--c-accent) / 0.22), transparent 60%),
    rgb(var(--c-panel, 18 18 22) / 0.96);
  color: rgb(var(--c-fg));
  box-shadow:
    0 24px 60px rgb(0 0 0 / 0.45),
    0 0 0 1px rgb(255 255 255 / 0.04) inset;
  backdrop-filter: blur(18px);
  pointer-events: auto;
  transform: translateX(-50%);
  animation: wb-in 0.7s cubic-bezier(0.18, 1.3, 0.4, 1) both;
}
.wb.is-leaving .wb-card {
  animation: wb-out 0.3s ease-in forwards;
}
.wb.is-leaving .wb-confetti {
  opacity: 0;
  transition: opacity 0.3s ease;
}
@keyframes wb-in {
  from {
    opacity: 0;
    transform: translate(-50%, -24px) scale(0.92);
  }
}
@keyframes wb-out {
  to {
    opacity: 0;
    transform: translate(-50%, -12px) scale(0.97);
  }
}
.wb-hands {
  position: relative;
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 52px;
  height: 52px;
  border-radius: 16px;
  background: rgb(var(--c-accent) / 0.16);
  color: rgb(var(--c-accent));
}
.wb-hands-icon {
  width: 30px;
  height: 30px;
  animation: wb-clap 0.42s ease-in-out 0.35s 5;
  transform-origin: 50% 80%;
}
@keyframes wb-clap {
  50% {
    transform: scale(0.82) rotate(-8deg);
  }
}
.wb-spark {
  position: absolute;
  width: 3px;
  height: 9px;
  border-radius: 2px;
  background: rgb(var(--c-accent));
  opacity: 0;
  animation: wb-spark 0.42s ease-out 0.35s 5;
}
.wb-spark.is-a {
  top: 2px;
  left: 50%;
}
.wb-spark.is-b {
  top: 10px;
  right: 4px;
  transform: rotate(45deg);
}
.wb-spark.is-c {
  top: 10px;
  left: 4px;
  transform: rotate(-45deg);
}
@keyframes wb-spark {
  40% {
    opacity: 1;
  }
  100% {
    opacity: 0;
    translate: 0 -5px;
  }
}
.wb-words {
  min-width: 0;
  flex: 1;
}
.wb-eyebrow {
  font-size: 11.5px;
  font-weight: 800;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: rgb(var(--c-accent));
}
.wb-title {
  margin-top: 2px;
  font-size: 20px;
  font-weight: 850;
  line-height: 1.2;
  letter-spacing: -0.015em;
}
.wb-line {
  margin-top: 4px;
  font-size: 14px;
  line-height: 1.45;
  color: rgb(var(--c-fg) / 0.75);
  white-space: pre-line;
}
.wb-acts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}
.wb-go {
  min-height: 38px;
  gap: 6px;
  padding: 0 16px;
  font-size: 14px;
}
.wb-ok {
  min-height: 38px;
  padding: 0 14px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 650;
  color: rgb(var(--c-fg) / 0.85);
  background: rgb(var(--c-tint) / 0.08);
}
.wb-ok:hover {
  background: rgb(var(--c-tint) / 0.14);
}
.wb-ok.is-main {
  color: rgb(var(--c-accent-fg, 0 0 0));
  background: rgb(var(--c-accent));
}
.wb-close {
  position: absolute;
  top: 10px;
  right: 10px;
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.6);
}
.wb-close:hover {
  background: rgb(var(--c-tint) / 0.1);
  color: rgb(var(--c-fg));
}
/* How long it stays: a thin line running out along the foot. */
.wb-time {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 3px;
  background: rgb(var(--c-accent) / 0.7);
  transform-origin: left;
  animation: wb-time linear forwards;
}
@keyframes wb-time {
  to {
    transform: scaleX(0);
  }
}
/* A phone: under the system's bar, where its own top bar is. */
.wb.is-compact .wb-card {
  top: calc(var(--inset-top, 0px) + 12px);
}
.wb.is-compact .wb-confetti {
  top: calc(var(--inset-top, 0px) + 60px);
}
@media (max-width: 520px) {
  .wb-card {
    padding: 16px 40px 18px 16px;
    gap: 12px;
  }
  .wb-hands {
    width: 44px;
    height: 44px;
    border-radius: 14px;
  }
  .wb-title {
    font-size: 18px;
  }
}
/* Less motion asked for: the card simply appears, and nothing flies. */
.wb.is-calm .wb-card,
.wb.is-calm .wb-hands-icon,
.wb.is-calm .wb-spark {
  animation: none;
}
.wb.is-calm .wb-time {
  display: none;
}
@media (prefers-reduced-motion: reduce) {
  .wb-card,
  .wb-hands-icon,
  .wb-spark,
  .wb-bit {
    animation: none !important;
  }
  .wb-bit {
    display: none;
  }
}
</style>
