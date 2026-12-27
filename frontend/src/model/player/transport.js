import API from '/src/model/api'
import { useUi } from '/src/model/ui'
import { paused as ownerPaused, stopIfOff } from '/src/model/control'
import { rememberPlayed } from '/src/model/recent'
import { keepsPlace, resumeAt } from '/src/model/player/resume'
import {
  GAPLESS_OVERLAP,
  MANUAL_FADE,
  audio,
  cancelTransition,
  deck,
  elementTime,
  engine,
  ensureAudio,
  lineToSpare,
  otherDeck,
  pauseQuietly,
  retire,
  silenceRetiring,
  takeDeck,
} from '/src/model/player/decks'
import { thumbnail } from '/src/model/thumbs'
import { expectLyrics, loadLyricsForCurrent, prefetchLyrics } from '/src/model/player/lyrics'
import { syncMediaSession, syncPositionState } from '/src/model/player/mediaSession'
import { keepPitch } from '/src/model/player/mixer'
import { ensureShuffleOrder, nextIndex, prevIndex } from '/src/model/player/order'
import { extendWithRadio } from '/src/model/player/radio'
import { fillMissingDetails, needsDetails, restartWaiting } from '/src/model/player/recovery'
import { saveSession } from '/src/model/player/session'
import { cancelSleep, sleepFading, sleepMode } from '/src/model/player/sleep'
import {
  applyVolume,
  ensureLocalGain,
  ensureStreamDuration,
  gainOfTrack,
  loudnessOf,
  loudnessReady,
  normalizeLoudness,
  noteLoudness,
  trackGain,
} from '/src/model/player/sound'
import {
  VOLUME_KEY,
  bumpPlayGen,
  clipLoopEnd,
  clipLoopStart,
  currentIndex,
  currentTime,
  currentTrack,
  duration,
  frameTime,
  isBuffering,
  isMuted,
  isPlaying,
  noAutoAdvance,
  notePause,
  playGen,
  seeks,
  playbackRate,
  playlist,
  repeatMode,
  setStreamBaseOffset,
  shuffle,
  videoIdOf,
  volume,
} from '/src/model/player/state'

// Live radio's own part (model/radio/playback.js), read the first time a
// station is played, put back or fails; *then* is given it.
export function radioPart(then = () => {}) {
  return import('/src/model/radio/playback').then(then).catch(() => {})
}
const onAir = () => (currentTrack.value || {}).type === 'radio'

// Playing, pausing, seeking and moving from one track to the next: the
// controls on the play bar and everything a change of track sets going.

const _ui = useUi()
// One-shot guard for the auto-open-lyrics-on-first-play affordance.
let _lyricsAutoOpened = false

// Warm the next stream's cache file (and lyrics) so advancing the queue is
// instant and lyrics are ready before the next track even starts.
let prefetchTimer = null

// Its picture, before it is needed: the play bar draws it small (a kept
// copy, model/thumbs.js) and Now Playing draws it whole.
function warmArtwork(track) {
  const cover = track && track.cover
  if (!cover) return
  thumbnail(cover, 56).catch(() => {})
  if (typeof Image === 'function') {
    const img = new Image()
    img.decoding = 'async'
    img.src = cover
  }
}

function prefetchNext() {
  clearTimeout(prefetchTimer)
  // Not for ever: a song left paused is not going to fill up.
  let looks = 30
  const look = () => {
    if (looks-- > 0 && !lineToSpare()) {
      prefetchTimer = setTimeout(look, 2000)
      return
    }
    // The track that plays next, which under shuffle is not the next row.
    const nxt = playlist.value[nextIndex()]
    // A live station has nothing to fetch ahead: no lyrics, no length.
    if (!nxt || nxt === currentTrack.value || nxt.type === 'radio') return
    // What "Up next" shows of it, before it plays.
    if (needsDetails(nxt)) fillMissingDetails(nxt)
    if (nxt.type === 'stream' && nxt.video_id) {
      // prefetch=1 → server transcodes the next track to cache in background.
      // Its loudness comes with it, so it starts at the right level.
      API.getStreamInfo(nxt.video_id, 1)
        .then((res) => {
          const data = (res && res.data) || {}
          if (data.duration > 0 && !(nxt.duration > 0)) nxt.duration = data.duration
          noteLoudness(nxt, data.loudness_db)
        })
        .catch(() => {})
    } else if (nxt.type === 'local') {
      ensureLocalGain(nxt)
    }
    prefetchLyrics(nxt)
    warmArtwork(nxt)
  }
  prefetchTimer = setTimeout(look, 500)
}

