import { ref, shallowRef } from 'vue'
import { createResampler, createRecording, toInt16, levelOf, TARGET_RATE } from './resample'
import { readRecent, addRecent, clearRecent } from './recent'

// Name that song, from the tap to the answer, the way Shazam's own app does
// it: listen, ask early, and ask again with more sound if nothing is found.
//
//  idle ─ start ─▶ (a phone: the microphone asked for, in plain words) ─▶
//  listening ─ 4 s: ask ─ 8 s: ask ─ 12 s: ask, the microphone off ─▶
//  found | not found | a reason it could not (offline, switched off, …)
//
// The microphone is on only while the sheet says "Listening…": it stops the
// moment an answer comes, the sheet is closed, or Dannify is put away.
//
// Everything it touches from outside is handed in (index.js gives the real
// ones), so the whole of it is tried in the tests with stand-ins.

// When to ask, by seconds heard, and the most that is heard.
export const ASK_AT = [4, 8, 12]
export const MOST = 12
// The recording so far goes to the app's server this often between asks, so
// its fingerprint is built as the sound comes (a phone is slow at it).
export const SEND_EVERY = 2
// Quieter than this all along: nothing came through the microphone.
export const QUIET = 0.0025

/** What to do at `seconds` heard: 'ask', 'send', or '' (nothing yet). Only
 *  one request at a time (`busy`): the server takes in the recording in
 *  order. */
export function createPlan({ askAt = ASK_AT, sendEvery = SEND_EVERY } = {}) {
  let asked = 0
  let sentAt = 0
  return {
    step(seconds, busy) {
      if (busy || asked >= askAt.length) return ''
      if (seconds >= askAt[asked]) {
        asked += 1
        sentAt = seconds
        return 'ask'
      }
      if (seconds - sentAt >= sendEvery) {
        sentAt = seconds
        return 'send'
      }
      return ''
    },
    get done() {
      return asked >= askAt.length
    },
    get asked() {
      return asked
    },
  }
}

/** Why a request failed, as the sheet says it. */
export function errorKind(err) {
  const res = err && err.response
  if (!res) return err && err.name === 'CanceledError' ? 'cancelled' : 'failed'
  const detail = res.data && typeof res.data === 'object' ? res.data.detail : ''
  if (res.status === 403 && detail === 'switched_off') return 'off'
  if (res.status === 503 && detail === 'paused') return 'off'
  if (res.status === 503 && detail === 'offline') return 'offline'
  if (res.status === 503 && detail === 'busy') return 'busy'
  if (res.status === 502 || res.status === 504) return 'unavailable'
  return 'failed'
}

function makeSession() {
  const c = globalThis.crypto
  const bytes = new Uint8Array(12)
  if (c && c.getRandomValues) c.getRandomValues(bytes)
  else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256)
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

/**
 * deps:
 *  capture({ onSamples(float32, rate) }) → Promise<{ stop() }>, or throws an
 *    error whose `kind` is 'denied', 'nomic', 'micbusy' or 'unsupported'
 *  send({ session, pcm, ask, signal }) → Promise<answer> (routes/recognize.py)
 *  forget(session)
 *  mic: { android, state(), ask(), settings(), listening(on) }
 *  hush: { quiet() → a note of what was playing, or null; back(note) }:
 *    Dannify's own music, paused while the microphone listens (it would
 *    drown the room's), and back when the sheet closes
 *  isOffline() · haptic(kind) · storage
 */
