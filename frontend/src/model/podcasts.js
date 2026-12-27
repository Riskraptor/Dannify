import { computed, shallowRef } from 'vue'
import { places } from '/src/model/player/places'

// Podcasts from YouTube Music: the shows subscribed to, kept on this device
// (no account needed), and the episodes part-heard, from where each one was
// stopped (model/player/places.js keeps that, for anything long).

const SUBS_KEY = 'dn.podcasts'

function read() {
  try {
    const list = JSON.parse(localStorage.getItem(SUBS_KEY) || '[]')
    return Array.isArray(list) ? list.filter((s) => s && typeof s.id === 'string' && s.id.startsWith('MPSP')) : []
  } catch {
    return []
  }
}

export const subscriptions = shallowRef(read())

export function isSubscribed(id) {
  return subscriptions.value.some((s) => s.id === id)
}

/** Subscribe to the show, or stop; whether subscribed now. */
export function toggleSubscription(show) {
  const on = !isSubscribed(show.id)
  const rest = subscriptions.value.filter((s) => s.id !== show.id)
  subscriptions.value = on ? [{ id: show.id, name: show.name || '', cover: show.cover || '', author: show.author || '' }, ...rest] : rest
  try {
    localStorage.setItem(SUBS_KEY, JSON.stringify(subscriptions.value))
  } catch {
    // blocked or full: kept for this run
  }
  return on
}

/** How far into an episode (by its video id): `{ at, len, done }`, or null. */
export function progressOf(videoId) {
  const p = places.value[videoId]
  return p ? { at: p.at || 0, len: p.len || 0, done: !!p.done } : null
}

/** The share of an episode heard, 0 to 1 (a played one is whole). */
export function heardShare(p) {
  if (!p) return 0
  if (p.done) return 1
  return p.len > 0 ? Math.min(1, Math.max(0, p.at / p.len)) : 0
}

/** Minutes left in a part-heard episode, at least one. */
export function minutesLeft(p) {
  if (!p || p.done || !(p.len > 0)) return 0
  return Math.max(1, Math.round((p.len - p.at) / 60))
}

/** Episodes started and not finished, the latest first. */
export const continueListening = computed(() =>
  Object.values(places.value)
    .filter((p) => p && p.ep && !p.done && p.at > 0)
    .sort((a, b) => (b.when || 0) - (a.when || 0))
    .slice(0, 12)
)

/** An episode kept in "Continue listening", as the song the player plays. */
export function episodeSong(p) {
  const ep = p.ep
  return {
    song_id: ep.v,
    video_id: ep.v,
    name: ep.t,
    artists: [ep.s],
    album_name: ep.s,
    cover_url: ep.c,
    duration: p.len,
    url: `https://music.youtube.com/watch?v=${ep.v}`,
    source: 'youtube',
    podcast: true,
    podcast_id: ep.p || '',
  }
}

// Topics offered before anything is searched, each a search in the window's
// language (podcasts.topic.<id>).
export const TOPICS = ['news', 'comedy', 'crime', 'history', 'business', 'science', 'health', 'sport', 'faith', 'tech']
