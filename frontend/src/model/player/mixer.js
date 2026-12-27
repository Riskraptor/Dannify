import { ref } from 'vue'
import { audio, cancelTransition, engine } from '/src/model/player/decks'
import { readStored, storeSetting } from '/src/model/player/state'
import { setPlaybackRate } from '/src/model/player/transport'

// --- The sound engine's settings: crossfade, gapless, the equalizer, the
// headphones' correction, the remixes' room, balance ---
//
// What the sound panel alone needs (bass and treble, the remixes, the
// curves it draws) is in soundMore.js, fetched with the panel. The
// equalizer's arithmetic (eqDesign.js) is fetched only once something is
// to be shaped: most people never turn the equalizer on.
const CROSSFADE_KEY = 'dannify-crossfade'
const GAPLESS_KEY = 'dannify-gapless'
const EQ_KEY = 'dannify-eq'
const EQ_USER_KEY = 'dannify-eq-user'
const HEADPHONES_KEY = 'dannify-headphones'
const REVERB_KEY = 'dannify-reverb'
const BANDS = 15
export const crossfade = ref(Math.max(0, Math.min(12, Number(readStored(CROSSFADE_KEY)) || 0)))
export const gapless = ref(readStored(GAPLESS_KEY) !== '0')

const num = (v, lo, hi) => Math.max(lo, Math.min(hi, Number(v) || 0))
export const half = (v) => Math.round(num(v, -12, 12) * 2) / 2
const zeros = () => Array(BANDS).fill(0)
const json = (key, fallback) => {
  try {
    return JSON.parse(readStored(key) || 'null') || fallback
  } catch {
    return fallback
  }
}

let math = null
let mathLoading = null
/** The equalizer's arithmetic, fetched the first time it is wanted. */
export function eqMath() {
  if (!mathLoading) {
    mathLoading = import('/src/model/eqDesign').then(
      (m) => {
        math = m
        upgrade()
        applyEq()
        return m
      },
      () => {
        // Asked again the next time it is wanted.
        mathLoading = null
        return null
      }
    )
  }
  return mathLoading
}

// Fifteen bands since 5.2. A setting saved with the ten there were before is
// read as the same curve on the new bands (eqDesign.fromLegacy), once the
// arithmetic is here, and kept that way.
const bandsOf = (gains) => (Array.isArray(gains) && (gains.length === BANDS || gains.length === 10) ? gains.map(half) : null)

function readEq() {
  const v = json(EQ_KEY, null)
  const gains = v && bandsOf(v.gains)
  if (!gains) return { on: false, preset: 'flat', gains: zeros(), preamp: 'auto', bass: 0, treble: 0 }
  const preamp = typeof v.preamp === 'number' && Number.isFinite(v.preamp) ? num(v.preamp, -12, 12) : 'auto'
  return { on: !!v.on, preset: String(v.preset || 'custom'), gains, preamp, bass: half(v.bass), treble: half(v.treble) }
}
export const eq = ref(readEq())

// Equalizer settings of the listener's own, by name.
const EQ_USER_MAX = 12
export const eqUserPresets = ref((() => {
  const v = json(EQ_USER_KEY, [])
  return (Array.isArray(v) ? v : [])
    .map((p) => p && p.name && { name: String(p.name), gains: bandsOf(p.gains), bass: half(p.bass), treble: half(p.treble) })
    .filter((p) => p && p.gains)
    .slice(0, EQ_USER_MAX)
})())

function upgrade() {
  const old = (g) => g.length === 10
  if (old(eq.value.gains)) setEq({ ...eq.value, gains: math.fromLegacy(eq.value.gains) })
  if (eqUserPresets.value.some((p) => old(p.gains))) {
    eqUserPresets.value = eqUserPresets.value.map((p) => (old(p.gains) ? { ...p, gains: math.fromLegacy(p.gains) } : p))
    storeSetting(EQ_USER_KEY, JSON.stringify(eqUserPresets.value))
  }
}

