<template>
  <!-- The equalizer, drawn and played with: the music's spectrum as it plays,
       the curve the filters make of it (it passes through every handle), the
       headphones' correction as a dashed line, and a handle on each band.
       A mouse takes a handle, or anywhere in its column; double-click sets
       it to 0 dB, the wheel nudges it. A finger takes the band nearest to it
       wherever it lands and moves it from where it was. With the graph
       focused, Left and Right pick a band and Up and Down move it. The row
       underneath does the same with buttons. -->
  <div class="eqg-box">
    <div
      ref="wrap"
      class="eqg"
      :class="{ 'is-off': !on, 'is-dragging': dragging >= 0 }"
      tabindex="0"
      role="group"
      :aria-label="t('settings.equalizer')"
      @pointerdown="onDown"
      @pointermove="onMove"
      @pointerup="onUp"
      @pointercancel="onUp"
      @pointerleave="hover = -1"
      @dblclick="onDouble"
      @wheel.prevent="onWheel"
      @keydown="onKey"
    >
      <canvas ref="canvas" class="eqg-canvas" aria-hidden="true" />
      <div v-if="tip" class="eqg-tip" :style="{ left: `${tip.x}px`, top: `${tip.y}px` }">
        {{ tip.text }}
      </div>
    </div>
    <div class="eqg-step">
      <button class="eqg-btn" :aria-label="t('player.previous')" @click="pick(-1)">
        <Icon icon="ph:caret-left-bold" class="h-4 w-4" />
      </button>
      <span class="eqg-now" aria-live="polite">
        <b>{{ hz(EQ_BANDS[at]) }}</b>
        {{ db(gains[at]) }}
      </span>
      <button class="eqg-btn" :aria-label="t('player.next')" @click="pick(1)">
        <Icon icon="ph:caret-right-bold" class="h-4 w-4" />
      </button>
      <span class="eqg-gap" />
      <button class="eqg-btn" :aria-label="`${hz(EQ_BANDS[at])} −0.5 dB`" @click="nudge(at, -0.5)">
        <Icon icon="ph:minus-bold" class="h-4 w-4" />
      </button>
      <button class="eqg-btn" :aria-label="`${hz(EQ_BANDS[at])} +0.5 dB`" @click="nudge(at, 0.5)">
        <Icon icon="ph:plus-bold" class="h-4 w-4" />
      </button>
    </div>
    <p v-if="correction" class="eqg-legend">
      <span class="eqg-dash" aria-hidden="true" />{{ t('audio.dashed') }}
    </p>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { Icon } from '@iconify/vue'
import { usePlayer } from '/src/model/player'
import { headphonesCurve, shapeCurve } from '/src/model/player/soundMore'
import { EQ_BANDS, EQ_MIN, EQ_MAX } from '/src/model/eqDesign'
import { useI18n } from '/src/i18n'
import { haptic } from '/src/desktop/bridge'

const props = defineProps({
  on: { type: Boolean, default: true },
  gains: { type: Array, default: () => [] },
  // Whether to draw the live spectrum behind (the mixer, not Settings).
  live: { type: Boolean, default: true },
  // Whether the headphones' correction is on, and drawn too.
  correction: { type: Boolean, default: false },
  // Redraw when any of these change (bass, treble).
  extra: { type: Array, default: () => [] },
})
const emit = defineEmits(['band'])

const { t } = useI18n()
const player = usePlayer()
const wrap = ref(null)
const canvas = ref(null)
const hover = ref(-1)
const dragging = ref(-1)
// The band the row underneath works on: the last one touched.
const at = ref(8)
// A finger moves a band from where it was, by how far it goes, so taking
// hold of it does not first jump it to under the finger.
let grab = null
// The last tap, for a double-tap: no double-click comes once a touch is
// held for a drag.
let lastTap = { i: -1, at: 0 }
const DOUBLE_TAP_MS = 350

const PAD_X = 16
const PAD_TOP = 14
const PAD_BOTTOM = 22
const F_MIN = 20
const F_MAX = 20000
const POINTS = 200
const LABELS = [25, 63, 160, 400, 1000, 2500, 6300, 16000]
const freqs = Array.from({ length: POINTS }, (_, i) => F_MIN * Math.pow(F_MAX / F_MIN, i / (POINTS - 1)))
let spectrumBuf = null
let size = { w: 0, h: 0 }
let frame = 0
let lastDraw = 0
let resize = null

