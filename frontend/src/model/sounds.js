import { ref } from 'vue'

// Small sounds for a listening room: a message, a mention, somebody coming
// or going, a reaction. Made here and now with WebAudio, no files and
// nothing fetched, in an AudioContext of their own at a low level, so they
// never stop, lower or get in the way of the music. Short and soft, and a
// burst of them is a few, not all.

const KEY = 'dn.roomSounds'

function read() {
  try {
    return localStorage.getItem(KEY) !== '0'
  } catch {
    return true
  }
}

/** Whether the room's sounds are on (they are, until switched off). */
export const soundsOn = ref(read())

export function setSounds(on) {
  soundsOn.value = !!on
  try {
    localStorage.setItem(KEY, on ? '1' : '0')
  } catch {
    // not kept: on again next time
  }
}

// Each sound: notes of [frequency (Hz), when (s), length (s), loudness].
// A soft marimba-like voice: a sine with a quieter octave above it that dies
// sooner.
export const SOUNDS = {
  message: { notes: [[784, 0, 0.16, 0.8], [1175, 0.075, 0.2, 0.6]], gap: 700 },
  mention: { notes: [[988, 0, 0.18, 0.9], [1319, 0.09, 0.18, 0.8], [1568, 0.18, 0.3, 0.75]], gap: 1200 },
  join: { notes: [[523, 0, 0.18, 0.6], [784, 0.1, 0.26, 0.6]], gap: 900 },
  leave: { notes: [[659, 0, 0.18, 0.5], [440, 0.11, 0.28, 0.45]], gap: 900 },
  reaction: { notes: [[1397, 0, 0.09, 0.45]], gap: 250 },
  sent: { notes: [[1047, 0, 0.07, 0.3]], gap: 300 },
}

const LEVEL = 0.16
const BURST_WINDOW = 1500
const BURST_MAX = 3
const IDLE = 30_000

let ctx = null
let out = null
let idleTimer = 0
const lastOf = new Map()
let played = []

function context() {
  if (ctx) return ctx
  const Ctx = typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext)
  if (!Ctx) return null
  try {
    ctx = new Ctx({ latencyHint: 'interactive' })
    out = ctx.createGain()
    out.gain.value = LEVEL
    out.connect(ctx.destination)
  } catch {
    ctx = null
  }
  return ctx
}

function note(c, [freq, when, length, loud], start) {
  const t0 = start + when
  for (const [mult, share, decay] of [
    [1, 1, length],
    [2, 0.22, length * 0.55],
  ]) {
    const osc = c.createOscillator()
    const env = c.createGain()
    osc.type = 'sine'
    osc.frequency.setValueAtTime(freq * mult, t0)
    env.gain.setValueAtTime(0.0001, t0)
    env.gain.exponentialRampToValueAtTime(loud * share, t0 + 0.008)
    env.gain.exponentialRampToValueAtTime(0.0001, t0 + decay)
    osc.connect(env)
    env.connect(out)
    osc.start(t0)
    osc.stop(t0 + decay + 0.02)
  }
}

/** Whether a sound of *kind* may play now (none too soon after its last,
 *  nor more than a few at once). Counts it when it may. */
export function allowed(kind, now = Date.now()) {
  const sound = SOUNDS[kind]
  if (!sound) return false
  if (now - (lastOf.get(kind) || 0) < sound.gap) return false
  played = played.filter((t) => now - t < BURST_WINDOW)
  if (played.length >= BURST_MAX) return false
  lastOf.set(kind, now)
  played.push(now)
  return true
}

// The owner's pause is up (model/gate.js): everything is quiet.
function gated() {
  try {
    return typeof document !== 'undefined' && !!document.documentElement && document.documentElement.hasAttribute('data-gate')
  } catch {
    return false
  }
}

/** Play the room's sound for *kind*, if sounds are on. */
export function play(kind) {
  if (!soundsOn.value || gated() || !allowed(kind)) return false
  const c = context()
  if (!c) return false
  try {
    if (c.state === 'suspended') c.resume().catch(() => {})
    const start = c.currentTime + 0.02
    for (const n of SOUNDS[kind].notes) note(c, n, start)
  } catch {
    return false
  }
  clearTimeout(idleTimer)
  idleTimer = setTimeout(() => {
    if (ctx && ctx.state === 'running') ctx.suspend().catch(() => {})
  }, IDLE)
  return true
}

/** For tests: forget what played when. */
export function resetSounds() {
  lastOf.clear()
  played = []
}
