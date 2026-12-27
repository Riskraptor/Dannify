import { describe, expect, it, vi } from 'vitest'
import { createEngine, fadeCurve } from '../model/audioEngine'
import { EQ_BANDS, shapeFilters } from '../model/eqDesign'

// A Web Audio stand-in that records how nodes are wired and what they are set to.
class Param {
  constructor(v = 1) {
    this.value = v
  }
  cancelScheduledValues() {}
  setTargetAtTime(v) {
    this.value = v
  }
  setValueAtTime(v) {
    this.value = v
  }
  linearRampToValueAtTime(v) {
    this.value = v
  }
  setValueCurveAtTime(curve) {
    this.value = curve[curve.length - 1]
  }
}
class Node {
  constructor(kind) {
    this.kind = kind
    this.out = []
    this.type = ''
    this.gain = new Param(kind === 'filter' ? 0 : 1)
    this.frequency = new Param(0)
    this.Q = new Param(1)
    this.threshold = new Param(0)
    this.knee = new Param(0)
    this.ratio = new Param(1)
    this.attack = new Param(0)
    this.release = new Param(0)
  }
  connect(n) {
    this.out.push(n)
    return n
  }
  disconnect(n) {
    this.out = n ? this.out.filter((x) => x !== n) : []
  }
}
class FakeContext {
  constructor() {
    this.currentTime = 0
    this.sampleRate = 48000
    this.state = 'running'
    this.destination = new Node('destination')
    this.sources = []
  }
  createGain() {
    return new Node('gain')
  }
  createBiquadFilter() {
    return new Node('filter')
  }
  createDynamicsCompressor() {
    return new Node('limiter')
  }
  createConvolver() {
    return new Node('convolver')
  }
  createBuffer(channels, length, sampleRate) {
    const data = Array.from({ length: channels }, () => new Float32Array(length))
    return { length, sampleRate, getChannelData: (c) => data[c] }
  }
  createStereoPanner() {
    const n = new Node('panner')
    n.pan = new Param(0)
    return n
  }
  createMediaElementSource(el) {
    const n = new Node('source')
    n.el = el
    this.sources.push(n)
    return n
  }
  resume() {
    this.state = 'running'
    return Promise.resolve()
  }
  suspend() {
    this.state = 'suspended'
    return Promise.resolve()
  }
}

// Every node from a source to the speakers, following the first connection.
function chain(from) {
  const out = []
  for (let n = from; n; n = n.out[0]) out.push(n)
  return out
}

// With the equalizer on unless asked otherwise: its bands are only in the
// path then.
function made({ eq = true } = {}) {
  const ctx = new FakeContext()
  const engine = createEngine(function () {
    return ctx
  })
  const el = { volume: 0.3 }
  const deck = engine.attach(el)
  if (eq) engine.setStage('eq', shapeFilters({ gains: EQ_BANDS.map(() => 1) }))
  const nodes = chain(ctx.sources[0])
  return { ctx, engine, el, deck, nodes }
}