const gain = (i) => Number(props.gains[i]) || 0
const hz = (f) => (f >= 1000 ? `${f / 1000} kHz` : `${f} Hz`)
const db = (v) => {
  const n = Number(v) || 0
  return `${n > 0 ? '+' : ''}${n.toFixed(1)} dB`
}
const xOf = (f) => PAD_X + (Math.log(f / F_MIN) / Math.log(F_MAX / F_MIN)) * (size.w - PAD_X * 2)
const yOf = (v) => PAD_TOP + ((EQ_MAX - Math.max(EQ_MIN, Math.min(EQ_MAX, v))) / (EQ_MAX - EQ_MIN)) * (size.h - PAD_TOP - PAD_BOTTOM)
const dbOf = (y) => EQ_MAX - ((y - PAD_TOP) / (size.h - PAD_TOP - PAD_BOTTOM)) * (EQ_MAX - EQ_MIN)
const snap = (v) => Math.max(EQ_MIN, Math.min(EQ_MAX, Math.round(v * 2) / 2))

const tip = computed(() => {
  const i = dragging.value >= 0 ? dragging.value : hover.value
  if (i < 0 || !size.w) return null
  return { x: xOf(EQ_BANDS[i]), y: yOf(gain(i)) - 30, text: `${hz(EQ_BANDS[i])}  ${db(gain(i))}` }
})

function draw(now = performance.now()) {
  const c = canvas.value
  if (!c || !wrap.value) return
  lastDraw = now
  const w = wrap.value.clientWidth
  const h = wrap.value.clientHeight
  size = { w, h }
  const dpr = window.devicePixelRatio || 1
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
    c.width = Math.round(w * dpr)
    c.height = Math.round(h * dpr)
  }
  // Colours from where the graph is, read once a frame: the cover-tinted
  // theme changes them while the music plays.
  const css = getComputedStyle(wrap.value)
  const colour = (name, alpha = 1) => `rgb(${css.getPropertyValue(name).trim() || css.getPropertyValue('--c-elev').trim()} / ${alpha})`
  const g = c.getContext('2d')
  g.setTransform(dpr, 0, 0, dpr, 0, 0)
  g.clearRect(0, 0, w, h)

  // Grid: 0 dB and ±6, ±12.
  g.lineWidth = 1
  for (const v of [12, 6, 0, -6, -12]) {
    g.strokeStyle = colour('--c-tint', v === 0 ? 0.16 : 0.06)
    g.beginPath()
    g.moveTo(PAD_X, Math.round(yOf(v)) + 0.5)
    g.lineTo(w - PAD_X, Math.round(yOf(v)) + 0.5)
    g.stroke()
  }
  g.fillStyle = colour('--c-fg', 0.42)
  g.font = '600 9.5px system-ui, sans-serif'
  g.textAlign = 'center'
  for (const f of LABELS) g.fillText(f >= 1000 ? `${f / 1000}k` : String(f), xOf(f), h - 6)
  g.textAlign = 'left'
  g.fillText('+12', 2, yOf(12) + 3)
  g.fillText('-12', 2, yOf(-12) + 3)

  // The music, as it plays.
  if (props.live && player.isPlaying.value) {
    const info = player.spectrumInfo()
    if (info.bins) {
      if (!spectrumBuf || spectrumBuf.length !== info.bins) spectrumBuf = new Float32Array(info.bins)
      if (player.spectrum(spectrumBuf)) {
        const nyquist = info.sampleRate / 2
        const grad = g.createLinearGradient(0, PAD_TOP, 0, h - PAD_BOTTOM)
        grad.addColorStop(0, colour('--c-accent', 0.3))
        grad.addColorStop(1, colour('--c-accent', 0.02))
        g.beginPath()
        g.moveTo(PAD_X, h - PAD_BOTTOM)
        for (let s = 0; s <= 120; s++) {
          const f = F_MIN * Math.pow(F_MAX / F_MIN, s / 120)
          const bin = Math.min(info.bins - 1, Math.round((f / nyquist) * info.bins))
          const level = Math.max(0, Math.min(1, (spectrumBuf[bin] + 100) / 80))
          g.lineTo(xOf(f), h - PAD_BOTTOM - level * (h - PAD_TOP - PAD_BOTTOM))
        }
        g.lineTo(w - PAD_X, h - PAD_BOTTOM)
        g.closePath()
        g.fillStyle = grad
        g.fill()
      }
    }
  }

  // The headphones' correction, dashed.
  if (props.correction) {
    const fix = headphonesCurve(freqs)
    g.beginPath()
    freqs.forEach((f, i) => (i ? g.lineTo(xOf(f), yOf(fix[i])) : g.moveTo(xOf(f), yOf(fix[i]))))
    g.setLineDash([4, 4])
    g.strokeStyle = colour('--c-fg', 0.5)
    g.lineWidth = 1.5
    g.stroke()
    g.setLineDash([])
  }

  // The curve the filters make, with what it lifts and cuts filled in.
  const curve = props.on ? shapeCurve(freqs) : new Float32Array(POINTS)
  if (props.on) {
    const zero = yOf(0)
    const fill = g.createLinearGradient(0, PAD_TOP, 0, h - PAD_BOTTOM)
    fill.addColorStop(0, colour('--c-accent', 0.3))
    fill.addColorStop(0.5, colour('--c-accent', 0.05))
    fill.addColorStop(1, colour('--c-accent', 0.3))
    g.beginPath()
    g.moveTo(xOf(freqs[0]), zero)
    freqs.forEach((f, i) => g.lineTo(xOf(f), yOf(curve[i])))
    g.lineTo(xOf(freqs[POINTS - 1]), zero)
    g.closePath()
    g.fillStyle = fill
    g.fill()
  }
  g.beginPath()
  freqs.forEach((f, i) => (i ? g.lineTo(xOf(f), yOf(curve[i])) : g.moveTo(xOf(f), yOf(curve[i]))))
  g.strokeStyle = colour(props.on ? '--c-accent' : '--c-fg', props.on ? 1 : 0.35)
  g.lineWidth = 2.25
  g.lineJoin = 'round'
  g.stroke()

  // The handles; the one the row works on is ringed.
  EQ_BANDS.forEach((f, i) => {
    const active = i === dragging.value || i === hover.value
    const x = xOf(f)
    const y = yOf(gain(i))
    g.beginPath()
    g.arc(x, y, active ? 7.5 : 5.5, 0, Math.PI * 2)
    g.fillStyle = props.on ? colour('--c-accent') : colour('--c-fg', 0.4)
    g.fill()
    g.lineWidth = 2
    g.strokeStyle = colour('--eqg-surface')
    g.stroke()
    if (i === at.value) {
      g.beginPath()
      g.arc(x, y, active ? 11 : 9.5, 0, Math.PI * 2)
      g.lineWidth = 1.5
      g.strokeStyle = colour(props.on ? '--c-accent' : '--c-fg', 0.55)
      g.stroke()
    }
  })
}

