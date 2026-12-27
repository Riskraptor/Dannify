// The equalizer's arithmetic, apart from any sound: which filters a setting
// makes, what they do to each frequency, and how much room a boost needs.
//
// Fifteen bands at the ISO frequencies, each a peak a little under an octave
// wide. Neighbouring peaks overlap, so on their own a band at +6 dB lifts the
// bands beside it too, and the curve drawn under the handles would not pass
// through them. Each filter's own gain is therefore worked out (solveBands)
// so that the sound at every band's frequency is what its handle says: what
// is drawn is what is heard.
//
// Every formula is the one Web Audio's BiquadFilterNode uses, so a curve
// worked out here is the curve the filters make.

export const EQ_BANDS = [25, 40, 63, 100, 160, 250, 400, 630, 1000, 1600, 2500, 4000, 6300, 10000, 16000]
export const EQ_MIN = -12
export const EQ_MAX = 12
// Bass and treble: shelves under and over everything, as on an amplifier.
export const BASS_HZ = 120
export const TREBLE_HZ = 8000
// How wide each band is, in octaves, kept the same right up to 16 kHz.
const BAND_OCTAVES = 0.85
// What a solved filter may be set to, whatever a zig-zag of handles asks.
const FILTER_LIMIT = 24

// The ten bands Dannify had before, with their own shapes, so a setting
// saved then sounds the same now (fromLegacy).
export const LEGACY_BANDS = [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, Number(v) || 0))
const SQRT1_2 = Math.SQRT1_2

/** A band's Q at this sample rate: its width in octaves, undistorted near the top. */
export function bandQ(f, sampleRate = 48000) {
  const w0 = (2 * Math.PI * Math.min(f, sampleRate * 0.42)) / sampleRate
  return 1 / (2 * Math.sinh((Math.LN2 / 2) * BAND_OCTAVES * (w0 / Math.sin(w0))))
}

/** [b0, b1, b2, a0, a1, a2] for one filter, as Web Audio makes it. */
function coefficients({ type, f, gain, q }, sampleRate) {
  const A = Math.pow(10, gain / 40)
  const w0 = (2 * Math.PI * Math.min(f, sampleRate * 0.49)) / sampleRate
  const cos = Math.cos(w0)
  const sin = Math.sin(w0)
  if (type === 'peaking') {
    const alpha = sin / (2 * (q || SQRT1_2))
    return [1 + alpha * A, -2 * cos, 1 - alpha * A, 1 + alpha / A, -2 * cos, 1 - alpha / A]
  }
  // Shelves, slope 1 (Web Audio has no Q for them; AutoEq's 0.7 is this).
  const k = 2 * Math.sqrt(A) * (sin / 2) * Math.SQRT2
  const s = type === 'lowshelf' ? 1 : -1
  return [
    A * (A + 1 - s * (A - 1) * cos + k),
    s * 2 * A * (A - 1 - s * (A + 1) * cos),
    A * (A + 1 - s * (A - 1) * cos - k),
    A + 1 + s * (A - 1) * cos + k,
    -s * 2 * (A - 1 + s * (A + 1) * cos),
    A + 1 + s * (A - 1) * cos - k,
  ]
}

function magnitudeDb(c, f, sampleRate) {
  const w = (2 * Math.PI * f) / sampleRate
  const c1 = Math.cos(w)
  const s1 = Math.sin(w)
  const c2 = Math.cos(2 * w)
  const s2 = Math.sin(2 * w)
  const nr = c[0] + c[1] * c1 + c[2] * c2
  const ni = c[1] * s1 + c[2] * s2
  const dr = c[3] + c[4] * c1 + c[5] * c2
  const di = c[4] * s1 + c[5] * s2
  return 10 * Math.log10(Math.max(1e-12, (nr * nr + ni * ni) / (dr * dr + di * di)))
}

/** What *filters* together do at each of *freqs*, in dB. */
export function curveDb(filters, freqs, sampleRate = 48000) {
  const out = new Float32Array(freqs.length)
  for (const x of filters) {
    if (!x || !x.gain) continue
    const c = coefficients(x, sampleRate)
    for (let i = 0; i < freqs.length; i++) out[i] += magnitudeDb(c, freqs[i], sampleRate)
  }
  return out
}

const peak = (i, gain, sampleRate) => ({ type: 'peaking', f: EQ_BANDS[i], gain, q: bandQ(EQ_BANDS[i], sampleRate) })

// How much each band's filter moves the sound at every band's frequency,
// per dB: worked out once for each sample rate.
const PROBE_DB = 6
const influence = new Map()
function influenceAt(sampleRate) {
  if (!influence.has(sampleRate)) {
    influence.set(
      sampleRate,
      EQ_BANDS.map((f) => EQ_BANDS.map((_, j) => curveDb([peak(j, PROBE_DB, sampleRate)], [f], sampleRate)[0] / PROBE_DB))
    )
  }
  return influence.get(sampleRate)
}

