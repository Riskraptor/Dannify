// Name that song's sound on the way to the fingerprint (model/recognize/
// resample.js): any rate in, 16 kHz out, nothing above 8 kHz folded back
// down, the same however the chunks come; and the recording kept as it grows.
import { describe, it, expect } from 'vitest'
import { createResampler, toInt16, levelOf, mixDown, createRecording, TARGET_RATE } from '/src/model/recognize/resample'

function sine(hz, rate, seconds, amp = 0.5) {
  const n = Math.round(rate * seconds)
  const out = new Float32Array(n)
  for (let i = 0; i < n; i++) out[i] = amp * Math.sin((2 * Math.PI * hz * i) / rate)
  return out
}

// Amplitude of `hz` in `x` at `rate` (a single-bin Fourier sum), skipping the start.
function amplitude(x, hz, rate, skip = 400) {
  let re = 0
  let im = 0
  const n = x.length - skip
  for (let i = skip; i < x.length; i++) {
    re += x[i] * Math.cos((2 * Math.PI * hz * i) / rate)
    im += x[i] * Math.sin((2 * Math.PI * hz * i) / rate)
  }
  return (2 * Math.sqrt(re * re + im * im)) / n
}

function all(resampler, input, chunk) {
  const parts = []
  for (let at = 0; at < input.length; at += chunk) parts.push(resampler.push(input.subarray(at, at + chunk)))
  const total = parts.reduce((n, p) => n + p.length, 0)
  const out = new Float32Array(total)
  let at = 0
  for (const p of parts) {
    out.set(p, at)
    at += p.length
  }
  return out
}

describe('resampling to 16 kHz', () => {
  for (const rate of [48000, 44100, 32000, 22050]) {
    it(`${rate} Hz: a note keeps its loudness and the length is right`, () => {
      const out = all(createResampler(rate), sine(1000, rate, 1), 4096)
      expect(Math.abs(out.length - TARGET_RATE)).toBeLessThan(20)
      expect(amplitude(out, 1000, TARGET_RATE)).toBeCloseTo(0.5, 1)
    })
  }

  it('what is above 8 kHz is taken out, not folded back down', () => {
    // 11 kHz at 48 kHz would land on 5 kHz if samples were only dropped.
    const out = all(createResampler(48000), sine(11000, 48000, 1), 4096)
    expect(amplitude(out, 5000, TARGET_RATE)).toBeLessThan(0.005)
    // And the highest notes the fingerprint uses (5.5 kHz) are kept.
    const kept = all(createResampler(48000), sine(5500, 48000, 1), 4096)
    expect(amplitude(kept, 5500, TARGET_RATE)).toBeGreaterThan(0.45)
  })

  it('the same however the chunks come', () => {
    const input = sine(700, 48000, 0.5)
    const one = all(createResampler(48000), input, input.length)
    const many = all(createResampler(48000), input, 333)
    expect(many.length).toBe(one.length)
    for (let i = 0; i < one.length; i++) expect(many[i]).toBeCloseTo(one[i], 6)
  })

  it('refuses rates that are not rates', () => {
    expect(() => createResampler(0)).toThrow()
  })
})

describe('the samples', () => {
  it('become 16-bit, clipped', () => {
    expect(Array.from(toInt16(Float32Array.from([0, 0.5, -0.25, 1, -1, 2, -3])))).toEqual([0, 16384, -8192, 32767, -32767, 32767, -32767])
  })

  it('say how loud they are', () => {
    expect(levelOf(new Float32Array(10))).toBe(0)
    expect(levelOf(sine(440, 16000, 1, 1))).toBeCloseTo(Math.SQRT1_2, 2)
    expect(levelOf(null)).toBe(0)
  })

  it('are mixed to one channel', () => {
    expect(Array.from(mixDown([Float32Array.from([1, 0]), Float32Array.from([0, 1])]))).toEqual([0.5, 0.5])
    expect(Array.from(mixDown([Float32Array.from([0.25])]))).toEqual([0.25])
  })
})

describe('the recording', () => {
  it('grows, and stops at its most', () => {
    const rec = createRecording(2, 1000)
    rec.add(new Int16Array(1500).fill(1))
    rec.add(new Int16Array(1000).fill(2))
    expect(rec.length).toBe(2000)
    expect(rec.seconds).toBe(2)
    expect(rec.view()[1499]).toBe(1)
    expect(rec.view()[1500]).toBe(2)
    expect(rec.add(new Int16Array(10))).toBe(0)
  })
})
