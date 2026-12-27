// Name that song: the microphone, opened for as long as the sheet listens.
//
// The sound is taken as it is: the browser's own echo cancelling, noise
// suppression and level control are for voices on a call, and they take
// music apart (a held note is "noise" to them). One channel, at whatever
// rate the device runs; resample.js makes it 16 kHz.
//
// An AudioWorklet passes the sound out of the audio thread in blocks; where
// a window has none (an old WebKit), the older ScriptProcessor does it.

import { mixDown } from './resample'

// Blocks of this many samples go to the page (about 85 ms at 48 kHz).
const BLOCK = 4096

const WORKLET = `
class DannifyCapture extends AudioWorkletProcessor {
  constructor() {
    super()
    this.buf = new Float32Array(${BLOCK})
    this.n = 0
  }
  process(inputs) {
    const input = inputs[0]
    if (input && input.length) {
      const ch = input.length
      const len = input[0].length
      for (let i = 0; i < len; i++) {
        let v = 0
        for (let c = 0; c < ch; c++) v += input[c][i]
        this.buf[this.n++] = v / ch
        if (this.n === this.buf.length) {
          this.port.postMessage(this.buf, [this.buf.buffer])
          this.buf = new Float32Array(${BLOCK})
          this.n = 0
        }
      }
    }
    return true
  }
}
registerProcessor('dannify-capture', DannifyCapture)
`

function failure(kind, cause) {
  const err = new Error(kind)
  err.kind = kind
  err.cause = cause
  return err
}

/** Why the microphone could not be opened, as flow.js names it. */
export function kindOf(err) {
  const name = (err && err.name) || ''
  if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') return 'denied'
  if (name === 'NotFoundError' || name === 'OverconstrainedError' || name === 'DevicesNotFoundError') return 'nomic'
  if (name === 'NotReadableError' || name === 'AbortError' || name === 'TrackStartError') return 'micbusy'
  return 'failed'
}

/** Whether this window can open a microphone at all. */
export function canCapture() {
  const nav = globalThis.navigator
  const Ctx = globalThis.AudioContext || globalThis.webkitAudioContext
  return !!(nav && nav.mediaDevices && typeof nav.mediaDevices.getUserMedia === 'function' && Ctx)
}

/**
 * Open the microphone. `onSamples(float32, rate)` hears each block, mono.
 * Resolves to `{ rate, stop() }`; rejects with an error whose `kind` is
 * 'unsupported', 'denied', 'nomic', 'micbusy' or 'failed'.
 */
export async function openMicrophone({ onSamples }) {
  if (!canCapture()) throw failure('unsupported')
  let stream
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      },
      video: false,
    })
  } catch (err) {
    throw failure(kindOf(err), err)
  }

  const Ctx = globalThis.AudioContext || globalThis.webkitAudioContext
  let ctx
  const parts = []
  let url = ''
  let stopped = false
  const stop = () => {
    if (stopped) return
    stopped = true
    for (const node of parts) {
      try {
        if (node.port) node.port.onmessage = null
        if ('onaudioprocess' in node) node.onaudioprocess = null
        node.disconnect()
      } catch {
        // already apart
      }
    }
    for (const track of stream.getTracks()) track.stop()
    if (ctx && ctx.state !== 'closed') ctx.close().catch(() => {})
    if (url) URL.revokeObjectURL(url)
  }

  try {
    ctx = new Ctx({ latencyHint: 'interactive' })
    if (ctx.state === 'suspended') await ctx.resume().catch(() => {})
    const rate = ctx.sampleRate
    const source = ctx.createMediaStreamSource(stream)
    // Pulled by the graph, silent: nothing of the microphone is played back.
    const mute = ctx.createGain()
    mute.gain.value = 0
    mute.connect(ctx.destination)
    parts.push(source, mute)
    let tap = null
    if (ctx.audioWorklet && typeof AudioWorkletNode === 'function') {
      try {
        url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }))
        await ctx.audioWorklet.addModule(url)
        tap = new AudioWorkletNode(ctx, 'dannify-capture', { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1, channelCountMode: 'explicit' })
        tap.port.onmessage = (e) => {
          if (!stopped) onSamples(e.data, rate)
        }
      } catch {
        tap = null
      }
    }
    if (!tap) {
      tap = ctx.createScriptProcessor(BLOCK, 1, 1)
      tap.onaudioprocess = (e) => {
        if (stopped) return
        const input = e.inputBuffer
        const channels = []
        for (let c = 0; c < input.numberOfChannels; c++) channels.push(input.getChannelData(c))
        onSamples(mixDown(channels), rate)
      }
    }
    parts.push(tap)
    source.connect(tap)
    tap.connect(mute)
    return { rate, stop }
  } catch (err) {
    stop()
    throw failure('failed', err)
  }
}