describe('the sound path', () => {
  it('is there when Web Audio is, and says so when it is not', () => {
    expect(made().engine.available).toBe(true)
    expect(createEngine(null).available).toBe(false)
    const refuses = function () {
      throw new Error('no audio here')
    }
    expect(createEngine(refuses).available).toBe(false)
  })

  it('goes deck level, fade, equalizer, preamp, dry, balance, mono, volume, limiter, speakers', () => {
    const { nodes, el } = made()
    const kinds = nodes.map((n) => n.kind)
    // source, norm, fade, the meeting point, bass + fifteen bands + treble,
    // preamp, dry, balance, mono, volume, limiter, out
    expect(kinds).toEqual([
      'source', 'gain', 'gain', 'gain',
      ...Array(EQ_BANDS.length + 2).fill('filter'),
      'gain', 'gain', 'panner', 'gain', 'gain', 'limiter', 'destination',
    ])
    const filters = nodes.slice(4, 4 + EQ_BANDS.length + 2)
    expect(filters[0].type).toBe('lowshelf')
    expect(filters.at(-1).type).toBe('highshelf')
    expect(filters.slice(1, -1).map((f) => f.frequency.value)).toEqual(EQ_BANDS)
    expect(filters.slice(1, -1).every((f) => f.type === 'peaking' && f.Q.value > 0.5)).toBe(true)
    // The element plays at full level: every level is set in the graph.
    expect(el.volume).toBe(1)
  })

  it('leaves a flat stage out of the path, and puts it back', () => {
    vi.useFakeTimers()
    try {
      const { engine, ctx } = made({ eq: false })
      const kinds = () => chain(ctx.sources[0]).map((n) => n.kind)
      const bassy = shapeFilters({ gains: [6, 6, 5, 4, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0] })
      expect(engine.inPath('eq')).toBe(false)
      expect(kinds()).toEqual(['source', 'gain', 'gain', 'gain', 'gain', 'gain', 'panner', 'gain', 'gain', 'limiter', 'destination'])
      engine.setStage('eq', bassy)
      expect(kinds()).toContain('filter')
      // Off: flat at once, out of the path once it has settled there.
      engine.setStage('eq', [])
      expect(engine.inPath('eq')).toBe(true)
      expect(chain(ctx.sources[0]).filter((n) => n.kind === 'filter').every((f) => f.gain.value === 0)).toBe(true)
      vi.advanceTimersByTime(350)
      expect(engine.inPath('eq')).toBe(false)
      expect(kinds()).not.toContain('filter')
      // Back on before it left: it stays.
      engine.setStage('eq', bassy)
      engine.setStage('eq', [])
      engine.setStage('eq', bassy)
      vi.advanceTimersByTime(350)
      expect(engine.inPath('eq')).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })

  it('puts the headphones before the equalizer, each in the path only while it shapes', () => {
    vi.useFakeTimers()
    try {
      const { engine, ctx } = made({ eq: false })
      const fix = [
        { type: 'lowshelf', f: 105, gain: 6.5, q: 0.7 },
        { type: 'peaking', f: 125, gain: -2.7, q: 0.55 },
        { type: 'highshelf', f: 10000, gain: -3.1, q: 0.7 },
      ]
      engine.setStage('headphones', fix)
      engine.setStage('eq', shapeFilters({ gains: EQ_BANDS.map(() => 2) }))
      const filters = chain(ctx.sources[0]).filter((n) => n.kind === 'filter')
      expect(filters).toHaveLength(3 + EQ_BANDS.length + 2)
      expect(filters.slice(0, 3).map((f) => [f.type, f.frequency.value, f.gain.value, f.Q.value])).toEqual(
        fix.map((x) => [x.type, x.f, x.gain, x.q])
      )
      // The equalizer goes; the headphones stay, straight on to the pre-amp.
      engine.setStage('eq', [])
      vi.advanceTimersByTime(350)
      const now = chain(ctx.sources[0])
      expect(now.filter((n) => n.kind === 'filter')).toHaveLength(3)
      expect(now[7].kind).toBe('gain') // preamp right after the third filter
      // A model with a filter of another kind there glides that one to flat first.
      engine.setStage('headphones', [{ type: 'peaking', f: 105, gain: 4, q: 1 }])
      expect(now[4].gain.value).toBe(0)
      vi.advanceTimersByTime(80)
      expect([now[4].type, now[4].gain.value]).toEqual(['peaking', 4])
      expect(now[5].gain.value).toBe(0)
    } finally {
      vi.useRealTimers()
    }
  })

  it('makes a room for the remixes only when asked, and lets it go', () => {
    vi.useFakeTimers()
    try {
      const { engine, ctx } = made()
      const preamp = chain(ctx.sources[0]).find((n, i, all) => n.kind === 'gain' && all[i - 1].kind === 'filter')
      expect(engine.setReverb(0)).toBe(true)
      expect(preamp.out.some((n) => n.kind === 'convolver')).toBe(false)
      engine.setReverb(0.4)
      const room = preamp.out.find((n) => n.kind === 'convolver')
      expect(room).toBeTruthy()
      expect(room.buffer.length).toBeGreaterThan(48000)
      const wet = room.out[0]
      expect(wet.gain.value).toBeCloseTo(0.36)
      expect(preamp.out[0].gain.value).toBeCloseTo(0.88) // a little less of the dry song
      engine.setReverb(0)
      vi.advanceTimersByTime(450)
      expect(preamp.out.some((n) => n.kind === 'convolver')).toBe(false)
      expect(preamp.out[0].gain.value).toBe(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('rests the audio thread after a long pause and wakes it to play', async () => {
    vi.useFakeTimers()
    try {
      const { engine, ctx } = made()
      engine.idleSoon(15000)
      vi.advanceTimersByTime(14000)
      expect(ctx.state).toBe('running')
      vi.advanceTimersByTime(2000)
      expect(ctx.state).toBe('suspended')
      await engine.resume()
      expect(ctx.state).toBe('running')
      // Played again before the time was up: never suspended.
      engine.idleSoon(15000)
      vi.advanceTimersByTime(5000)
      await engine.resume()
      vi.advanceTimersByTime(20000)
      expect(ctx.state).toBe('running')
    } finally {
      vi.useRealTimers()
    }
  })

  it('balances left and right, and mixes to one channel for mono', () => {
    const { engine, nodes } = made()
    const panner = nodes.find((n) => n.kind === 'panner')
    const mono = nodes[nodes.indexOf(panner) + 1]
    engine.setBalance(-0.4)
    expect(panner.pan.value).toBeCloseTo(-0.4)
    engine.setBalance(5)
    expect(panner.pan.value).toBe(1)
    expect(mono.channelCount).toBe(2)
    engine.setMono(true)
    expect(mono.channelCount).toBe(1)
    expect(mono.channelInterpretation).toBe('speakers')
    engine.setMono(false)
    expect(mono.channelCount).toBe(2)
  })

  it('two decks meet at the same point before the equalizer', () => {
    const { ctx, engine, nodes } = made()
    engine.attach({ volume: 1 })
    const second = chain(ctx.sources[1])
    expect(second[3]).toBe(nodes[3])
  })

  it('sets the pre-amp it is told, within limits', () => {
    const { engine, nodes } = made()
    const preamp = nodes[4 + EQ_BANDS.length + 2]
    engine.setPreamp(-6)
    expect(preamp.gain.value).toBeCloseTo(Math.pow(10, -6 / 20), 4)
    engine.setPreamp(-60)
    expect(preamp.gain.value).toBeCloseTo(Math.pow(10, -24 / 20), 4)
    engine.setPreamp(0)
    expect(preamp.gain.value).toBe(1)
  })

  it('keeps a filter within what makes sense, whatever it is asked', () => {
    const { engine, nodes } = made()
    engine.setStage('eq', [{ type: 'peaking', f: 99999, gain: 80, q: 0 }])
    expect(nodes[4].gain.value).toBe(30)
    expect(nodes[4].frequency.value).toBeLessThan(24000)
    expect(nodes[4].Q.value).toBeGreaterThan(0)
  })

  it('sets the listener volume after the equalizer, and a deck level and fade on the deck', async () => {
    const { engine, deck, nodes } = made()
    // The gain just before the limiter.
    const volume = nodes[nodes.findIndex((n) => n.kind === 'limiter') - 1]
    engine.setVolume(0.4)
    expect(volume.gain.value).toBe(0.4)
    engine.setVolume(3)
    expect(volume.gain.value).toBe(1)
    deck.setNorm(0.5)
    expect(nodes[1].gain.value).toBe(0.5)
    deck.setFade(0)
    await deck.fadeTo(1, 0)
    expect(nodes[2].gain.value).toBe(1)
  })

  it('a limiter that catches peaks: high ratio, fast attack, just under full scale', () => {
    const limiter = made().nodes.find((n) => n.kind === 'limiter')
    expect(limiter.ratio.value).toBeGreaterThanOrEqual(12)
    expect(limiter.threshold.value).toBeLessThan(0)
    expect(limiter.attack.value).toBeLessThan(0.01)
  })
})

describe('a fade that does not dip', () => {
  it('meets in the middle at about -3 dB each, so the sum stays level', () => {
    const out = fadeCurve(1, 0, 101)
    const into = fadeCurve(0, 1, 101)
    expect(out[0]).toBeCloseTo(1)
    expect(out[100]).toBeCloseTo(0)
    expect(into[0]).toBeCloseTo(0)
    expect(into[100]).toBeCloseTo(1)
    expect(out[50]).toBeCloseTo(Math.SQRT1_2, 2)
    expect(into[50]).toBeCloseTo(Math.SQRT1_2, 2)
    // Power, not amplitude, adds up to one all the way through.
    for (let i = 0; i <= 100; i += 10) expect(out[i] ** 2 + into[i] ** 2).toBeCloseTo(1, 2)
  })
})
