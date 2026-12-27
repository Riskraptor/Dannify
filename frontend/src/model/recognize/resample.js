// Name that song: the microphone's sound made into what the fingerprint is
// built from (Backend/dannify/fingerprint.py): 16 kHz, one channel, 16-bit.
//
// The microphone runs at whatever rate the device likes (48 or 44.1 kHz
// mostly). Dropping samples to get to 16 kHz would fold everything above
// 8 kHz back down over the notes the fingerprint looks for, so the sound is
// low-passed on the way, with a windowed sinc: every new sample is the
// old ones around its moment, each weighed by how near it is. The weights
// come from a table, worked out once, so a phone does a few dozen sums per
// sample and nothing more.

export const TARGET_RATE = 16000
// How finely the table follows the weight curve, per input sample.
const STEPS = 256

function blackman(x) {
  // x from -1 to 1.
  return 0.42 + 0.5 * Math.cos(Math.PI * x) + 0.08 * Math.cos(2 * Math.PI * x)
}

/**
 * A resampler that keeps its place between chunks, so the sound can be fed
 * in as it comes: `push(float32)` takes samples at `from` Hz (-1 to 1) and
 * returns the samples at `to` Hz that are complete so far, as a
 * Float32Array.
 */
export function createResampler(from, to = TARGET_RATE) {
  if (!(from > 0) || !(to > 0)) throw new Error('rates must be positive')
  const step = from / to
  // Cut-off a little under the new rate's half, in cycles per input sample.
  const cutoff = 0.45 * Math.min(1, to / from)
  // Eight of the new samples either side (or eight input samples, upward).
  const half = Math.ceil(8 * Math.max(1, step))
  const table = new Float32Array(half * STEPS * 2 + 2)
  for (let i = 0; i < table.length; i++) {
    const x = i / STEPS - half
    const arg = 2 * cutoff * x
    const sinc = x === 0 ? 1 : Math.sin(Math.PI * arg) / (Math.PI * arg)
    table[i] = 2 * cutoff * sinc * blackman(Math.min(1, Math.abs(x) / half))
  }
  const weight = (x) => {
    const at = (x + half) * STEPS
    const i = Math.floor(at)
    const f = at - i
    return table[i] + (table[i + 1] - table[i]) * f
  }

  // What came before and has not been used up, and where the next new
  // sample falls in it. It starts as if silence had come first.
  let kept = new Float32Array(half)
  let at = half

  function push(chunk) {
    const input = chunk instanceof Float32Array ? chunk : Float32Array.from(chunk || [])
    const all = new Float32Array(kept.length + input.length)
    all.set(kept)
    all.set(input, kept.length)
    const out = []
    while (at + half < all.length) {
      const first = Math.ceil(at - half)
      const last = Math.floor(at + half)
      let sum = 0
      for (let i = first; i <= last; i++) sum += all[i] * weight(i - at)
      out.push(sum)
      at += step
    }
    const drop = Math.max(0, Math.floor(at - half))
    kept = all.slice(drop)
    at -= drop
    return Float32Array.from(out)
  }

  return { from, to, push }
}

/** -1..1 to 16-bit, clipped. */
export function toInt16(samples) {
  const out = new Int16Array(samples.length)
  for (let i = 0; i < samples.length; i++) {
    const v = Math.max(-1, Math.min(1, samples[i]))
    out[i] = Math.round(v * 32767)
  }
  return out
}

/** How loud a chunk is, 0 to 1 (its root mean square). */
export function levelOf(samples) {
  if (!samples || !samples.length) return 0
  let sum = 0
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i]
  return Math.sqrt(sum / samples.length)
}

/** Several channels' blocks as one: their average. */
export function mixDown(channels) {
  if (!channels || !channels.length) return new Float32Array(0)
  if (channels.length === 1) return Float32Array.from(channels[0])
  const n = channels[0].length
  const out = new Float32Array(n)
  for (const ch of channels) for (let i = 0; i < n; i++) out[i] += ch[i]
  for (let i = 0; i < n; i++) out[i] /= channels.length
  return out
}

/**
 * The recording, growing: 16-bit samples kept in one buffer that is made
 * larger as needed, up to `most` seconds (the rest is not kept).
 */
export function createRecording(most = 16, rate = TARGET_RATE) {
  const limit = Math.round(most * rate)
  let data = new Int16Array(Math.min(limit, rate * 4))
  let length = 0
  return {
    add(samples) {
      const room = limit - length
      const take = Math.min(room, samples.length)
      if (take <= 0) return 0
      if (length + take > data.length) {
        const bigger = new Int16Array(Math.min(limit, Math.max(data.length * 2, length + take)))
        bigger.set(data.subarray(0, length))
        data = bigger
      }
      data.set(samples.subarray ? samples.subarray(0, take) : samples.slice(0, take), length)
      length += take
      return take
    },
    get length() {
      return length
    },
    get seconds() {
      return length / rate
    },
    /** The samples so far (a view: copy before keeping). */
    view() {
      return data.subarray(0, length)
    },
  }
}