export function createRecognizer(deps) {
  const mic = deps.mic || {}
  const phase = ref('idle') // idle | permission | starting | listening | found | notfound | error
  const permission = ref('') // ask | denied | blocked, while phase is 'permission'
  const error = ref('')
  const seconds = ref(0)
  const level = ref(0)
  const result = shallowRef(null)
  const recent = shallowRef(readRecent(deps.storage))

  let run = 0
  let handle = null
  let recording = null
  let resampler = null
  let plan = null
  let session = ''
  let busy = false
  let controller = null
  let loudest = 0
  let micOff = false
  let saidListening = false
  // What was playing when listening began (deps.hush), until it is let go.
  let hushed = null

  function stopMic() {
    if (handle) {
      try {
        handle.stop()
      } catch {
        // already gone
      }
      handle = null
    }
    micOff = true
    if (saidListening && mic.listening) mic.listening(false)
    saidListening = false
  }

  function letGo() {
    if (controller) controller.abort()
    controller = null
    busy = false
    if (session && deps.forget) deps.forget(session)
    session = ''
  }

  function fail(kind) {
    stopMic()
    letGo()
    error.value = kind || 'failed'
    phase.value = 'error'
    if (deps.haptic) deps.haptic('reject')
  }

  function found(answer) {
    stopMic()
    if (controller) controller.abort()
    controller = null
    session = ''
    busy = false
    const item = { ...answer, at: Date.now() }
    result.value = item
    recent.value = addRecent(recent.value, item, deps.storage)
    phase.value = 'found'
    if (deps.haptic) deps.haptic('confirm')
  }

  function notFound() {
    stopMic()
    letGo()
    if (loudest < QUIET) {
      error.value = 'quiet'
      phase.value = 'error'
    } else {
      phase.value = 'notfound'
    }
    if (deps.haptic) deps.haptic('reject')
  }

  function request(ask) {
    const mine = run
    busy = true
    controller = new AbortController()
    const pcm = recording.view().slice()
    deps
      .send({ session, pcm, ask, signal: controller.signal })
      .then((answer) => {
        if (mine !== run || phase.value !== 'listening') return
        busy = false
        if (ask && answer && answer.found) return found(answer)
        tick()
      })
      .catch((err) => {
        if (mine !== run || phase.value !== 'listening') return
        busy = false
        const kind = errorKind(err)
        // Sound sent on its way only: the next ask sends all of it again.
        if (!ask && kind !== 'off' && kind !== 'offline') return tick()
        fail(kind)
      })
  }

  function tick() {
    if (phase.value !== 'listening' || !recording) return
    const action = plan.step(recording.seconds, busy)
    if (action) request(action === 'ask')
    else if (plan.done && !busy) notFound()
  }

  function onSamples(chunk, rate) {
    if (phase.value !== 'listening' || micOff) return
    if (!resampler || resampler.from !== rate) resampler = createResampler(rate, TARGET_RATE)
    const loud = levelOf(chunk)
    loudest = Math.max(loudest, loud)
    // Shown on a curve: a room's music is a small number.
    level.value = Math.max(level.value * 0.8, Math.min(1, Math.sqrt(loud) * 2.2))
    recording.add(toInt16(resampler.push(chunk)))
    seconds.value = Math.min(MOST, recording.seconds)
    if (recording.seconds >= MOST) stopMic()
    tick()
  }

  async function listen(mine) {
    phase.value = 'starting'
    seconds.value = 0
    level.value = 0
    loudest = 0
    micOff = false
    busy = false
    session = makeSession()
    plan = createPlan()
    recording = createRecording(MOST + 1)
    resampler = null
    // Said before the microphone is opened: Android lets the page have it
    // only while the screen says it is listening (Mic.kt).
    saidListening = true
    if (mic.listening) mic.listening(true)
    // Dannify's own song quiet first, once for all the tries in one opening.
    if (!hushed && deps.hush) hushed = deps.hush.quiet() || null
    // Listening from the moment it is open: the first sound is not lost.
    phase.value = 'listening'
    let opened
    try {
      opened = await deps.capture({ onSamples })
    } catch (err) {
      if (mine !== run) return
      return fail((err && err.kind) || 'failed')
    }
    if (mine !== run) {
      try {
        opened.stop()
      } catch {
        // gone
      }
      return
    }
    handle = opened
    if (deps.haptic) deps.haptic('tap')
  }

  async function start() {
    stop()
    const mine = ++run
    result.value = null
    error.value = ''
    permission.value = ''
    phase.value = 'starting'
    if (deps.isOffline && deps.isOffline()) return fail('offline')
    if (mic.android && mic.state) {
      const state = await mic.state()
      if (mine !== run) return
      if (state === 'none') return fail('nomic')
      if (state && state !== 'granted') {
        permission.value = state
        phase.value = 'permission'
        return
      }
    }
    await listen(mine)
  }

  /** The person said yes to the sheet's question: Android's own, then listening. */
  async function allow() {
    const mine = run
    const state = mic.ask ? await mic.ask() : 'granted'
    if (mine !== run || phase.value !== 'permission') return
    if (state === 'granted') return listen(mine)
    permission.value = state === 'blocked' ? 'blocked' : 'denied'
  }

  function openSettings() {
    if (mic.settings) mic.settings()
  }

  /** Back in Dannify (from Android's settings, say): allowed now, it listens. */
  async function resumed() {
    if (phase.value !== 'permission' || !mic.state) return
    const mine = run
    const state = await mic.state()
    if (mine !== run || phase.value !== 'permission') return
    if (state === 'granted') listen(mine)
    else if (state) permission.value = state
  }

  /** Stopped where it is, nothing said: closed, or put away. */
  function stop() {
    run += 1
    stopMic()
    letGo()
    recording = null
    if (phase.value === 'starting' || phase.value === 'listening' || phase.value === 'permission') phase.value = 'idle'
  }

  /** Put away while listening: the microphone goes off at once. */
  function hidden() {
    if (phase.value === 'listening' || phase.value === 'starting') stop()
  }

  function show(item) {
    stop()
    result.value = item
    phase.value = 'found'
  }

  function forgetRecent() {
    recent.value = clearRecent(deps.storage)
  }

  /** The sheet is done with: the song it paused plays on, unless `resume`
   *  is false (another was chosen to play instead). */
  function release(resume = true) {
    const note = hushed
    hushed = null
    if (note && resume && deps.hush) deps.hush.back(note)
  }

  return {
    phase,
    permission,
    error,
    seconds,
    level,
    result,
    recent,
    start,
    allow,
    openSettings,
    resumed,
    stop,
    hidden,
    show,
    forgetRecent,
    release,
  }
}
