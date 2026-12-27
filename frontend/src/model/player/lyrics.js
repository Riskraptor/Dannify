import { ref, computed, watch } from 'vue'
import API from '/src/model/api'
import { currentTime, currentTrack, duration, heardDelay, isPlaying, lyricsElsewhere, readStored, storeSetting, videoIdOf } from '/src/model/player/state'
import { play, seek } from '/src/model/player/transport'
import { isBetter } from '/src/model/lyrics/better'

// The synced lyrics of the track in the player: fetched as it starts, the
// line the playhead is on, the per-song offset and the versions to choose
// between.

// --- Synced lyrics state ---
export { lyricsElsewhere }
// The song whose lyrics these are: this device's, or the one controlled.
function songNow() {
  return lyricsElsewhere.value ? lyricsElsewhere.value.track : currentTrack.value
}
function lengthOf(track) {
  return Math.round(track.duration || (lyricsElsewhere.value ? 0 : duration.value) || 0)
}

export const lyricsLines = ref([]) // [{ time, text }]
export const lyricsPlain = ref(null)
export const lyricsLoading = ref(false)
// The last lookup went wrong (the server or a source failed): not the same
// as none found, and the panel says so, with a way to ask again.
export const lyricsFailed = ref(false)
export const activeLyricIndex = ref(-1)
export const lyricsOffset = ref(0) // seconds; positive = lyrics appear later
// Where the lyrics on screen came from, for the credit under them:
// { name: 'ytm' | 'lrclib', credit: 'Musixmatch', picked: true when chosen
// from a search }, or null (lyrics kept with a saved song).
export const lyricsSource = ref(null)
const lyricsMeta = ref({ title: '', artist: '' }) // for saving offsets
const lyricVersions = ref([]) // all synced versions [{synced, plain, about}]
export const lyricVersionIndex = ref(0) // which version is showing
export const lyricVersionCount = ref(0) // how many versions exist
let lyricsToken = 0

// Word by word: the line playing lights up as each word is sung
// (LyricWords.vue). On unless turned off in Settings.
const WORDS_KEY = 'dannify-lyrics-words'
export const wordByWord = ref(readStored(WORDS_KEY) !== '0')

export function setWordByWord(on) {
  wordByWord.value = !!on
  storeSetting(WORDS_KEY, on ? '1' : '0')
}

// --- Synced lyrics ---
function _lyricsParams(track) {
  // The recording itself, when it has one on YouTube: its own lyrics there
  // are asked for by it, beside LRCLIB's.
  const videoId = videoIdOf(track)
  const params = _songParams(track)
  if (videoId && !params.url) params.video_id = videoId
  return params
}

function _songParams(track) {
  if (track.type === 'local' && track.file) {
    // Send the file AND what we know about the track. The backend used to
    // get only the filename, so an online lookup could only go on whatever
    // tags the download happened to write. When those are thin (a missing
    // artist is enough) the lookup was skipped entirely, which is why
    // lyrics published for a downloaded song never came back.
    return {
      file: track.file,
      title: track.title || '',
      artist: track.artist || '',
      album: track.album || '',
      duration: lengthOf(track),
    }
  }
  if (track.spotify_url) return { url: track.spotify_url }
  return {
    title: track.title,
    artist: track.artist,
    album: track.album || '',
    duration: lengthOf(track),
  }
}

// The song whose lyrics are on screen.
let lyricsFor = null

function clearLyrics() {
  lyricsLines.value = []
  lyricsPlain.value = null
  activeLyricIndex.value = -1
  lyricVersions.value = []
  lyricVersionIndex.value = 0
  lyricVersionCount.value = 0
  lyricsSource.value = null
  lyricsFailed.value = false
}

/**
 * A new song: the last one's words go at once, and its lyrics are on their
 * way (*coming*) from now, though they are only asked for a moment later
 * (transport.js waits for the song's sound to have the line, and for a run
 * of skips to stop). Meanwhile the panel said "No lyrics found", and an
 * answer still out for the song before could land on this one.
 */
export function expectLyrics(coming = true) {
  lyricsToken++
  clearLyrics()
  lyricsFor = null
  lyricsLoading.value = coming
}

