import { computed } from 'vue'
import { curveDb, fitBands, headroomDb, shapeFilters } from '/src/model/eqDesign'
import {
  correctionNow,
  eq,
  eqMath,
  half,
  headphones,
  keepPitch,
  rate,
  reverb,
  setEq,
  setHeadphones,
  setKeepPitch,
  setReverb,
  setSpeed,
  speed,
} from '/src/model/player/mixer'

// What only the sound panel needs (components/sound/, shell/SoundPanel.vue),
// fetched with it rather than at start: bass and treble, the headphones'
// switch, the remixes, and the curves the graph draws. The settings
// themselves, and how they reach the sound, are mixer.js's.

// The panel draws with this module's arithmetic, which is mixer.js's too
// once it has arrived.
eqMath()

/** Bass or treble ('bass' | 'treble'), -12 to +12 dB. */
export function setEqTone(which, db) {
  if (which === 'bass' || which === 'treble') setEq({ ...eq.value, on: true, [which]: half(db) })
}

export function setHeadphonesOn(on) {
  if (headphones.value) setHeadphones({ ...headphones.value, on: !!on })
}
/** The correction moved onto the equalizer's own bands, to change by hand;
 *  the correction itself then goes off, so it is not heard twice. */
export function headphonesToBands() {
  const hp = headphones.value
  if (!hp) return
  setHeadphonesOn(false)
  setEq({ ...eq.value, on: true, preset: 'custom', gains: fitBands(hp.filters, rate()), bass: 0, treble: 0 })
}

const shape = () => (eq.value.on ? shapeFilters(eq.value, rate()) : [])
/** The pre-amp "Auto" picks: just enough room for the biggest boost. */
export const autoPreamp = () => headroomDb([...shape(), ...correctionNow()], rate())
/** The equalizer's own curve (bass, bands, treble) at `freqs`, in dB. */
export const shapeCurve = (freqs) => curveDb(shape(), freqs, rate())
/** The headphones' correction apart from it. */
export const headphonesCurve = (freqs) => curveDb(correctionNow(), freqs, rate())

// Whether this window can keep the pitch at another speed at all (every
// current engine can; an old WebKit only under its own name).
const media = typeof HTMLMediaElement !== 'undefined' ? HTMLMediaElement.prototype : {}
export const canKeepPitch = 'preservesPitch' in media || 'webkitPreservesPitch' in media

// The remixes: a speed, whether the pitch goes with it, and a room.
export const REMIXES = {
  normal: [1, true, 0],
  slowed: [0.85, false, 0.4],
  nightcore: [1.25, false, 0],
  spedUp: [1.15, false, 0],
  hall: [1, true, 0.3],
}
export function setRemix(name) {
  const r = REMIXES[name]
  if (!r) return
  setSpeed(r[0])
  setKeepPitch(r[1])
  setReverb(r[2])
}
/** Which remix the speed, pitch and room add up to, or 'custom'. */
export const remix = computed(() => {
  const found = Object.entries(REMIXES).find(
    ([, [s, k, r]]) => Math.abs(speed.value - s) < 0.01 && (s === 1 || keepPitch.value === k) && Math.abs(reverb.value - r) < 0.01
  )
  return found ? found[0] : 'custom'
})
