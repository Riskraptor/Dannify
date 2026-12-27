import { createEngine } from '/src/model/audioEngine'
import { updateActiveLyric } from '/src/model/player/lyrics'
import { syncMediaSession, syncPositionState } from '/src/model/player/mediaSession'
import { applyEq, balance, crossfade, gapless, mono } from '/src/model/player/mixer'
import { nextIndex } from '/src/model/player/order'
import { noteStarted, onPlaybackError } from '/src/model/player/recovery'
import { scheduleSessionSave } from '/src/model/player/session'
import { sleepMode } from '/src/model/player/sleep'
import { applyVolume, ensureStreamDuration } from '/src/model/player/sound'
import {
  clipLoopEnd,
  clipLoopStart,
  currentTime,
  currentTrack,
  duration,
  frameTime,
  heardDelay,
  isBuffering,
  isPlaying,
  noAutoAdvance,
  playGen,
  playlist,
  repeatMode,
  streamBaseOffset,
} from '/src/model/player/state'
import { onEnded, playAt } from '/src/model/player/transport'
import { warmRadio } from '/src/model/player/radio'

// The audio elements and what they report. With the sound engine there are
// two decks, so the next song can load and fade in on one while the last one
// fades out on the other; without it, one element does everything.

let frameLoop = 0

// A song can go quiet without the element saying so: a line dropping leaves it
// "playing" with nothing arriving. So its clock is watched while it should be
// moving, and what the screen says follows what is really happening.
const STALL_CHECK_MS = 1000
const SAYS_BUFFERING_AFTER = 3 // seconds with the clock standing still
export const GIVES_UP_AFTER = 30 // then it is treated as having failed
let stallTimer = 0
let stalledFor = 0
let stallAt = -1

function watchForStall() {
  stalledFor = 0
  stallAt = -1
  if (stallTimer || typeof setInterval !== 'function') return
  stallTimer = setInterval(checkStall, STALL_CHECK_MS)
}

function stopWatchingForStall() {
  if (stallTimer) clearInterval(stallTimer)
  stallTimer = 0
  stalledFor = 0
}

function checkStall() {
  if (!audio || audio.paused || audio.ended || !audio.src) return
  if (!isPlaying.value) return
  const at = audio.currentTime
  if (at !== stallAt) {
    stallAt = at
    stalledFor = 0
    if (isBuffering.value && !audio.seeking && audio.readyState >= 3) isBuffering.value = false
    return
  }
  stalledFor += STALL_CHECK_MS / 1000
  if (stalledFor >= SAYS_BUFFERING_AFTER) isBuffering.value = true
  if (stalledFor >= GIVES_UP_AFTER) {
    stalledFor = 0
    onPlaybackError()
  }
}

export function elementTime() {
  if (!audio) return currentTime.value
  const track = currentTrack.value
  if (track && track.type === 'stream' && streamBaseOffset > 0) {
    return streamBaseOffset + audio.currentTime
  }
  return audio.currentTime
}

function tick() {
  frameLoop = 0
  if (!audio || audio.paused || document.hidden) return
  frameTime.value = elementTime()
  heardDelay.value = outputDelay()
  updateActiveLyric(frameTime.value)
  frameLoop = requestAnimationFrame(tick)
}

function startFrameClock() {
  if (!frameLoop && typeof requestAnimationFrame === 'function') {
    frameLoop = requestAnimationFrame(tick)
  }
}