// Gaussian elimination with partial pivoting; m is n×n, b length n.
function solve(m, b) {
  const n = b.length
  const a = m.map((row, i) => [...row, b[i]])
  for (let c = 0; c < n; c++) {
    let p = c
    for (let r = c + 1; r < n; r++) if (Math.abs(a[r][c]) > Math.abs(a[p][c])) p = r
    const t = a[c]
    a[c] = a[p]
    a[p] = t
    for (let r = 0; r < n; r++) {
      if (r === c || !a[r][c]) continue
      const k = a[r][c] / a[c][c]
      for (let j = c; j <= n; j++) a[r][j] -= k * a[c][j]
    }
  }
  return a.map((row, i) => row[n] / row[i])
}

/**
 * The gain each band's filter needs for the sound at every band's frequency
 * to be its handle's value: one linear solve, and two rounds of correcting
 * what a peak's curve does not add up linearly.
 */
export function solveBands(handles, sampleRate = 48000) {
  const want = EQ_BANDS.map((_, i) => clamp(handles[i], EQ_MIN, EQ_MAX))
  if (want.every((g) => !g)) return want
  const m = influenceAt(sampleRate)
  let gains = solve(m, want)
  for (let round = 0; round < 2; round++) {
    const got = curveDb(gains.map((g, i) => peak(i, g, sampleRate)), EQ_BANDS, sampleRate)
    const fix = solve(m, want.map((w, i) => w - got[i]))
    gains = gains.map((g, i) => g + fix[i])
  }
  return gains.map((g) => clamp(Math.round(g * 1000) / 1000, -FILTER_LIMIT, FILTER_LIMIT))
}

/** The filters for a setting: bass, the fifteen bands, treble. */
export function shapeFilters({ gains = [], bass = 0, treble = 0 } = {}, sampleRate = 48000) {
  const solved = solveBands(gains, sampleRate)
  return [
    { type: 'lowshelf', f: BASS_HZ, gain: clamp(bass, EQ_MIN, EQ_MAX), q: SQRT1_2 },
    ...solved.map((g, i) => peak(i, g, sampleRate)),
    { type: 'highshelf', f: TREBLE_HZ, gain: clamp(treble, EQ_MIN, EQ_MAX), q: SQRT1_2 },
  ]
}

// Where a curve is looked at for its highest point: a fine sweep, and the
// middle of every filter, where a narrow peak would be missed between.
const SWEEP = Array.from({ length: 121 }, (_, i) => 20 * Math.pow(1000, i / 120))

/** The most *filters* lift anything, in dB (0 when they only cut). */
export function boostDb(filters, sampleRate = 48000) {
  const live = filters.filter((x) => x && x.gain)
  if (!live.length) return 0
  const freqs = [...SWEEP, ...live.map((x) => x.f)].filter((f) => f < sampleRate / 2)
  return Math.max(0, ...curveDb(live, freqs, sampleRate))
}

/** The pre-amp that keeps the loudest frequency at or under full scale. */
export function headroomDb(filters, sampleRate = 48000) {
  return -Math.ceil(boostDb(filters, sampleRate) * 10) / 10 || 0
}

const half = (v) => clamp(Math.round(v * 2) / 2, EQ_MIN, EQ_MAX)

// The ten-band equalizer as it was: shelves at each end, peaks of width 1.1
// between, each at its handle's gain.
function legacyFilters(gains) {
  return LEGACY_BANDS.map((f, i) => ({
    type: i === 0 ? 'lowshelf' : i === LEGACY_BANDS.length - 1 ? 'highshelf' : 'peaking',
    f,
    gain: clamp(gains[i], EQ_MIN, EQ_MAX),
    q: 1.1,
  }))
}

/** A ten-band setting as fifteen handles: the old curve, read at the new bands. */
export function fromLegacy(gains) {
  if (!Array.isArray(gains)) return EQ_BANDS.map(() => 0)
  return Array.from(curveDb(legacyFilters(gains), EQ_BANDS), half)
}

/**
 * A correction (AutoEq's filters) as fifteen handles: its curve averaged
 * over each band's own stretch of frequencies, a third of an octave either
 * side, so a narrow peak beside a band's frequency is neither missed nor
 * taken for the whole band.
 */
export function fitBands(filters, sampleRate = 48000) {
  return EQ_BANDS.map((f) => {
    const around = Array.from({ length: 9 }, (_, i) => f * Math.pow(2, (i - 4) / 12))
    const at = curveDb(filters, around.filter((x) => x < sampleRate / 2), sampleRate)
    return half(at.reduce((s, v) => s + v, 0) / (at.length || 1))
  })
}
