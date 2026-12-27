import { describe, expect, it } from 'vitest'
import {
  BASS_HZ,
  EQ_BANDS,
  LEGACY_BANDS,
  TREBLE_HZ,
  bandQ,
  boostDb,
  curveDb,
  fitBands,
  fromLegacy,
  headroomDb,
  shapeFilters,
  solveBands,
} from '../model/eqDesign'
import { EQ_PRESETS, PRESET_NAMES } from '../model/eqPresets'

// The equalizer's arithmetic (model/eqDesign.js) and its ready-made sounds
// (model/eqPresets.js): what is drawn is what is heard, a ten-band setting
// keeps its sound, AutoEq's corrections land on the bands, and a boost never
// clips.

const sweep = (from = 20, to = 20000, n = 240) => Array.from({ length: n }, (_, i) => from * Math.pow(to / from, i / (n - 1)))
const atBands = (handles, rate = 48000) => Array.from(curveDb(shapeFilters({ gains: handles }, rate), EQ_BANDS, rate))
const flat = EQ_BANDS.map(() => 0)
const legacy = (gains) =>
  LEGACY_BANDS.map((f, i) => ({ type: i === 0 ? 'lowshelf' : i === 9 ? 'highshelf' : 'peaking', f, gain: gains[i], q: 1.1 }))
