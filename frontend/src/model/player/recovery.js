import { watch } from 'vue'
import API from '/src/model/api'
import { useLibrary } from '/src/model/library'
import { useLibraryIndex } from '/src/model/libraryIndex'
import { rememberPlayed } from '/src/model/recent'
import {
  reportNetworkFailure,
  useConnectivity,
  whenOnline,
} from '/src/model/connectivity'
import { toast } from '/src/model/toast'
import { paused as ownerPaused } from '/src/model/control'
import { repairFiles } from '/src/model/repair'
import { t } from '/src/i18n'
import { audio, elementTime, pauseQuietly } from '/src/model/player/decks'
import { loadLyricsForCurrent } from '/src/model/player/lyrics'
import { syncMediaSession } from '/src/model/player/mediaSession'
import { hasNextInOrder } from '/src/model/player/order'
import { removeFromQueue } from '/src/model/player/queue'
import { scheduleSessionSave } from '/src/model/player/session'
import { musicLink } from '/src/model/player/sessionFormat'
import {
  YT_ID,
  currentIndex,
  currentTime,
  currentTrack,
  duration,
  isBuffering,
  isPlaying,
  pausePresses,
  playGen,
  playlist,
  videoIdOf,
} from '/src/model/player/state'
import { next, playAt, radioPart } from '/src/model/player/transport'

// When a track will not play: a saved file that has gone or broken, a stream
// that failed, a run of either. And the details a track came without (an
// online copy, an entry an older version saved thinly), asked for as it
// comes up.

const connectivity = useConnectivity()

// The button on a "would not play" message for a saved track in the library.
// *force* is for a file the backend thinks is fine: it failed here all the
// same, and a fresh copy is still the fix.
export function repairAction(file, force = false) {
  if (!file) return {}
  return {
    timeout: 9000,
    action: { label: t('repair.action'), run: () => repairFiles([file], { force }) },
  }
}

// Consecutive saved files that would not play, reset by the first that
// does. Stops one click walking a whole queue of dead tracks.
let deadRun = 0
// How many times a stream has been tried again since it last played. Most
// failures are for a moment: an address that ran out, a line that dropped.
const streamRetries = new WeakMap()
const STREAM_RETRIES = 2
const DEAD_RUN_LIMIT = 3
// How long a song waiting for its connection goes on saying so. Then it says it
// has stopped, as it has, and still carries on by itself when the line is back
// (or sooner, if Play is pressed).
export const WAITS_FOR = 2 * 60 * 1000
// And by itself only for so long. A song stopped this long ago is no longer what
// anyone expects to hear, and a phone in a pocket should not start singing an
// hour later because it found a signal. Play still brings it back.
export const RESUMES_WITHIN = 30 * 60 * 1000
// The audio element's own "this could not be read" codes.
const MEDIA_ERR_DECODE = 3
const MEDIA_ERR_SRC_NOT_SUPPORTED = 4
// A moment before trying again, longer each time, and uneven: if the network
// dropped everything at once, nothing should come back at once.
export function retryDelay(attempt, random = Math.random) {
  return Math.min(4000, 600 * 2 ** Math.max(0, attempt - 1)) * (0.6 + 0.4 * random())
}

// ---------------------------------------------------------------------------
// Saved songs that are not saved any more
// ---------------------------------------------------------------------------
// A song deleted from this computer (here, or in Explorer) is usually still
// on YouTube Music. The queue used to find out by trying: the song failed,
// a message said it "may have been moved or deleted", and it was skipped,
// though it would have played perfectly well online.

const _library = useLibrary()

/** The YouTube Music copy of a saved song, or null when it has none. */
function onlineCopyOf(track) {
  const vid = track && track.video_id
  if (!vid || !YT_ID.test(vid)) return null
  return {
    type: 'stream',
    file: null,
    song_id: vid,
    video_id: vid,
    spotify_url: '',
    url: API.streamURL(vid),
    // Its picture was in the file. YouTube Music's is asked for when the
    // song comes up (one request, not one per song in a long queue).
    cover: '',
    title: track.title || '',
    artist: track.artist || '',
    album: track.album || '',
    duration: track.duration || 0,
    savedCopyGone: true,
  }
}

// A YouTube or Spotify track without what the views show: the online copy of
// a saved song (its picture was in the file), or an entry a version before
// this one wrote down thinly. Asked for once per run, as each one comes up
// to play and as its row comes into view in the queue: only for the next
// song, the rest of "Up next" was a column of blank squares. A few at a
// time, so a long queue scrolled through is not a flood of requests.
export function needsDetails(track) {
  if (!track || track.type !== 'stream') return false
  if (!videoIdOf(track) && !track.spotify_url) return false
  return !track.title || !track.artist || !track.cover
}