// A run of skips, Next or Back pressed again and again: the songs passed
// over are shown as they go by, but not fetched. Pointing the player at a
// song has the backend find its stream, which it carries through to the end
// even once the song is skipped, and asks its length, its loudness and its
// lyrics besides: on a phone, eight presses in a row left the song wanted
// sixteen seconds behind seven nobody would hear. The song stopped on is
// fetched a moment after the last press.
// A listening room (model/room/engine.js) answers for the player while one
// is joined: a guest follows the host, so what a guest presses is the room's
// to answer, and what a host does the room passes on. `hook(kind, detail)`
// returns true when the room has answered it. The room's own moves go
// through asRoom() and are not asked about.
//
// Another of this person's devices (model/devices/engine.js) answers first
// while this one controls it: what is pressed here plays there. Its hook
// sees 'next', 'prev', 'toggle', 'volume', 'volumeBy', 'mute', 'shuffle' and
// 'repeat' too, which a room's hook declines.
let roomHook = null
let remoteHook = null
let roomActing = false
export function setRoomHook(fn) {
  roomHook = fn || null
}
export function setRemoteHook(fn) {
  remoteHook = fn || null
}
export function asRoom(fn) {
  roomActing = true
  try {
    return fn()
  } finally {
    roomActing = false
  }
}
export function roomTakes(kind, detail) {
  if (roomActing) return false
  if (remoteHook && remoteHook(kind, detail) === true) return true
  return !!roomHook && roomHook(kind, detail) === true
}

// A room's guest drifting from the host plays a touch faster or slower until
// it is back in step (2% is not heard as a change of pitch).
let rateNudge = 1
export function nudgeRate(factor = 1) {
  if (factor === rateNudge) return
  rateNudge = factor
  if (!audio) return
  try {
    audio.playbackRate = playbackRate.value * factor
  } catch {
    // a rate the element refuses: the room seeks instead
  }
}
/** Where the song really is, to the millisecond, for a room's clock. */
export function exactTime() {
  return elementTime()
}

const BURST_MS = 700
const SETTLE_MS = 280
// When Next or Back was last pressed: only presses make a run. A song
// ending, or one that would not play, moves on at once as it always did.
let lastByHand = -Infinity
let pendingLoad = null

/** A song chosen in a run of skips and not fetched yet: fetched now, and
 *  played when *play* says so. Whether there was one. */
function loadPending(play = false) {
  const pending = pendingLoad
  if (!pending) return false
  pendingLoad = null
  clearTimeout(pending.timer)
  if (play) pending.autoplay = true
  pending.run()
  return true
}

// A song's lyrics come after its sound: on a weak line they took the line from
// it, and it stuttered for as long as they took. A good line has plenty in hand
// a moment after the song starts, so nothing is noticed there; a weak one has
// them a little later, and never not at all.
const LYRICS_LOOK_MS = 300
const LYRICS_LOOKS = 40
function lyricsWhenThereIsRoom(track, gen, looks = LYRICS_LOOKS) {
  if (gen !== playGen) return
  if (track.type !== 'stream' || looks <= 0 || lineToSpare()) {
    loadLyricsForCurrent()
    return
  }
  setTimeout(() => lyricsWhenThereIsRoom(track, gen, looks - 1), LYRICS_LOOK_MS)
}

