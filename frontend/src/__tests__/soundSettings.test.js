import { beforeEach, describe, expect, it, vi } from 'vitest'
import { EQ_BANDS, curveDb, fitBands, headroomDb, shapeFilters } from '../model/eqDesign'

// The sound settings (model/player/mixer.js, and the sound panel's own
// model/player/soundMore.js) with a stand-in engine that records what it is
// told: a setting saved with ten bands kept as fifteen, the headphones'
// correction kept whole and played, the pre-amp's room, and the remixes.

const engine = vi.hoisted(() => ({
  sampleRate: 48000,
  stages: {},
  preamp: null,
  reverb: null,
  setStage(name, specs) {
    this.stages[name] = specs
  },
  setPreamp(db) {
    this.preamp = db
  },
  setReverb(v) {
    this.reverb = v
  },
}))
const rate = vi.hoisted(() => ({ last: null }))
vi.mock('/src/model/player/decks', () => ({ audio: null, cancelTransition: () => {}, engine }))
vi.mock('/src/model/player/transport', () => ({ setPlaybackRate: (r) => (rate.last = r) }))

const store = new Map()
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
}

async function fresh(saved = {}) {
  store.clear()
  for (const [k, v] of Object.entries(saved)) store.set(k, typeof v === 'string' ? v : JSON.stringify(v))
  engine.stages = {}
  engine.preamp = null
  vi.resetModules()
  const mixer = await import('../model/player/mixer.js')
  const more = await import('../model/player/soundMore.js')
  await mixer.eqMath()
  return { ...mixer, ...more }
}

const HD600 = {
  name: 'Sennheiser HD 600',
  source: 'oratory1990',
  filters: [
    { type: 'lowshelf', f: 105, gain: 6.5, q: 0.7 },
    { type: 'peaking', f: 125, gain: -2.7, q: 0.55 },
    { type: 'highshelf', f: 10000, gain: -3.1, q: 0.7 },
  ],
}

describe('an equalizer saved with ten bands', () => {
  beforeEach(() => vi.clearAllMocks())

  it('is read as the same curve on fifteen, and kept that way', async () => {
    const old = { on: true, preset: 'custom', gains: [6, 5, 4, 2, 0, 0, 0, 0, 0, -3], preamp: -2 }
    const m = await fresh({ 'dannify-eq': old })
    expect(engine.stages.eq).toHaveLength(17)
    expect(m.eq.value.gains).toHaveLength(15)
    expect(m.eq.value).toMatchObject({ on: true, preset: 'custom', preamp: -2, bass: 0, treble: 0 })
    expect(m.eq.value.gains[0]).toBeGreaterThan(4)
    expect(m.eq.value.gains[14]).toBeLessThan(0)
    expect(JSON.parse(store.get('dannify-eq')).gains).toHaveLength(15)
  })

  it("keeps the listener's own sounds too, and a damaged setting starts flat", async () => {
    const m = await fresh({
      'dannify-eq-user': [{ name: 'Mine', gains: [3, 3, 0, 0, 0, 0, 0, 0, 0, 0] }, { name: 'Broken', gains: [1, 2] }],
      'dannify-eq': '{not json',
    })
    expect(m.eqUserPresets.value.map((p) => p.name)).toEqual(['Mine'])
    expect(m.eqUserPresets.value[0].gains).toHaveLength(15)
    expect(m.eq.value.gains).toEqual(EQ_BANDS.map(() => 0))
    expect(m.eq.value.on).toBe(false)
  })
})

describe('the arithmetic, fetched only when wanted', () => {
  it('is not fetched for an equalizer that is off, and nothing is shaped', async () => {
    store.clear()
    engine.stages = {}
    vi.resetModules()
    vi.doMock('/src/model/eqDesign', () => {
      throw new Error('fetched')
    })
    try {
      const m = await import('../model/player/mixer.js')
      m.applyEq()
      expect(engine.stages).toEqual({ headphones: [], eq: [] })
      expect(engine.preamp).toBe(0)
    } finally {
      vi.doUnmock('/src/model/eqDesign')
    }
  })
})

