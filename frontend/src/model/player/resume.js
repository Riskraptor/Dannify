import { videoIdOf } from '/src/model/player/state'

// Where you stopped in a podcast's episode, or in anything long enough to be
// heard in more than one go (a mix, a talk, an album in one video): it plays
// on from there the next time it is started (player/transport.js playAt).
// Only the reading is here, with the app; keeping the place as it is
// listened to, and the podcast pages' view of it, are in player/places.js,
// fetched the first time such a track plays.

export const PLACES_KEY = 'dn.resume'
/** Anything this long (seconds) keeps its place, as an episode always does. */
export const LONG = 20 * 60
// Not in the first half minute (a look in is not a place), nor in the last.
export const EDGE = 30

export function readPlaces() {
  try {
    const kept = JSON.parse(localStorage.getItem(PLACES_KEY) || '{}')
    return kept && typeof kept === 'object' && !Array.isArray(kept) ? kept : {}
  } catch {
    return {}
  }
}

export function placeKey(track) {
  const vid = videoIdOf(track)
  return vid || (track && track.file ? `f:${track.file}` : '')
}

export function isEpisode(track) {
  return !!(track && track._song && track._song.podcast)
}

/** Whether *track* keeps its place: an episode, or anything long; never radio. */
export function keepsPlace(track, length = 0) {
  return !!track && track.type !== 'radio' && (isEpisode(track) || (length || track.duration || 0) >= LONG)
}

/** Where to start *track* again, in seconds, or 0. */
export function resumeAt(track) {
  if (!track || track.type === 'radio') return 0
  const p = readPlaces()[placeKey(track)]
  return p && !p.done && p.at > EDGE ? p.at : 0
}