// --- The headphones' correction: a measured model's filters from AutoEq,
// kept here whole so it plays the same with no connection at all ---
const KINDS = ['peaking', 'lowshelf', 'highshelf']
function cleanFilters(list) {
  return (Array.isArray(list) ? list : [])
    .filter((x) => x && KINDS.includes(x.type) && x.f > 10 && x.f < 24000)
    .slice(0, 16)
    .map((x) => ({ type: x.type, f: Number(x.f), gain: num(x.gain, -30, 30), q: num(x.q, 0.05, 20) }))
}
const readHeadphones = (v = json(HEADPHONES_KEY, null)) => {
  const filters = v ? cleanFilters(v.filters) : []
  return filters.length ? { on: v.on !== false, name: String(v.name || '').slice(0, 120), source: String(v.source || '').slice(0, 80), filters } : null
}
export const headphones = ref(readHeadphones())
export const reverb = ref(num(readStored(REVERB_KEY), 0, 1))

export const rate = () => (engine && engine.sampleRate) || 48000
const shaping = () => eq.value.on || !!(headphones.value && headphones.value.on)
// The filters each stage plays now (the arithmetic is here by then).
export const shapeNow = () => (eq.value.on ? math.shapeFilters(eq.value, rate()) : [])
export const correctionNow = () => (headphones.value && headphones.value.on ? headphones.value.filters : [])

export function applyEq() {
  if (!engine) return
  engine.setReverb(reverb.value)
  if (shaping() && !math) {
    eqMath() // and applied once it is here
    return
  }
  const shape = math ? shapeNow() : []
  const fix = correctionNow()
  engine.setStage('headphones', fix)
  engine.setStage('eq', shape)
  // "Auto": just the room the biggest boost needs, so nothing clips.
  const pre = eq.value.preamp === 'auto' && math ? math.headroomDb([...shape, ...fix], rate()) : eq.value.preamp
  engine.setPreamp(shaping() ? Number(pre) || 0 : 0)
}
// Something to shape from the start: the arithmetic comes straight away.
if (shaping() || eq.value.gains.length === 10 || eqUserPresets.value.some((p) => p.gains.length === 10)) eqMath()

/** A new equalizer setting, kept and heard. */
export function setEq(next) {
  eq.value = next
  storeSetting(EQ_KEY, JSON.stringify(next))
  applyEq()
}
export function setEqEnabled(on) {
  setEq({ ...eq.value, on: !!on })
}
/** A sound by name, with its gains: the built-in ones are the panel's
 *  (model/eqPresets.js); "flat" and the listener's own need none. */
export function setEqPreset(name, gains) {
  const own = String(name).startsWith('user:') ? eqUserPresets.value.find((p) => 'user:' + p.name === name) : null
  const g = own ? own.gains : gains || (name === 'flat' ? zeros() : null)
  if (!Array.isArray(g) || g.length !== BANDS) return
  setEq({ ...eq.value, on: true, preset: name, gains: g.map(half), bass: own ? own.bass : 0, treble: own ? own.treble : 0 })
}
export function setEqBand(index, db) {
  if (index < 0 || index >= BANDS || eq.value.gains.length !== BANDS) return
  const gains = [...eq.value.gains]
  gains[index] = half(db)
  setEq({ ...eq.value, on: true, preset: 'custom', gains })
}
/** 'auto' (room for the biggest boost) or dB, -12 to +12. */
export function setEqPreamp(v) {
  setEq({ ...eq.value, preamp: v === 'auto' ? 'auto' : half(v) })
}
export function saveEqPreset(name) {
  const clean = String(name || '').trim().slice(0, 40)
  if (!clean) return false
  const list = eqUserPresets.value.filter((p) => p.name !== clean)
  const { gains, bass, treble } = eq.value
  list.unshift({ name: clean, gains: [...gains], bass, treble })
  eqUserPresets.value = list.slice(0, EQ_USER_MAX)
  storeSetting(EQ_USER_KEY, JSON.stringify(eqUserPresets.value))
  setEq({ ...eq.value, preset: 'user:' + clean })
  return true
}
export function deleteEqPreset(name) {
  eqUserPresets.value = eqUserPresets.value.filter((p) => p.name !== name)
  storeSetting(EQ_USER_KEY, JSON.stringify(eqUserPresets.value))
  if (eq.value.preset === 'user:' + name) setEq({ ...eq.value, preset: 'custom' })
}