describe('the equalizer played', () => {
  it('sends the filters that put the sound where the handles are, and the room they need', async () => {
    const m = await fresh()
    m.setEqBand(3, 6)
    m.setEqTone('bass', 3)
    const sent = engine.stages.eq
    expect(sent).toHaveLength(17)
    const at = curveDb(sent, EQ_BANDS)
    expect(at[3]).toBeGreaterThan(6) // the band, plus the bass shelf under it
    expect(engine.preamp).toBe(headroomDb(sent))
    expect(engine.preamp).toBeLessThan(-6)
    // Off: nothing sent, and no pre-amp.
    m.setEqEnabled(false)
    expect(engine.stages.eq).toEqual([])
    expect(engine.preamp).toBe(0)
  })

  it('takes a pre-amp of its own when told, and works it out again for Auto', async () => {
    const m = await fresh()
    m.setEqPreset('rock', [4, 3.5, 3, 2, 0.5, -1, -2, -2, -1, 0.5, 2, 3.5, 4, 3.5, 3])
    m.setEqPreamp(-1.3)
    expect(engine.preamp).toBe(-1.5)
    m.setEqPreamp('auto')
    expect(engine.preamp).toBe(m.autoPreamp())
    expect(m.autoPreamp()).toBeLessThan(-3.5)
  })

  it('refuses a preset without gains, but knows flat', async () => {
    const m = await fresh()
    m.setEqPreset('nonsense')
    expect(m.eq.value.preset).toBe('flat')
    m.setEqBand(2, 4)
    m.setEqPreset('flat')
    expect(m.eq.value.gains.every((g) => g === 0)).toBe(true)
  })
})

describe("the headphones' correction", () => {
  it('is played before the equalizer, counted in the room, and kept whole for offline', async () => {
    const m = await fresh()
    m.setHeadphones(HD600)
    expect(engine.stages.headphones).toEqual(HD600.filters)
    expect(engine.preamp).toBe(headroomDb(HD600.filters))
    const kept = JSON.parse(store.get('dannify-headphones'))
    expect(kept).toMatchObject({ on: true, name: 'Sennheiser HD 600', source: 'oratory1990' })
    // Read again at the next start, without any network.
    const again = await fresh({ 'dannify-headphones': kept })
    expect(again.headphones.value.filters).toEqual(HD600.filters)
    again.applyEq()
    expect(engine.stages.headphones).toEqual(HD600.filters)
  })

  it('works with the equalizer off, and goes off and on by itself', async () => {
    const m = await fresh()
    m.setHeadphones(HD600)
    expect(m.eq.value.on).toBe(false)
    m.setHeadphonesOn(false)
    expect(engine.stages.headphones).toEqual([])
    m.setHeadphonesOn(true)
    expect(engine.stages.headphones).toHaveLength(3)
  })

  it('leaves out what is not a filter it can play', async () => {
    const m = await fresh()
    m.setHeadphones({ name: 'X', filters: [{ type: 'lowpass', f: 100, gain: 1, q: 1 }, { type: 'peaking', f: 5, gain: 1, q: 1 }] })
    expect(m.headphones.value).toBe(null)
    m.setHeadphones({ name: 'Y', filters: [{ type: 'peaking', f: 1000, gain: 99, q: 99 }] })
    expect(m.headphones.value.filters[0]).toEqual({ type: 'peaking', f: 1000, gain: 30, q: 20 })
  })

  it("moves onto the equalizer's bands to be changed by hand, and is then not heard twice", async () => {
    const m = await fresh()
    m.setHeadphones(HD600)
    m.headphonesToBands()
    expect(m.headphones.value.on).toBe(false)
    expect(m.eq.value).toMatchObject({ on: true, preset: 'custom' })
    expect(m.eq.value.gains).toEqual(fitBands(HD600.filters))
    expect(engine.stages.headphones).toEqual([])
    expect(engine.stages.eq).toEqual(shapeFilters(m.eq.value))
  })
})

describe('the remixes', () => {
  it('set the speed, the pitch with it, and the room, and are recognised again', async () => {
    const m = await fresh()
    expect(m.remix.value).toBe('normal')
    m.setRemix('slowed')
    expect(rate.last).toBe(0.85)
    expect(m.keepPitch.value).toBe(false)
    expect(engine.reverb).toBe(0.4)
    expect(m.remix.value).toBe('slowed')
    m.setRemix('nightcore')
    expect([m.speed.value, m.keepPitch.value, m.reverb.value]).toEqual([1.25, false, 0])
    expect(m.remix.value).toBe('nightcore')
    m.setReverb(0.2)
    expect(m.remix.value).toBe('custom')
    m.setRemix('normal')
    expect([m.speed.value, m.keepPitch.value, m.reverb.value]).toEqual([1, true, 0])
    expect(store.get('dannify-reverb')).toBe('0')
  })
})