// The ten-band presets as Dannify had them.
const OLD = {
  bass: [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
  treble: [0, 0, 0, 0, 0, 0, 2, 4, 5, 6],
  vocal: [-2, -1, 0, 2, 4, 4, 3, 1, 0, -1],
  afrobeats: [5, 4, 2, 1, -1, -1, 1, 1, 2, 2],
  pop: [-1, 1, 3, 4, 3, 0, -1, -1, 0, 1],
  rock: [4, 3, 1, -1, -2, -1, 1, 3, 4, 4],
  electronic: [4, 4, 1, 0, -2, 1, 0, 1, 4, 5],
  acoustic: [3, 2, 1, 1, 2, 2, 3, 3, 2, 1],
  smallSpeakers: [5, 4, 3, 1, 0, 0, 1, 2, 3, 3],
  night: [-3, -2, -1, 0, 1, 1, 0, -1, -2, -3],
}
// AutoEq's published correction for the Sennheiser HD 600 (oratory1990),
// whose own pre-amp is -6.3 dB.
const HD600 = [
  { type: 'lowshelf', f: 105, gain: 6.5, q: 0.7 },
  { type: 'peaking', f: 125, gain: -2.7, q: 0.55 },
  { type: 'peaking', f: 8445, gain: 3.3, q: 1.61 },
  { type: 'peaking', f: 522, gain: 0.7, q: 1.02 },
  { type: 'peaking', f: 1298, gain: -1.2, q: 2.14 },
  { type: 'highshelf', f: 10000, gain: -3.1, q: 0.7 },
  { type: 'peaking', f: 3158, gain: -1.8, q: 3.67 },
  { type: 'peaking', f: 2166, gain: 0.9, q: 3.32 },
  { type: 'peaking', f: 6639, gain: 2.2, q: 5.82 },
  { type: 'peaking', f: 5433, gain: -1.2, q: 5.7 },
]
const worst = (a, b) => Math.max(...Array.from(a, (v, i) => Math.abs(v - b[i])))

describe('fifteen bands, and the curve through every handle', () => {
  it('has the ISO bands from 25 Hz to 16 kHz', () => {
    expect(EQ_BANDS).toEqual([25, 40, 63, 100, 160, 250, 400, 630, 1000, 1600, 2500, 4000, 6300, 10000, 16000])
  })

  it('is flat when every handle is', () => {
    expect(solveBands(flat)).toEqual(flat)
    expect(Array.from(curveDb(shapeFilters({ gains: flat }), sweep())).every((v) => Math.abs(v) < 1e-9)).toBe(true)
  })

  it('reaches each handle at its own band, however its neighbours are set', () => {
    for (const rate of [44100, 48000]) {
      for (const handles of [...Object.values(EQ_PRESETS), EQ_BANDS.map((_, i) => (i % 2 ? 6 : -6)), EQ_BANDS.map(() => 12)]) {
        expect(worst(atBands(handles, rate), handles)).toBeLessThan(0.05)
      }
    }
  })

  it('moves one band without lifting the ones beside it', () => {
    const one = [...flat]
    one[8] = 6 // 1 kHz
    const got = atBands(one)
    expect(got[8]).toBeCloseTo(6, 1)
    expect(Math.abs(got[7])).toBeLessThan(0.05)
    expect(Math.abs(got[9])).toBeLessThan(0.05)
    // And no deep dip between them: less than half a dB anywhere.
    expect(Math.min(...curveDb(shapeFilters({ gains: one }), sweep(25, 16000)))).toBeGreaterThan(-0.5)
  })

  it('is smooth between handles: all at +6 dB stays within half a dB of it, up to 16 kHz', () => {
    const c = curveDb(shapeFilters({ gains: EQ_BANDS.map(() => 6) }), sweep(25, 16000))
    expect(Math.max(...c)).toBeLessThan(6.5)
    expect(Math.min(...c)).toBeGreaterThan(5.4)
  })

  it('keeps each band the same width in octaves right up to the top', () => {
    expect(bandQ(1000)).toBeCloseTo(1.67, 1)
    expect(bandQ(16000, 44100)).toBeGreaterThan(0.2)
    expect(bandQ(16000, 48000)).toBeLessThan(bandQ(10000, 48000))
  })

  it('puts bass and treble as shelves under and over the bands, within ±12 dB', () => {
    const f = shapeFilters({ gains: flat, bass: 4, treble: -30 })
    expect(f).toHaveLength(EQ_BANDS.length + 2)
    expect(f[0]).toMatchObject({ type: 'lowshelf', f: BASS_HZ, gain: 4 })
    expect(f.at(-1)).toMatchObject({ type: 'highshelf', f: TREBLE_HZ, gain: -12 })
    const c = curveDb(f, [30, 1000, 18000])
    expect(c[0]).toBeGreaterThan(3.5)
    expect(Math.abs(c[1])).toBeLessThan(0.6)
    expect(c[2]).toBeLessThan(-11)
  })
})

describe('a ten-band setting, kept', () => {
  it('maps onto the fifteen bands as the same curve, in half-dB steps within range', () => {
    expect(fromLegacy([0, 0, 0, 0, 0, 0, 0, 0, 0, 0])).toEqual(flat)
    expect(fromLegacy(null)).toEqual(flat)
    for (const [name, old] of Object.entries(OLD)) {
      const mapped = fromLegacy(old)
      expect(mapped, name).toHaveLength(15)
      expect(mapped.every((g) => Math.abs(g) <= 12 && Number.isInteger(g * 2)), name).toBe(true)
      const before = curveDb(legacy(old), sweep(25, 16000))
      const after = curveDb(shapeFilters({ gains: mapped }), sweep(25, 16000))
      // Half-dB handles, and a top shelf now a peak: within 1.5 dB everywhere.
      expect(worst(before, after), name).toBeLessThan(1.5)
    }
  })

  it('reads the old shape exactly at the new bands', () => {
    const old = [6, 0, 0, 0, 0, 0, 0, 0, 0, -6]
    const want = Array.from(curveDb(legacy(old), EQ_BANDS), (v) => Math.round(v * 2) / 2 || 0)
    expect(fromLegacy(old)).toEqual(want)
  })
})

describe('the ready-made sounds', () => {
  it('are more than twenty, each with fifteen gentle gains in half-dB steps', () => {
    expect(PRESET_NAMES.length).toBeGreaterThan(20)
    for (const name of PRESET_NAMES) {
      const g = EQ_PRESETS[name]
      expect(g, name).toHaveLength(EQ_BANDS.length)
      expect(g.every((v) => Math.abs(v) <= 8 && Number.isInteger(v * 2)), name).toBe(true)
    }
    expect(EQ_PRESETS.flat.every((v) => v === 0)).toBe(true)
  })

  it('have the sounds of East and South Africa and the church beside the usual ones', () => {
    for (const name of ['afrobeats', 'amapiano', 'bongo', 'gospel', 'bass', 'vocal', 'rock', 'pop', 'podcast', 'night']) {
      expect(PRESET_NAMES, name).toContain(name)
    }
    // Amapiano's log drum: the most lift at 40 to 63 Hz, more than at 25.
    const a = EQ_PRESETS.amapiano
    expect(Math.max(a[1], a[2])).toBeGreaterThan(a[0])
    expect(Math.max(a[1], a[2])).toBe(Math.max(...a))
    // Bongo Flava keeps the voice forward: more at 1 to 2.5 kHz than at 250.
    expect(EQ_PRESETS.bongo[9]).toBeGreaterThan(EQ_PRESETS.bongo[5])
  })

  it('that Dannify had sound as they did, within 2 dB (small speakers on purpose not)', () => {
    for (const [name, old] of Object.entries(OLD)) {
      if (name === 'smallSpeakers') continue
      const before = curveDb(legacy(old), sweep(30, 14000))
      const after = curveDb(shapeFilters({ gains: EQ_PRESETS[name] }), sweep(30, 14000))
      expect(worst(before, after), name).toBeLessThan(2)
    }
    // A small speaker cannot play 25 Hz: that is cut now, not lifted.
    expect(EQ_PRESETS.smallSpeakers[0]).toBeLessThan(0)
  })
})

describe("AutoEq's corrections on Dannify's bands", () => {
  it('follow a measured correction to within a dB on average', () => {
    const fitted = fitBands(HD600)
    const f = sweep(20, 16000)
    const want = curveDb(HD600, f)
    const got = curveDb(shapeFilters({ gains: fitted }), f)
    const rms = Math.sqrt(Array.from(want).reduce((s, v, i) => s + (v - got[i]) ** 2, 0) / f.length)
    expect(rms).toBeLessThan(1)
    // The low shelf's lift lands on the low bands, the treble cut on the top one.
    expect(fitted[0]).toBeGreaterThan(5)
    expect(fitted[14]).toBeLessThan(-1)
  })

  it('average over each band, so a narrow peak beside it is not taken for the whole band', () => {
    const spike = [{ type: 'peaking', f: 1150, gain: 9, q: 12 }]
    const fitted = fitBands(spike)
    expect(fitted[8]).toBeLessThan(4)
    expect(fitted[8]).toBeGreaterThan(0)
    expect(fitted.filter((g) => g !== 0).length).toBeLessThanOrEqual(3)
  })

  it('are within the handles, in half-dB steps', () => {
    const fitted = fitBands([{ type: 'lowshelf', f: 100, gain: 20, q: 0.7 }])
    expect(fitted[0]).toBe(12)
    expect(fitted.every((g) => Number.isInteger(g * 2))).toBe(true)
  })
})

describe('room for every boost', () => {
  it('is none for a flat or cutting setting', () => {
    expect(headroomDb([])).toBe(0)
    expect(headroomDb(shapeFilters({ gains: flat }))).toBe(0)
    expect(headroomDb(shapeFilters({ gains: EQ_BANDS.map(() => -6) }))).toBe(0)
  })

  it('takes back exactly the highest point, so the loudest frequency stays at full scale', () => {
    for (const name of PRESET_NAMES) {
      const filters = shapeFilters({ gains: EQ_PRESETS[name], bass: 2, treble: 1 })
      const pre = headroomDb(filters)
      const top = Math.max(...curveDb(filters, sweep(20, 20000, 600)))
      expect(top + pre, name).toBeLessThanOrEqual(0.01)
      expect(top + pre, name).toBeGreaterThan(-0.2)
    }
  })

  it('finds a narrow peak between the points it sweeps, and agrees with AutoEq', () => {
    const narrow = [{ type: 'peaking', f: 6639, gain: 8, q: 8 }]
    expect(boostDb(narrow)).toBeCloseTo(8, 1)
    // AutoEq publishes -6.3 dB for this model.
    expect(headroomDb(HD600)).toBeCloseTo(-6.3, 0)
  })

  it('counts the headphones and the equalizer together', () => {
    const both = [...HD600, ...shapeFilters({ gains: EQ_PRESETS.bass })]
    expect(headroomDb(both)).toBeLessThan(Math.min(headroomDb(HD600), headroomDb(shapeFilters({ gains: EQ_PRESETS.bass }))))
  })
})