// Redrawn while the music plays (for the spectrum), or once after a change.
function loop(now) {
  frame = 0
  if (now - lastDraw >= 33) draw(now) // about 30 a second is plenty
  if (props.live && player.isPlaying.value && document.visibilityState === 'visible') frame = requestAnimationFrame(loop)
}
function redraw() {
  if (frame) return
  frame = requestAnimationFrame((now) => {
    frame = 0
    draw(now)
    if (props.live && player.isPlaying.value) frame = requestAnimationFrame(loop)
  })
}

// The band whose column *e* is in, and how close to its handle.
function nearest(e) {
  const r = wrap.value.getBoundingClientRect()
  const x = e.clientX - r.left
  const y = e.clientY - r.top
  let best = 0
  for (let i = 1; i < EQ_BANDS.length; i++) {
    if (Math.abs(xOf(EQ_BANDS[i]) - x) < Math.abs(xOf(EQ_BANDS[best]) - x)) best = i
  }
  const near = Math.hypot(xOf(EQ_BANDS[best]) - x, yOf(gain(best)) - y)
  const column = (size.w - PAD_X * 2) / (EQ_BANDS.length - 1)
  return { i: best, y, near, inColumn: Math.abs(xOf(EQ_BANDS[best]) - x) < column / 2 }
}

function set(i, v) {
  at.value = i
  emit('band', i, snap(v))
}
function nudge(i, by) {
  set(i, gain(i) + by)
}
function pick(by) {
  at.value = (at.value + by + EQ_BANDS.length) % EQ_BANDS.length
}