const detailsAsked = new Set()
const DETAILS_AT_ONCE = 3
let detailsRunning = 0
const detailsWaiting = []

function nextDetails() {
  while (detailsRunning < DETAILS_AT_ONCE && detailsWaiting.length) {
    const run = detailsWaiting.shift()
    detailsRunning++
    run().finally(() => {
      detailsRunning--
      nextDetails()
    })
  }
}

/** Ask for a track's missing details; the song about to play goes first. */
export function fillMissingDetails(track, { soon = true } = {}) {
  const vid = videoIdOf(track)
  const key = vid || track.spotify_url
  if (!key || detailsAsked.has(key)) return
  detailsAsked.add(key)
  const run = () => askDetails(track, vid, key)
  if (soon) detailsWaiting.unshift(run)
  else detailsWaiting.push(run)
  nextDetails()
}

function askDetails(track, vid, key) {
  return API.resolveStream(vid ? musicLink(vid) : track.spotify_url)
    .then((res) => {
      const song = (res && res.data) || {}
      const names = Array.isArray(song.artists) ? song.artists : []
      const hadNames = !!track.title && !!track.artist
      // Only what is missing: what the track already says was right.
      if (!track.title && song.name) track.title = song.name
      if (!track.artist && names.length) track.artist = names.join(', ')
      if (!track.album && song.album_name) track.album = song.album_name
      if (!track.cover && song.cover_url) track.cover = song.cover_url
      if (!track.duration && song.duration > 0) track.duration = song.duration
      if (!track._song) {
        track._song = {
          ...song,
          song_id: track.song_id || song.song_id || vid,
          video_id: vid || song.video_id || '',
          name: track.title,
          artists: names.length ? names : track.artist ? track.artist.split(', ') : [],
          album_name: track.album,
          cover_url: track.cover,
          duration: track.duration,
        }
        delete track._song.stream_url
        delete track._song.stream_mime
      }
      scheduleSessionSave()
      if (currentTrack.value !== track) return
      if (!duration.value && track.duration) duration.value = track.duration
      syncMediaSession()
      // The lookup that ran without a title found nothing to look up.
      if (!hadNames) loadLyricsForCurrent()
      // Its tile on Home now has the picture and the names.
      rememberPlayed(track)
    })
    .catch(() => {
      // Offline, or YouTube said no: asked again the next time it comes up.
      detailsAsked.delete(key)
    })
}

// This song on this device, if it is: what plays when the online copy cannot.
function savedCopyOf(track) {
  let file = ''
  try {
    file = useLibraryIndex().localFileFor(track)
  } catch {
    return null // the index is not read yet: nothing known about a saved copy
  }
  if (!file || track.savedCopyGone) return null
  return {
    ...track,
    type: 'local',
    file,
    url: API.downloadFileURL(file),
    cover: track.cover || API.coverFileURL(file),
  }
}

// What went wrong, for the listener: what happened, that their music is safe,
// and what happens next.
const SAID_FOR = {
  dns: 'player.whyDns',
  timeout: 'player.whyTimeout',
  refused: 'player.whyRefused',
  unavailable: 'player.whyUnavailable',
  undecodable: 'player.whyUndecodable',
}

/** Why the backend says a stream failed: one word, or '' for "it looks fine". */
function askWhy(track) {
  const vid = videoIdOf(track)
  if (!vid || !API.streamCheck) return Promise.resolve('')
  return API.streamCheck(vid).then(
    (res) => {
      const data = (res && res.data) || {}
      return data.ok ? '' : String(data.reason || 'refused')
    },
    () => '' // no answer from our own backend: nothing more is known
  )
}

/** Put the online copy in a saved song's place and play it from *at*. */
function useOnlineCopy(index, copy, at = 0) {
  if (index < 0 || index >= playlist.value.length) return
  const list = [...playlist.value]
  list[index] = copy
  playlist.value = list
  playAt(index, { again: true, startAt: at > 1 ? at : 0 })
}

// A song stopped for want of a connection: { track, at }.
let waiting = null

/** Play pressed on a song waiting for its connection: it is tried again now,
 *  from where it stopped. Whether there was one. */
export function restartWaiting() {
  const stopped = waiting
  if (!stopped) return false
  waiting = null
  if (currentTrack.value !== stopped.track) return false
  playAt(currentIndex.value, { again: true, startAt: stopped.at })
  return true
}

// Trying for the song is over, and nothing is coming.
function stopTrying() {
  isPlaying.value = false
  isBuffering.value = false
}