// How long after the first answer the lyrics are asked for again, while a
// slower source is still out (ms), and how many times.
export const BETTER_AFTER = 4500
const BETTER_TRIES = 2

function betterSoon(track, token, tries = BETTER_TRIES) {
  setTimeout(async () => {
    if (token !== lyricsToken || songNow() !== track) return
    try {
      const res = await API.getLyrics(_lyricsParams(track))
      if (token !== lyricsToken || songNow() !== track) return
      const data = res.data || {}
      if (isBetter(lyricsLines.value, data)) {
        lyricsLines.value = data.synced
        lyricsPlain.value = data.plain || lyricsPlain.value
        lyricsSource.value = data.source || lyricsSource.value
        updateActiveLyric()
      } else if (data.improving && tries > 1) {
        betterSoon(track, token, tries - 1)
      }
    } catch {
      // The words already shown stay.
    }
  }, BETTER_AFTER)
}

export async function loadLyricsForCurrent(forceRefresh = false) {
  const track = songNow()
  // Fetched again for the same song (refreshed, or new lyrics published for
  // it): the words on screen stay until the new ones are here, and stay if
  // none come. Cleared first, the panel blinked to its loading look and back.
  const again = forceRefresh && !!track && lyricsFor === track && (lyricsLines.value.length > 0 || !!lyricsPlain.value)
  if (!again) clearLyrics()
  lyricsFor = track
  if (!track) return
  const token = ++lyricsToken
  lyricsLoading.value = true
  try {
    const params = _lyricsParams(track)
    if (forceRefresh) params.refresh = 1
    const res = await API.getLyrics(params)
    if (token !== lyricsToken) return // a newer track took over
    const data = res.data || {}
    lyricsFailed.value = false
    if (again && !(data.synced && data.synced.length) && !data.plain) return false
    if (again) lyricVersions.value = []
    lyricsLines.value = data.synced || []
    lyricsPlain.value = data.plain || null
    lyricsSource.value = data.source || null
    lyricsOffset.value = typeof data.offset === 'number' ? data.offset : 0
    lyricVersionIndex.value =
      typeof data.version === 'number' ? data.version : 0
    lyricVersionCount.value =
      typeof data.version_count === 'number' ? data.version_count : 0
    lyricsMeta.value = {
      title: data.title || track.title || '',
      artist:
        data.artist ||
        (Array.isArray(track.artists) && track.artists[0]) ||
        (track.artist || '').split(',')[0].trim() ||
        '',
    }
    updateActiveLyric()
    // A slower source may still bring better lyrics (word by word where these
    // are line by line): asked again a moment later, and taken if so, while
    // the same song plays.
    if (data.improving && !forceRefresh) betterSoon(track, token)
    return true
  } catch (err) {
    if (token === lyricsToken && !again) {
      lyricsLines.value = []
      lyricsPlain.value = null
      lyricsOffset.value = 0
      // Switched off by the owner is said by the window itself (control.js).
      const data = err && err.response && err.response.data
      lyricsFailed.value = !(data && data.detail === 'switched_off')
    }
  } finally {
    if (token === lyricsToken) lyricsLoading.value = false
  }
  return false
}

export function updateActiveLyric(at) {
  const lines = lyricsLines.value
  if (!lines || lines.length === 0) {
    activeLyricIndex.value = -1
    return
  }
  // Apply the per-song offset: positive = lyrics appear later, so we compare
  // against (currentTime - offset).
  const away = lyricsElsewhere.value
  const now = away ? away.at : typeof at === 'number' ? at : currentTime.value
  const tNow = now - (away ? 0 : heardDelay.value) - lyricsOffset.value
  let idx = -1
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].time <= tNow + 0.25) idx = i
    else break
  }
  if (idx !== activeLyricIndex.value) activeLyricIndex.value = idx
}

export function seekToLyric(index) {
  const lines = lyricsLines.value
  if (index < 0 || index >= lines.length) return
  // Honour the offset so clicking a line jumps to where it actually plays.
  seek(lines[index].time + lyricsOffset.value)
  const away = lyricsElsewhere.value
  if (!(away ? away.playing : isPlaying.value)) play()
}

