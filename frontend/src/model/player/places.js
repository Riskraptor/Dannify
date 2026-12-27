import { shallowRef, watch } from 'vue'
import { toast } from '/src/model/toast'
import { t } from '/src/i18n'
import { currentTime, currentTrack, duration, isPlaying } from '/src/model/player/state'
import { EDGE, LONG, PLACES_KEY, isEpisode, placeKey, readPlaces } from '/src/model/player/resume'

// Keeping the place of an episode or a long play as it is listened to (every
// ten seconds of it, when it is paused, when another track takes over, and
// as the app goes), for player/resume.js to start it from, and the podcast
// pages to show how far in each episode is. Near the end it counts as
// played, and starts from the top again. Fetched by player/transport.js the
// first time such a track plays, and by the podcast pages.

const MOST = 300
const EVERY = 10

/** key -> { at, len, done, when, ep? }: ep is an episode's own details
 *  ({ v, t, s, c, p }: id, title, show, picture, the show's id), so it can
 *  be listed and played again without asking for anything. */
export const places = shallowRef(readPlaces())

function keep(next) {
  const keys = Object.keys(next)
  if (keys.length > MOST) {
    keys.sort((a, b) => (next[b].when || 0) - (next[a].when || 0))
    for (const k of keys.slice(MOST)) delete next[k]
  }
  places.value = next
  try {
    localStorage.setItem(PLACES_KEY, JSON.stringify(next))
  } catch {
    // blocked or full: kept for this run
  }
}

export function notePlace(track, at, length) {
  const key = placeKey(track)
  if (!key || !(length > 0) || track.type === 'radio') return
  if (!isEpisode(track) && length < LONG) return
  const before = places.value[key]
  if (!before && at < EDGE) return
  const done = at >= length - EDGE
  const entry = { at: done ? 0 : Math.floor(at), len: Math.floor(length), done, when: Date.now() }
  if (isEpisode(track)) {
    const s = track._song
    entry.ep = { v: key, t: track.title || s.name || '', s: s.album_name || track.album || '', c: track.cover || s.cover_url || '', p: s.podcast_id || '' }
  } else if (before && before.ep) entry.ep = before.ep
  if (before && before.at === entry.at && before.done === done) return
  keep({ ...places.value, [key]: entry })
}

/** Mark an episode played, or not played (from the top next time). */
export function markPlayed(key, done = true) {
  const before = places.value[key]
  if (!before) return
  keep({ ...places.value, [key]: { ...before, at: 0, done, when: Date.now() } })
}

/** Said when a track picks up where it was left, with a way back to the top. */
export function sayResumed(at, startOver) {
  const total = Math.floor(at)
  const time = `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
  toast(t('podcasts.resumed', { time }), {
    icon: 'ph:clock-counter-clockwise',
    key: 'resumed',
    action: { label: t('podcasts.startOver'), run: startOver },
  })
}

let seen = null
function flush() {
  if (seen) notePlace(seen.track, seen.at, seen.len)
}
watch(
  currentTrack,
  (track, was) => {
    if (seen && seen.track === was) flush()
    seen = null
  },
  { flush: 'sync' }
)
watch(currentTime, (at) => {
  const track = currentTrack.value
  if (!track || track.type === 'radio') return
  if (!seen || seen.track !== track) seen = { track, at, len: 0, wrote: at }
  seen.at = at
  seen.len = duration.value || track.duration || 0
  if (Math.abs(at - seen.wrote) >= EVERY) {
    seen.wrote = at
    flush()
  }
})
watch(isPlaying, (playing) => {
  if (!playing) flush()
})
if (typeof window !== 'undefined') window.addEventListener('pagehide', flush)