function stopFrameClock() {
  if (frameLoop && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(frameLoop)
  frameLoop = 0
  frameTime.value = currentTime.value
}

export let audio = null

/** What the sound engine says is between the music and the ear, to the
 *  hundredth of a second (0 without the engine, or where it cannot say). */
function outputDelay() {
  const ctx = engine && engine.ctx
  if (!ctx) return 0
  const d = (Number(ctx.outputLatency) || 0) + (Number(ctx.baseLatency) || 0)
  return Math.round(Math.max(0, Math.min(0.6, d)) * 100) / 100
}
// The sound engine (see audioEngine.js), or null where there is none and the
// element's own volume does the work. *deck* is the one playing; the other
// waits, holds the next song ready, or fades out the last one.
export let engine = null
let engineTried = false
export let deck = null
const decks = []
// How long a song fades out when another is picked by hand, so a skip does
// not click. Automatic changes use the crossfade (or the gapless overlap).
export const MANUAL_FADE = 0.25
export const GAPLESS_OVERLAP = 0.12

export function ensureAudio() {
  if (audio) return audio
  if (!engineTried) {
    engineTried = true
    const made = createEngine()
    engine = made.available ? made : null
  }
  audio = makeElement()
  if (engine) {
    try {
      deck = engine.attach(audio)
      decks.push(deck)
      applyEq()
      engine.setBalance(balance.value)
      engine.setMono(mono.value)
    } catch {
      // The element would not join the graph: play without the engine.
      engine = null
      deck = null
    }
  }
  applyVolume(true)
  return audio
}

// The deck that is not playing, made the first time it is needed.
export function otherDeck() {
  if (!engine) return null
  if (decks.length < 2) {
    try {
      decks.push(engine.attach(makeElement()))
    } catch {
      return null
    }
  }
  return decks.find((d) => d !== deck) || null
}

// The waiting deck becomes the one that plays.
export function takeDeck(d) {
  deck = d
  audio = d.el
}

function stopElement(el) {
  try {
    el.pause()
  } catch {
    // already stopped
  }
  el.removeAttribute('src')
  try {
    el.load()
  } catch {
    // nothing to unload
  }
}

// The song that was playing goes quiet on its own deck and then stops,
// while the next one starts on the other.
// The player stopping an element for its own reasons (a change of song, a song
// being mended): nobody asked for the music to stop, so it is not a pause.
const ownPauses = new WeakSet()
export function pauseQuietly(el = audio) {
  if (!el || el.paused) return
  ownPauses.add(el)
  el.pause()
}

export function retire(d, seconds) {
  if (!d || !d.el.src) return
  d.preloaded = null
  if (d.el.paused || seconds <= 0.01) {
    stopElement(d.el)
    return
  }
  d.fadeTo(0, seconds).then(() => {
    if (d !== deck) stopElement(d.el)
  })
}

// Stop anything still fading out (a pause, the sleep timer).
export function silenceRetiring() {
  for (const d of decks) if (d !== deck && d.el.src) stopElement(d.el)
}

// The next song, loaded on the waiting deck before it is needed: gapless
// means starting it the instant this one stops, and that only works if it is
// already there.
function preloadNext(i) {
  const nxt = playlist.value[i]
  if (!engine || !nxt) return
  const d = otherDeck()
  if (!d || (d.preloaded === nxt && !d.el.error)) return
  if (d.el.src && !d.el.paused) return // still fading out the last one
  d.preloaded = nxt
  d.el.preload = 'auto'
  d.el.src = nxt.url
  try {
    d.el.load()
  } catch {
    // it loads when played
  }
}

/**
 * The next song, on the waiting deck early in this one, so Next starts it
 * at once whenever it is pressed. It used to be loaded only in the last
 * seconds, for a crossfade, and a skip before then started from nothing.
 *
 * A few seconds in, when it is clear this one is being listened to: counted
 * from each start, so a song paused before then still gets it when it goes on.
 */
const PREPARE_AFTER_MS = 6000
let prepareTimer = 0
function prepareSoon() {
  clearTimeout(prepareTimer)
  prepareTimer = setTimeout(prepareNext, PREPARE_AFTER_MS)
}

// Seconds of the song being heard already here and not yet played.
function inHand(el) {
  const got = el && el.buffered
  if (!got) return Infinity
  try {
    for (let i = got.length - 1; i >= 0; i--) {
      if (got.start(i) <= el.currentTime + 0.5) return got.end(i) - el.currentTime
    }
  } catch {
    return Infinity
  }
  return 0
}

/**
 * Whether anything else may use the line. On a weak one, the next song, its
 * lyrics and its picture took it from the song being heard: at 220 kbit/s that
 * song started eighteen seconds late and then stopped, on a line with room for
 * it. So they wait until there is plenty of this one in hand, or none is needed.
 */
const PLENTY_S = 20
export function lineToSpare() {
  if (!audio || !audio.src) return true
  const left = (Number.isFinite(audio.duration) ? audio.duration : Infinity) - audio.currentTime
  return inHand(audio) >= Math.min(PLENTY_S, left)
}

export function prepareNext() {
  if (!audio || audio.paused) return
  if (!lineToSpare()) {
    prepareSoon()
    return
  }
  if (repeatMode.value === 'one' || noAutoAdvance.value || clipLoopStart.value != null) return
  const i = nextIndex()
  if (i >= 0) preloadNext(i)
  // Nothing after this one: the mix autoplay goes on with is asked for now,
  // not once the music has stopped (radio.js).
  else warmRadio()
}

// --- Crossfade and gapless: the change to the next song, near the end ---
let transitionTimer = 0
let transitionFor = -1
function plannedOverlap() {
  if (!engine) return -1
  if (repeatMode.value === 'one' || noAutoAdvance.value || clipLoopStart.value != null) return -1
  if (sleepMode.value === 'track') return -1
  if (crossfade.value > 0) return crossfade.value
  return gapless.value ? GAPLESS_OVERLAP : -1
}
function maybeTransition() {
  if (!audio || audio.paused || transitionFor === playGen) return
  const overlap = plannedOverlap()
  if (overlap < 0) return
  const d = duration.value
  // Short tracks (an intro, a skit) are not faded over half their length.
  if (!(d > 0) || d < overlap * 2 + 4) return
  const remaining = d - elementTime()
  if (remaining > overlap + 20) return
  const i = nextIndex()
  if (i < 0) return
  preloadNext(i)
  if (remaining > overlap + 1.5) return
  transitionFor = playGen
  const gen = playGen
  const rate = audio.playbackRate || 1
  transitionTimer = setTimeout(() => {
    transitionTimer = 0
    if (gen !== playGen || !audio || audio.paused) {
      if (gen === playGen) transitionFor = -1
      return
    }
    const j = nextIndex()
    if (j >= 0) playAt(j, { fade: overlap })
  }, Math.max(0, ((remaining - overlap) / rate) * 1000))
}
export function cancelTransition() {
  clearTimeout(transitionTimer)
  transitionTimer = 0
  transitionFor = -1
}

let visibilityHooked = false
function makeElement() {
  const el = new Audio()
  el.preload = 'metadata'
  // Only the deck that is playing speaks for the player. The other one's
  // events (its fade-out ending, its src being cleared) are not news.
  const on = (type, fn) =>
    el.addEventListener(type, (e) => {
      if (el === audio) fn(e)
    })
  on('timeupdate', () => {
    const track = currentTrack.value
    // With the byte-range proxy the browser knows the real currentTime
    // for streams too: no need for the virtual clock anymore. The
    // ``streamBaseOffset`` shim is only kept for the legacy ``?t=`` /
    // ffmpeg fallback path; it's 0 on the happy path.
    if (track && track.type === 'stream' && streamBaseOffset > 0) {
      currentTime.value = streamBaseOffset + audio.currentTime
    } else {
      currentTime.value = audio.currentTime
    }
    // Paused, seeking or hidden: the frame clock is not running, so the slow
    // clock is what the bar shows.
    if (!frameLoop) frameTime.value = currentTime.value
    scheduleSessionSave()
    // Clip-loop wrap-around: if a region is active and the playhead has
    // crossed the end, jump back to the start. Used by the sync editor
    // so the user can re-stamp a single line without rewinding the song.
    const ls = clipLoopStart.value
    const le = clipLoopEnd.value
    if (ls != null && le != null && audio && currentTime.value >= le) {
      try {
        audio.currentTime = ls
      } catch {
        // ignore: some streams reject assignment briefly post-seek
      }
    }
    updateActiveLyric()
    maybeTransition()
  })
  on('loadedmetadata', () => {
    const track = currentTrack.value
    // Byte-range proxy streams now expose a real numeric duration via
    // Content-Length: use it directly. Only fall back to /api/stream/info
    // if for some reason the browser still reports Infinity/NaN (e.g.
    // the legacy ffmpeg path is in effect).
    if (track && track.type === 'stream') {
      if (isFinite(audio.duration) && audio.duration > 0) {
        duration.value = audio.duration
      } else if (!duration.value) {
        ensureStreamDuration(track)
      }
      return
    }
    if (isFinite(audio.duration) && audio.duration > 0) {
      duration.value = audio.duration
    } else {
      const track = currentTrack.value
      if (track && track.type === 'stream' && !duration.value) {
        ensureStreamDuration(track)
      }
    }
  })
  on('durationchange', () => {
    const track = currentTrack.value
    if (track && track.type === 'stream') return // length-less remux
    if (isFinite(audio.duration) && audio.duration > 0) {
      duration.value = audio.duration
    }
  })
  on('waiting', () => {
    isBuffering.value = true
    syncMediaSession()
  })
  on('stalled', () => {
    if (!audio.paused && audio.readyState < 3) isBuffering.value = true
  })
  on('playing', () => {
    isBuffering.value = false
    noteStarted()
    syncMediaSession()
  })
  on('canplay', () => {
    // Ready is not playing: asked to play, it stays "loading" until the
    // element says it has started.
    if (audio.paused && !isPlaying.value) isBuffering.value = false
  })
  on('ended', onEnded)
  on('error', onPlaybackError)
  on('play', () => {
    isPlaying.value = true
    if (engine) engine.resume()
    syncMediaSession()
    startFrameClock()
    watchForStall()
    prepareSoon()
  })
  // Not through on(): whichever deck it is, one of our own is used up here.
  el.addEventListener('pause', () => {
    const ours = ownPauses.delete(el)
    if (el !== audio) return
    if (engine) engine.idleSoon()
    stopFrameClock()
    stopWatchingForStall()
    // The end of a song pauses it too: what comes next is onEnded's to say.
    if (ours || el.ended) return
    isPlaying.value = false
    isBuffering.value = false
    syncMediaSession()
  })
  on('seeked', () => {
    frameTime.value = elementTime()
    syncPositionState()
  })
  on('durationchange', syncPositionState)
  on('ratechange', syncPositionState)
  // Ended or failed without pausing: nothing to draw, so no loop either.
  on('ended', stopFrameClock)
  on('error', stopFrameClock)
  on('emptied', stopFrameClock)
  on('ended', stopWatchingForStall)
  on('error', stopWatchingForStall)
  if (!visibilityHooked && typeof document !== 'undefined' && document.addEventListener) {
    visibilityHooked = true
    // A hidden window draws nothing; the loop stops and picks up on return.
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && audio && !audio.paused) startFrameClock()
    })
  }
  return el
}