function onDown(e) {
  if (e.button !== 0) return
  const hit = nearest(e)
  const touch = e.pointerType !== 'mouse'
  if (!touch && !hit.inColumn && hit.near > 16) return
  e.preventDefault()
  at.value = hit.i
  if (touch) {
    if (lastTap.i === hit.i && e.timeStamp - lastTap.at < DOUBLE_TAP_MS) {
      lastTap = { i: -1, at: 0 }
      set(hit.i, 0)
      haptic('confirm')
      return
    }
    lastTap = { i: hit.i, at: e.timeStamp }
    grab = { y: hit.y, db: gain(hit.i) }
  } else {
    grab = null
  }
  wrap.value.setPointerCapture(e.pointerId)
  dragging.value = hit.i
  if (!grab) set(hit.i, dbOf(hit.y))
}
function onMove(e) {
  if (dragging.value >= 0) {
    const y = e.clientY - wrap.value.getBoundingClientRect().top
    set(dragging.value, grab ? grab.db + dbOf(y) - dbOf(grab.y) : dbOf(y))
    return
  }
  if (e.pointerType !== 'mouse') return
  const hit = nearest(e)
  hover.value = hit.inColumn || hit.near < 16 ? hit.i : -1
}
function onUp(e) {
  if (dragging.value < 0) return
  try {
    wrap.value.releasePointerCapture(e.pointerId)
  } catch {
    // released already
  }
  dragging.value = -1
}
function onDouble(e) {
  const hit = nearest(e)
  if (hit.inColumn) set(hit.i, 0)
}
function onWheel(e) {
  const hit = nearest(e)
  nudge(hit.inColumn ? hit.i : at.value, e.deltaY < 0 ? 0.5 : -0.5)
}
function onKey(e) {
  const keys = { ArrowLeft: () => pick(-1), ArrowRight: () => pick(1), ArrowUp: () => nudge(at.value, 0.5), ArrowDown: () => nudge(at.value, -0.5) }
  if (keys[e.key]) {
    e.preventDefault()
    e.stopPropagation()
    keys[e.key]()
  } else if (e.key === '0' || e.key === 'Delete') {
    set(at.value, 0)
  }
}

watch(() => [props.on, props.correction, ...props.gains, ...props.extra], () => {
  // The filters glide to the new setting: draw for a moment while they do.
  const until = performance.now() + 400
  const glide = (now) => {
    draw(now)
    if (now < until) requestAnimationFrame(glide)
  }
  requestAnimationFrame(glide)
})
watch([hover, dragging, at], redraw)
watch(() => player.isPlaying.value, redraw)

onMounted(() => {
  redraw()
  resize = new ResizeObserver(redraw)
  resize.observe(wrap.value)
})
onBeforeUnmount(() => {
  if (frame) cancelAnimationFrame(frame)
  if (resize) resize.disconnect()
})
</script>

<style scoped>
.eqg {
  position: relative;
  width: 100%;
  height: 180px;
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.04);
  cursor: crosshair;
  outline: none;
  /* A finger on the graph moves a band, not the page. */
  touch-action: none;
}
html.is-touch .eqg {
  height: 200px;
}
.eqg:focus-visible {
  box-shadow: 0 0 0 2px rgb(var(--c-accent) / 0.6);
}
.eqg.is-dragging {
  cursor: ns-resize;
}
.eqg.is-off {
  opacity: 0.55;
}
.eqg.is-off:hover {
  opacity: 0.75;
}
.eqg-canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}
.eqg-tip {
  position: absolute;
  z-index: 1;
  transform: translateX(-50%);
  padding: 3px 8px;
  border-radius: 6px;
  white-space: nowrap;
  pointer-events: none;
  font-size: 11px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  background: rgb(var(--c-elev));
  color: rgb(var(--c-fg));
  box-shadow: var(--shadow-pop);
}
.eqg-step {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 8px;
}
.eqg-now {
  min-width: 0;
  padding: 0 6px;
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.eqg-now b {
  margin-right: 4px;
  font-weight: 700;
  color: rgb(var(--c-fg));
}
.eqg-gap {
  flex: 1;
}
.eqg-btn {
  display: inline-grid;
  flex: none;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.8);
  background: rgb(var(--c-tint) / 0.06);
  transition: background-color 0.12s ease;
}
.eqg-btn:hover {
  background: rgb(var(--c-tint) / 0.12);
}
html.is-touch .eqg-btn {
  width: 44px;
  height: 44px;
}
.eqg-legend {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
  font-size: 11.5px;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.eqg-dash {
  flex: none;
  width: 18px;
  border-top: 2px dashed rgb(var(--c-fg) / 0.5);
}
</style>