// *autoplay* false loads the track and leaves it paused, for a change of
// track the listener did not ask to hear (removing the playing one while
// paused).
// *again*: the same song started over (a retry, its online copy taking over
// from a saved file that went), which is not another listen to record.
// *startAt*: from there, and not a moment of anywhere else first.
export function playAt(index, { autoplay = true, fade = null, again = false, byHand = false, startAt = 0 } = {}) {
  if (index < 0 || index >= playlist.value.length) return
  if (ownerPaused.value && autoplay) return
  if (roomTakes('playAt', { index, byHand, autoplay })) return
  rateNudge = 1
  // Songs from the internet switched off by the owner (model/control.js):
  // said, and the player stays where it is rather than run down the queue
  // trying each one. Saved music still plays.
  if (['stream', 'radio'].includes(playlist.value[index].type) && stopIfOff('streaming')) return
  ensureAudio()
  cancelTransition()
  const track = playlist.value[index]
  const live = track.type === 'radio'
  // An episode, or anything long, goes on from where it was left, and its
  // place is kept as it plays (resume.js, places.js).
  if (keepsPlace(track)) {
    const resumed = !again && !startAt && !roomActing ? resumeAt(track) : 0
    if (resumed) startAt = resumed
    import('/src/model/player/places').then((m) => resumed && m.sayResumed(resumed, () => seek(0))).catch(() => {})
  }
  // With the engine, the next song goes on the other deck: the one that was
  // playing fades out by itself (briefly when picked by hand, over the
  // crossfade when it ran out), so a change never cuts or clicks.
  let preloaded = false
  if (engine && deck) {
    const incoming = otherDeck()
    if (incoming) {
      const outgoing = deck
      const playing = !!(outgoing.el.src && !outgoing.el.paused)
      retire(outgoing, fade != null ? fade : playing ? MANUAL_FADE : 0)
      // Not one that could not be fetched while it waited (the line was down):
      // played as it was, it had nothing to give and no word of that came, and
      // the spinner never stopped.
      preloaded = incoming.preloaded === track && !!incoming.el.src && !incoming.el.error
      incoming.preloaded = null
      takeDeck(incoming)
      deck.setFade(fade != null && fade > GAPLESS_OVERLAP ? 0 : 1)
    }
  }
  const a = audio
  currentIndex.value = index
  if (shuffle.value) ensureShuffleOrder()
  const now = typeof performance !== 'undefined' ? performance.now() : Date.now()
  const burst = byHand && now - lastByHand < BURST_MS
  if (byHand) lastByHand = now
  if (pendingLoad) {
    clearTimeout(pendingLoad.timer)
    pendingLoad = null
  }
  // Bump the generation token so any in-flight async work (duration/lyrics
  // fetches, the previous stream's media events) from the prior track is
  // ignored: this prevents "wrong audio / wrong metadata" races when the
  // user switches tracks quickly.
  bumpPlayGen()
  // Asked to play from now, whatever happens next. Nothing buffers until it is.
  isPlaying.value = !!autoplay
  isBuffering.value = autoplay && (track.type === 'stream' || live)
  setStreamBaseOffset(0)
  // Point the element at the new track and let it do the rest. This used to
  // clear the src and call load() first, on the theory that the old buffer
  // needed flushing. Assigning a new src already discards it, and the
  // teardown had a cost: with no source the browser drops its media session,
  // so Windows tore the now-playing flyout down and rebuilt it on every
  // skip. That is the blink.
  try {
    pauseQuietly(a)
  } catch {
    // ignore
  }
  currentTime.value = startAt
  frameTime.value = startAt
  duration.value = track.duration || 0
  // The old song's lyrics go at once, and the new one's are on their way
  // (lyrics.js expectLyrics); a station has none to wait for. The same song
  // started over keeps them.
  if (!again) expectLyrics(!live)
  // The song's level before its first note (see loudnessCache).
  trackGain.value = gainOfTrack(track)
  track.gain = trackGain.value
  applyVolume(true)
  const gen = playGen
  const d = deck
  const pending = { autoplay, timer: 0, run: null }
  // Everything that reaches the network for this song: its stream, its
  // length and loudness, its lyrics, its listen. At once, or, in a run of
  // skips, once the run stops here.
  pending.run = () => {
    if (gen !== playGen) return
    if (!preloaded) {
      a.src = track.url
    }
    // Set before it has loaded, this is where it starts: the first thing heard
    // is the right place, not the top of the song and then a jump.
    if (!preloaded || startAt) a.currentTime = startAt
    // Re-apply playback rate: browsers reset it to 1.0 on src change.
    try {
      // Live radio at another speed would run out, or fall behind.
      a.playbackRate = live ? 1 : playbackRate.value
      a.preservesPitch = keepPitch.value
    } catch {
      // ignore
    }
    const info = track.type === 'stream' ? ensureStreamDuration(track) : ensureLocalGain(track)
    if (pending.autoplay) {
      const begin = () => {
        if (gen !== playGen) return
        trackGain.value = gainOfTrack(track)
        applyVolume(true)
        if (engine) engine.resume()
        startElement(a)
        if (d && fade != null && fade > GAPLESS_OVERLAP) d.fadeTo(1, fade)
      }
      // Waiting on the measurement only when it changes something: levelling
      // on, a song YouTube measures, and nothing known about it yet.
      if (normalizeLoudness.value && videoIdOf(track) && loudnessOf(track) === undefined) {
        loudnessReady(track, info, 700).then(begin)
      } else {
        begin()
      }
    }
    // A station is not a song: no lyrics, no listen kept, nothing on Home's
    // "played lately" (its own list is the radio's: model/radio/playback.js).
    if (live) {
      if (!again) radioPart((m) => m.stationStarted(track))
    } else if (!again) lyricsWhenThereIsRoom(track, gen)
    if (needsDetails(track)) fillMissingDetails(track)
    if (!again && !live) {
      rememberPlayed(track)
      // For whoever keeps a history of listens (the YouTube Music account).
      if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
        window.dispatchEvent(new CustomEvent('dannify:played', { detail: track }))
      }
    }
    // Warm the next track (stream cache + lyrics) regardless of type.
    prefetchNext()
  }
  if (burst && !preloaded) {
    pendingLoad = pending
    pending.timer = setTimeout(() => loadPending(), SETTLE_MS)
  } else {
    pending.run()
  }
  // What the system's controls and the lock screen show: the song chosen,
  // at once, whether or not it is fetched yet.
  syncMediaSession()
  saveSession()
  // First-play affordance: surface the lyrics panel the very first time
  // the user plays something this session, so they see the headline
  // feature immediately. After that, respect whatever panel state they
  // chose: closing the panel mid-session won't be undone by the next
  // track change. Never pop it over the content on small windows.
  if (
    !_lyricsAutoOpened &&
    _ui.autoOpenLyrics.value &&
    _ui.panel.value == null &&
    !_ui.panelFloating.value
  ) {
    _ui.openPanel('lyrics')
  }
  _lyricsAutoOpened = true
}