// The playing element failed. A saved file is asked why before anything is
// said; a stream is retried, waited on while offline, or skipped.
export function onPlaybackError() {
  // Requests refused during the owner's pause are not the song's fault:
  // nothing is marked failed or skipped (gate.js revives the player after).
  if (ownerPaused.value) return
  const track = currentTrack.value
  if (!track) return
  // A live station tries its other addresses, then says so (radio/playback.js).
  if (track.type === 'radio') {
    radioPart((m) => m.stationFailed(track))
    return
  }
  if (track.type !== 'stream') {
    isBuffering.value = false
    // A saved file that will not play. This used to return here and do
    // nothing at all: no message, no skip, just a track sitting there that
    // was never going to start.
    //
    // Then it said so and skipped, which is right for one bad file and
    // wrong for a folder of them: skipping raises the next error, which
    // skips again, so one click walked the whole queue and stacked a toast
    // for every track in it. What looked like three failures was one, three
    // deep. So it stops after a few in a row, and says that instead.
    const err = audio.error
    console.error('[player] audio error', {
      code: err && err.code,
      message: err && err.message,
      networkState: audio.networkState,
      readyState: audio.readyState,
      src: audio.currentSrc,
    })
    // Why, first: the audio element cannot say (a 404 and a 409 both reach
    // it as MEDIA_ERR_SRC_NOT_SUPPORTED), so the server is asked. A file
    // that is simply not there any more is not a failure at all when the
    // song is on YouTube Music: it goes on from there, where it was.
    const src = audio.currentSrc
    const gen = playGen
    const at = currentTime.value
    fetch(src, { method: 'HEAD' })
      .then(
        (probe) => probe.status,
        () => 0
      )
      .then((status) => {
        if (gen !== playGen || currentTrack.value !== track) return
        const copy = status === 404 ? onlineCopyOf(track) : null
        if (copy) useOnlineCopy(currentIndex.value, copy, at)
        else savedTrackFailed(track, err, src, status)
      })
    return
  }
  const gen = playGen
  const presses = pausePresses
  // Where the sound stopped: the element knows to the moment, the bar only
  // from its last tick.
  const at = elementTime() || currentTime.value
  const title = track.title || t('common.unknownTrack')
  const mediaCode = audio && audio.error ? audio.error.code : 0
  // It stopped here, and from here it starts again. An element only standing
  // still could pick up by itself in the meantime and be heard over all this.
  pauseQuietly()
  // Still asked to play, and "loading" while it is looked into, not a frozen bar.
  isBuffering.value = true
  // It is on this device: no need to wait on the network at all.
  const saved = savedCopyOf(track)
  if (saved) {
    toast(t('player.savedCopyPlaying', { title }), { key: `saved-copy:${saved.file}` })
    useOnlineCopy(currentIndex.value, saved, at)
    return
  }
  const stillThisSong = () => gen === playGen && currentTrack.value === track
  // Moved on from, or paused: then it is not this song's to start again.
  const stillWanted = () => stillThisSong() && presses === pausePresses
  const waitForConnection = () => {
    // Died because the network did: carry on when it is back. "Loading" for
    // only so long: it has stopped, and a spinner going round for an hour
    // tells nobody anything.
    const stopped = { track, at }
    waiting = stopped
    const since = Date.now()
    const quiet = setTimeout(() => {
      if (stillWanted() && waiting === stopped) stopTrying()
    }, WAITS_FOR)
    whenOnline(() => {
      clearTimeout(quiet)
      if (waiting !== stopped || Date.now() - since > RESUMES_WITHIN) return
      waiting = null
      if (!stillWanted()) return
      playAt(currentIndex.value, { again: true, startAt: at })
    })
  }
  // Wait for the verdict: the old code read "online" before the check
  // had run, so the first failure of a real outage never armed the
  // resume, and a failure while online just left the player sitting
  // there "playing" with no sound and a frozen bar.
  reportNetworkFailure().then(async (isOnline) => {
    if (!stillWanted()) return
    if (!isOnline && track.savedCopyGone && hasNextInOrder()) {
      // Its saved copy has gone and there is no connection to play it
      // from. Waiting here would hold up every saved song after it.
      toast(t('player.notSavedOffline', { title }), {
        key: 'not-saved-offline',
      })
      next({ auto: true })
      return
    }
    if (!isOnline) {
      waitForConnection()
      return
    }
    // Online, so something about the stream itself. The element cannot say
    // what, so the backend is asked. (An address that ran out has been
    // replaced by the time this answers, and comes back as fine.)
    let why = await askWhy(track)
    if (!stillWanted()) return
    if (why === 'offline') {
      toast(t('net.offline'), { icon: 'ph:wifi-slash', timeout: 6000, key: 'net' })
      waitForConnection()
      return
    }
    const tried = streamRetries.get(track) || 0
    // The stream is fine and arrived, and this device still could not read it.
    if (!why && tried > 0 && (mediaCode === MEDIA_ERR_DECODE || mediaCode === MEDIA_ERR_SRC_NOT_SUPPORTED)) {
      why = 'undecodable'
    }
    // The song itself is gone, or this device cannot read it: trying again
    // would only make the listener wait to hear the same thing.
    const hopeless = why === 'unavailable' || why === 'undecodable'
    if (!hopeless && tried < STREAM_RETRIES) {
      streamRetries.set(track, tried + 1)
      setTimeout(() => {
        if (!stillWanted()) return
        playAt(currentIndex.value, { again: true, startAt: at })
      }, retryDelay(tried + 1))
      return
    }
    streamRetries.delete(track)
    stopTrying()
    deadRun += 1
    if (deadRun >= DEAD_RUN_LIMIT) {
      toast(t('player.manyStreamsFailed'), { tone: 'error', timeout: 9000 })
      deadRun = 0
      return
    }
    toast(t(SAID_FOR[why] || 'player.streamFailed', { title }), { tone: 'error', timeout: 9000 })
    if (hasNextInOrder()) next({ auto: true })
  })
}