// Another device's song, controlled from here: its lyrics, and back to this
// device's own when the controls come back.
watch(
  () => (lyricsElsewhere.value ? lyricsElsewhere.value.track : undefined),
  () => loadLyricsForCurrent()
)
watch(lyricsElsewhere, (away) => away && updateActiveLyric())

// Manually re-fetch lyrics for the current track, bypassing all caches.
export function refreshLyrics() {
  return loadLyricsForCurrent(true)
}

function sameSong(a, b) {
  const norm = (s) =>
    String(s || '')
      .toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, '')
  return !!norm(a) && norm(a) === norm(b)
}

// Someone just published lyrics for a song. If it's the one on screen, pull
// them in, in place of the ones shown: indexing needs a beat, so give it a
// couple of tries rather than leaving the panel stubbornly empty.
async function onLyricsPublished(detail) {
  const track = songNow()
  if (!track || !detail) return
  const title = track.title || ''
  const artist = (track.artist || '').split(',')[0].trim()
  // Published as the song the player has, or as the tidier title the
  // editor gave it: either way, this song.
  const asPlayed = detail.songTitle && sameSong(detail.songTitle, title)
  if (!asPlayed && !sameSong(detail.track, title)) return
  if (!asPlayed && detail.artist && artist && !sameSong(detail.artist, artist)) return
  for (const wait of [0, 1500, 4000]) {
    if (wait) await new Promise((r) => setTimeout(r, wait))
    if (songNow() !== track) return
    if (await loadLyricsForCurrent(true)) return
  }
}

if (typeof window !== 'undefined') {
  window.addEventListener('dannify:lyrics-published', (e) => onLyricsPublished(e.detail))
}

// Nudge the lyric sync live (seconds). Updates the active line immediately.
export function adjustLyricsOffset(delta) {
  const next = Math.max(-30, Math.min(30, lyricsOffset.value + delta))
  lyricsOffset.value = Math.round(next * 10) / 10
  updateActiveLyric()
}

export function resetLyricsOffset() {
  lyricsOffset.value = 0
  updateActiveLyric()
}

// Persist the current offset for this song so it's shared with future users.
export function saveLyricsOffset() {
  const { title, artist } = lyricsMeta.value
  if (!title || !artist) return Promise.resolve()
  // The version by its fingerprint as well as its place: the place alone
  // pointed at another version once the list was ordered differently, and
  // picking the first was not kept at all.
  const shown = lyricVersions.value[lyricVersionIndex.value]
  return API.saveLyricsOffset(
    title,
    artist,
    lyricsOffset.value,
    lyricVersionCount.value > 1 ? lyricVersionIndex.value : undefined,
    shown && shown.pick ? shown.pick : undefined
  ).catch(() => {})
}

// Two lists of timed lines are the same lyrics, timed the same.
function sameLines(a, b) {
  if (!a || !b || a.length !== b.length || !a.length) return false
  return a.every((line, i) => Math.abs(line.time - b[i].time) < 0.06 && line.text === b[i].text)
}

/**
 * Every synced version of the current song's lyrics, fetched the first time
 * it is wanted. The list is a round trip, and the track can change while it
 * is out: switching version and then skipping once put the previous song's
 * lyrics on the new one.
 * @returns {Promise<boolean>} whether there is a list for this track
 */
export async function loadLyricVersions() {
  const track = songNow()
  if (!track) return false
  if (lyricVersions.value.length) return true
  const token = lyricsToken
  let versions = []
  let res = { data: {} }
  try {
    res = await API.getLyricVersions(_lyricsParams(track))
    versions = (res.data && res.data.versions) || []
  } catch {
    versions = []
  }
  if (token !== lyricsToken || songNow() !== track) return false
  lyricVersions.value = versions
  if (versions.length) {
    lyricVersionCount.value = versions.length
    // The picker marks the version on screen: the best match found at first
    // is not always the first in the list.
    const showing = versions.findIndex((v) => sameLines(v.synced, lyricsLines.value))
    if (showing >= 0) lyricVersionIndex.value = showing
    else if (res.data && typeof res.data.version === 'number' && res.data.version < versions.length) {
      lyricVersionIndex.value = res.data.version
    }
  }
  return versions.length > 0
}

/**
 * What the picker shows of each version: how it is timed, its length beside
 * the song's, how many lines, and how it starts.
 */