/** A model's correction ({name, source, filters, on}), or null for none. */
export function setHeadphones(model) {
  headphones.value = model ? readHeadphones(model) : null
  storeSetting(HEADPHONES_KEY, JSON.stringify(headphones.value))
  applyEq()
}
/** How much of the remixes' room is heard, 0 to 1. */
export function setReverb(v) {
  reverb.value = Math.round(num(v, 0, 1) * 20) / 20
  storeSetting(REVERB_KEY, String(reverb.value))
  if (engine) engine.setReverb(reverb.value)
}

// Listening speed, kept between runs, and whether the pitch stays put.
const SPEED_KEY = 'dannify-speed'
const PITCH_KEY = 'dannify-keep-pitch'
export const speed = ref(Math.max(0.5, Math.min(2, Number(readStored(SPEED_KEY)) || 1)))
export const keepPitch = ref(readStored(PITCH_KEY) !== '0')
export function setSpeed(v) {
  speed.value = Math.max(0.5, Math.min(2, Math.round((Number(v) || 1) * 20) / 20))
  storeSetting(SPEED_KEY, String(speed.value))
  setPlaybackRate(speed.value)
}
export function setKeepPitch(on) {
  keepPitch.value = !!on
  storeSetting(PITCH_KEY, on ? '1' : '0')
  if (audio) {
    try {
      audio.preservesPitch = keepPitch.value
      if ('webkitPreservesPitch' in audio) audio.webkitPreservesPitch = keepPitch.value
    } catch {
      // not supported here
    }
  }
}
/** Back to the listener's own speed (after the lyrics editor's slow motion). */
export function restoreSpeed() {
  setPlaybackRate(speed.value)
}
/** The output's spectrum into `out` (dB per bin); false without the engine. */
export function spectrum(out) {
  return engine && typeof engine.spectrum === 'function' ? engine.spectrum(out) : false
}
export function spectrumInfo() {
  return engine ? { bins: engine.bins || 0, sampleRate: engine.sampleRate || 48000 } : { bins: 0, sampleRate: 48000 }
}
export function setCrossfade(seconds) {
  crossfade.value = Math.max(0, Math.min(12, Math.round(Number(seconds) || 0)))
  storeSetting(CROSSFADE_KEY, String(crossfade.value))
  cancelTransition()
}
export function setGapless(on) {
  gapless.value = !!on
  storeSetting(GAPLESS_KEY, on ? '1' : '0')
  cancelTransition()
}

// Balance and mono (the sound engine's; see audioEngine.js).
const BALANCE_KEY = 'dannify-balance'
const MONO_KEY = 'dannify-mono'
export const balance = ref(Math.max(-1, Math.min(1, Number(readStored(BALANCE_KEY)) || 0)))
export const mono = ref(readStored(MONO_KEY) === '1')
export function setBalance(v) {
  balance.value = Math.max(-1, Math.min(1, Math.round((Number(v) || 0) * 100) / 100))
  storeSetting(BALANCE_KEY, String(balance.value))
  if (engine) engine.setBalance(balance.value)
}
export function setMono(on) {
  mono.value = !!on
  storeSetting(MONO_KEY, on ? '1' : '0')
  if (engine) engine.setMono(mono.value)
}
/** The equalizer's curve at `freqs` (dB), from its settings: flat until the
 *  arithmetic is here (the panel draws with soundMore.js's own). */
export function eqCurve(freqs) {
  if (!math) eqMath()
  return eq.value.on && math ? math.curveDb(shapeNow(), freqs, rate()) : new Float32Array(freqs.length)
}