// The first track to start after a run of ones that would not.
export function noteStarted() {
  deadRun = 0
  const track = currentTrack.value
  if (track) streamRetries.delete(track)
}

// A saved song that would not play, and has no online copy to go to.
function savedTrackFailed(track, err, src, status) {
  // Skipping raises the next error, which skips again, so one click on a
  // folder of bad files walked the whole queue and stacked a toast for each.
  // It stops after a few in a row, and says that instead.
  deadRun += 1
  if (deadRun >= DEAD_RUN_LIMIT) {
    toast(t('player.manyUnplayable'), { tone: 'error' })
    stopTrying()
    deadRun = 0
    return
  }
  const title = track.title || t('common.unknownTrack')
  const index = currentIndex.value
  if (status === 404) {
    // Not there any more, and nowhere else to play it from: said once, and
    // out of the queue so it does not come round again.
    toast(t('player.fileGone', { title }), { key: `gone:${track.file}` })
    if (hasNextInOrder()) next({ auto: true })
    else stopTrying()
    if (playlist.value[index] === track) removeFromQueue(index)
    return
  }
  // A 409 is the backend's answer for a container this installation has no
  // key for: the file is right there, so it is offered a repair rather than
  // a hint that it was moved. Named, so two broken songs are two messages,
  // each with its own Repair button.
  const kind = status === 409 || (err && err.code === 3) ? 'fileUnreadable' : 'fileUnplayable'
  const file = track.file && /\/downloads\//.test(src) ? track.file : ''
  toast(t(`player.${kind}`, { title }), {
    tone: 'error',
    ...(kind === 'fileUnreadable' ? repairAction(file, status !== 409) : {}),
  })
  if (hasNextInOrder()) next({ auto: true })
  else stopTrying()
}

// Put the queue right whenever the library is read again (a download, a
// delete here, a file moved in Explorer, coming back to the window): a saved
// song whose file has gone plays from its new place if it was only moved,
// from YouTube Music if it is there, and otherwise leaves the queue, before
// it ever comes up. The playing song is left to finish what it has.
function settleMissingSaved() {
  if (!_library.loaded.value || _library.error.value) return
  const list = playlist.value
  if (!list.length) return
  const saved = new Set()
  const byVideo = new Map()
  for (const tr of _library.tracks.value) {
    if (!tr || !tr.file) continue
    saved.add(tr.file)
    if (tr.video_id && !tr.problem) byVideo.set(tr.video_id, tr.file)
  }
  let swapped = null
  const gone = []
  list.forEach((tr, i) => {
    if (!tr || tr.type !== 'local' || !tr.file || saved.has(tr.file)) return
    if (i === currentIndex.value) return
    const moved = tr.video_id && byVideo.get(tr.video_id)
    const replacement = moved
      ? { ...tr, file: moved, url: API.downloadFileURL(moved), cover: API.coverFileURL(moved) }
      : onlineCopyOf(tr)
    if (replacement) (swapped || (swapped = [...list]))[i] = replacement
    else gone.push(i)
  })
  if (swapped) playlist.value = swapped
  for (const i of gone.reverse()) removeFromQueue(i)
}
watch([() => _library.tracks.value, () => _library.loaded.value], settleMissingSaved)