export const lyricVersionList = computed(() =>
  lyricVersions.value.map((v, index) => {
    const lines = v.synced || []
    return {
      index,
      about: v.about || {},
      preview: lines
        .map((l) => l.text)
        .filter(Boolean)
        .slice(0, 2),
    }
  })
)

/** Show version `index`, and keep it as this song's choice. */
export async function chooseLyricVersion(index) {
  if (!(await loadLyricVersions())) return
  const n = lyricVersions.value.length
  const at = ((index % n) + n) % n
  const v = lyricVersions.value[at]
  lyricVersionIndex.value = at
  lyricsLines.value = v.synced || []
  lyricsPlain.value = v.plain || null
  lyricsSource.value = (v.about && v.about.source_info) || lyricsSource.value
  lyricVersionCount.value = n
  updateActiveLyric()
  const track = songNow()
  if (track && track.type === 'local' && track.file) {
    // A saved song keeps it beside its file, offline and after a restart.
    const { file, ...hints } = _lyricsParams(track)
    API.keepLyricVersion(file, at, hints).catch(() => {})
    // The timing correction is kept for the song as before.
    if (lyricsOffset.value) saveLyricsOffset()
    return
  }
  // Kept with the song's timing, so it is the one shown next time too.
  saveLyricsOffset()
}

// Cycle to the next synced lyric version (when there are several).
export async function switchLyricVersion(dir = 1) {
  if (!(await loadLyricVersions())) return
  if (lyricVersions.value.length <= 1) return
  await chooseLyricVersion(lyricVersionIndex.value + dir)
}

/**
 * Line the lyrics up with the song by the line being heard now: the words
 * move so that line is the one playing. Easier than working out by ear
 * whether they are early or late, and by how much.
 */
export function alignLyricToNow(index) {
  const line = lyricsLines.value[index]
  if (!line || typeof line.time !== 'number') return
  const next = Math.max(-30, Math.min(30, (currentTime.value || 0) - line.time))
  lyricsOffset.value = Math.round(next * 10) / 10
  updateActiveLyric()
}

export function prefetchLyrics(track) {
  if (!track) return
  // Asked exactly as the song will ask when it plays, so what is warmed is
  // what is wanted.
  if (!(track.type === 'local' && track.file) && !track.spotify_url && !track.title) return
  const params = _lyricsParams(track)
  if (!(track.type === 'local' && track.file)) params.duration = Math.round(track.duration || 0)
  API.getLyrics(params).catch(() => {})
}

// --- Lyrics found by hand (LyricsSearch.vue) ---

/** What the search starts from: the song as the lyrics were asked for. */
export function lyricsQuery() {
  const track = songNow()
  if (!track) return null
  const params = _lyricsParams(track)
  return {
    title: lyricsMeta.value.title || track.title || '',
    artist: lyricsMeta.value.artist || (track.artist || '').split(',')[0].trim(),
    album: track.album || '',
    duration: lengthOf(track),
    video_id: params.video_id || '',
  }
}

/** Make a search result the song's lyrics: shown at once, kept for it. */
export async function pickLyrics(result) {
  const track = songNow()
  if (!track || !result) return false
  const query = lyricsQuery()
  const params = _lyricsParams(track)
  const body = { id: result.id, title: query.title, artist: query.artist, album: query.album, duration: query.duration }
  if (params.file) Object.assign(body, params)
  await API.chooseLyrics(body)
  if (songNow() !== track) return true
  lyricsToken++
  lyricsLoading.value = false
  lyricsFailed.value = false
  lyricVersions.value = []
  lyricVersionIndex.value = 0
  lyricVersionCount.value = (result.synced || []).length ? -1 : 0
  lyricsLines.value = result.synced || []
  lyricsPlain.value = result.plain || null
  lyricsSource.value = { name: result.source, credit: result.credit || '', picked: true }
  updateActiveLyric()
  return true
}

/** Forget lyrics picked by hand: the sources are asked again. */
export async function useAutomaticLyrics() {
  const query = lyricsQuery()
  if (!query) return
  await API.chooseLyrics({ clear: true, title: query.title, artist: query.artist }).catch(() => {})
  await loadLyricsForCurrent(true)
}