// Ask the element to play. A browser can refuse without a word: nothing is
// coming, so nothing goes on saying it is on its way.
function startElement(a) {
  a.play().catch((err) => {
    if (a === audio && err && err.name === 'NotAllowedError') {
      isPlaying.value = false
      isBuffering.value = false
    } else if (a === audio && a.error) {
      // It failed before this was asked, so it will not say so again: what
      // recovers a song that fails has to hear of it.
      a.dispatchEvent(new Event('error'))
    }
  })
}

export function play() {
  // Paused by the owner: nothing plays until it lifts (model/gate.js).
  if (ownerPaused.value) return
  if (roomTakes('play')) return
  if (playlist.value.length === 0) return
  const a = ensureAudio()
  if (currentIndex.value < 0) {
    // The head of the play order: the first row, or under shuffle the first
    // of the shuffled order, which is what "Up next" shows.
    playAt(Math.max(0, nextIndex()))
    return
  }
  // Chosen in a run of skips and not fetched yet: fetched now, and played.
  if (loadPending(true)) {
    isPlaying.value = true
    return
  }
  // Stopped for want of a connection: from where it stopped, on a new try.
  if (restartWaiting()) return
  if (!a.src) {
    a.src = playlist.value[currentIndex.value].url
    // A station played again (put back, or paused): radio's own part follows it.
    if (onAir()) radioPart()
  }
  // Playing again while the sleep timer fades out means "not yet".
  if (sleepFading) cancelSleep()
  if (engine) engine.resume()
  isPlaying.value = true
  startElement(a)
}

export function pause() {
  if (roomTakes('pause')) return
  // A song stopped on in a run of skips stays put, not playing, when it comes.
  if (pendingLoad) pendingLoad.autoplay = false
  // Whatever was going to start it again (a retry, the connection coming back)
  // now has its answer.
  notePause()
  if (audio) audio.pause()
  // Live radio lets its stream go: played again it is live again, not where
  // it was, and nothing is fetched in between.
  if (audio && onAir()) {
    audio.removeAttribute('src')
    audio.load()
  }
  // Paused means paused, not still "loading".
  isPlaying.value = false
  isBuffering.value = false
  cancelTransition()
  silenceRetiring()
}

/** This device's own speaker or headphones are giving out music right now
 *  (not a room's or another device's say-so, and not just loading). */
export function soundingHere() {
  return !!audio && !audio.paused && isPlaying.value
}

export function toggle() {
  if (roomTakes('toggle')) return
  if (isPlaying.value) pause()
  else play()
}

export function seek(seconds) {
  // Live radio has no length to move along.
  if (onAir()) return
  if (roomTakes('seek', { seconds })) return
  // A line looped in the lyrics editor ends when the song is moved
  // somewhere else: kept, it pulled the song straight back into the line.
  if (clipLoopStart.value != null && (seconds < clipLoopStart.value - 0.05 || seconds > clipLoopEnd.value + 0.05)) {
    clipUnloop()
  }
  const a = ensureAudio()
  // Clamp to the end only once the end is known. A stream still waiting on
  // its length reports 0, and clamping to that sent every seek (+10 s
  // included) back to the start of the song.
  const d = duration.value
  const max = Number.isFinite(d) && d > 0 ? d : Infinity
  const clamped = Math.max(0, Math.min(max, seconds))
  // For BOTH local files AND streams: just move the playhead.
  // The byte-range proxy lets the browser request the right offset
  // natively (``Range: bytes=N-``) so streams seek just like local files.
  try {
    a.currentTime = clamped
  } catch {
    // Some browsers reject the assignment on a length-less <audio>
    // element. As a last resort, fall through to the legacy server-side
    // seek path that re-spawns ffmpeg with -ss.
    const track = currentTrack.value
    if (track && track.type === 'stream') {
      setStreamBaseOffset(clamped)
      const base =
        track.video_id && /^[A-Za-z0-9_-]{11}$/.test(track.video_id)
          ? API.streamURL(track.video_id)
          : track.url.split('&t=')[0]
      a.src = `${base}${base.includes('?') ? '&' : '?'}t=${Math.floor(clamped)}&force_mp3=1`
      isBuffering.value = true
      startElement(a)
    }
  }
  currentTime.value = clamped
  frameTime.value = clamped
  seeks.value++
  // A change near the end was planned from the old position.
  cancelTransition()
  syncPositionState()
}

/** A step back or on from where the song is (the keyboard's arrows): from
 *  where it is on another device while that one is controlled. */
export function seekBy(delta) {
  if (roomTakes('seekBy', { delta })) return
  seek((currentTime.value || 0) + delta)
}

export function seekRatio(ratio) {
  if (!duration.value) return
  seek(duration.value * Math.max(0, Math.min(1, ratio)))
}

// ─── Playback rate (used by the sync editor for slow-mo syncing) ───
export function setPlaybackRate(rate) {
  const clamped = Math.max(0.25, Math.min(2.5, Number(rate) || 1.0))
  playbackRate.value = clamped
  if (audio) {
    try {
      audio.playbackRate = clamped
    } catch {
      // ignore: some browsers refuse rates outside [0.5, 2.0]
    }
  }
}

// ─── Clip-loop helpers ───
// Loop the audio between [start, end]. The sync editor wraps a single
// lyric line so the user can re-stamp it without rewinding. Pass null
// to either bound (or call clipUnloop) to disable.
export function clipLoop(start, end) {
  const s = Math.max(0, Number(start) || 0)
  const e = Math.max(s + 0.2, Number(end) || s + 0.2)
  clipLoopStart.value = s
  clipLoopEnd.value = e
  // Jump the playhead in immediately so the user hears the loop start.
  seek(s)
  if (!isPlaying.value) play()
}

export function clipUnloop() {
  clipLoopStart.value = null
  clipLoopEnd.value = null
}

export function setVolume(v) {
  const clamped = Math.max(0, Math.min(1, v))
  if (roomTakes('volume', { v: clamped })) return
  volume.value = clamped
  applyVolume()
  try {
    localStorage.setItem(VOLUME_KEY, String(clamped))
  } catch {
    // ignore
  }
  if (clamped > 0 && isMuted.value) {
    isMuted.value = false
    if (audio && !engine) audio.muted = false
    applyVolume()
  }
}

/** The keyboard's volume steps: from the volume there while another device
 *  is controlled. */
export function volumeBy(delta) {
  if (roomTakes('volumeBy', { delta })) return
  setVolume(volume.value + delta)
}

export function toggleMute() {
  if (roomTakes('mute')) return
  isMuted.value = !isMuted.value
  if (engine) applyVolume()
  else if (audio) audio.muted = isMuted.value
}

// Next and Back are the listener's, pressed by hand, unless *auto* says the
// player moved on by itself (a song ending, one that would not play).
export function next({ auto = false } = {}) {
  if (!auto && roomTakes('next')) return
  const i = nextIndex()
  if (i < 0) {
    // The last of a list of radio stations: round to the first again, never
    // on into a mix of songs.
    if (onAir()) {
      if (currentIndex.value > 0) playAt(0, { byHand: !auto })
      return
    }
    // A room's guest has no queue of its own to run on: the host says what
    // comes next, not a station of this device's.
    if (roomTakes('radio', { auto })) return
    const gen = playGen
    extendWithRadio().then((extended) => {
      // Only stop if nothing else took over while the station loaded.
      if (!extended && gen === playGen) pause()
    })
    return
  }
  playAt(i, { byHand: !auto })
}

export function prev() {
  if (roomTakes('prev')) return
  ensureAudio()
  // Where the song really is: on the fallback stream the element counts from
  // where that stream started, not from the top of the song.
  if (elementTime() > 3 && !onAir()) {
    seek(0)
    return
  }
  const i = prevIndex()
  if (i < 0) return
  playAt(i, { byHand: true })
}

export function onEnded() {
  // Live radio does not end: its line dropped, and it is taken up again.
  if (onAir()) {
    radioPart((m) => m.stationEnded())
    return
  }
  // "Stop after this song": it has ended, so stop here.
  if (sleepMode.value === 'track') {
    cancelSleep()
    isPlaying.value = false
    return
  }
  if (repeatMode.value === 'one') {
    seek(0)
    if (audio) startElement(audio)
    return
  }
  // Ended is not playing, unless the next song says otherwise a line from here.
  isPlaying.value = false
  // The lyrics sync editor sets this flag: when on, just stop at the
  // end instead of yanking the user to the next song mid-sync.
  if (noAutoAdvance.value) {
    return
  }
  next({ auto: true })
}
