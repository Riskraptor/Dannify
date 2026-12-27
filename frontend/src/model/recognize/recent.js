// Name that song: the songs named lately, kept on this device only, newest
// first, for the listening sheet's short list.

export const RECENT_KEY = 'dannify-recognized'
export const RECENT_MOST = 12

function storageOf(storage) {
  if (storage) return storage
  try {
    return globalThis.localStorage || null
  } catch {
    return null
  }
}

/** Only what the list shows and plays, checked for its kind. */
export function keepable(found) {
  if (!found || typeof found.title !== 'string' || !found.title) return null
  const text = (v, most = 300) => (typeof v === 'string' ? v.slice(0, most) : '')
  const match = found.match && typeof found.match === 'object' && (found.match.video_id || found.match.song_id) ? found.match : null
  return {
    title: text(found.title),
    artist: text(found.artist),
    album: text(found.album),
    cover: /^https:\/\//.test(found.cover || '') ? text(found.cover, 1000) : '',
    isrc: text(found.isrc, 20),
    query: text(found.query) || [found.title, found.artist].filter(Boolean).join(' '),
    match,
    at: Number(found.at) || Date.now(),
  }
}

export function readRecent(storage) {
  const s = storageOf(storage)
  if (!s) return []
  try {
    const list = JSON.parse(s.getItem(RECENT_KEY) || '[]')
    return Array.isArray(list) ? list.map(keepable).filter(Boolean).slice(0, RECENT_MOST) : []
  } catch {
    return []
  }
}

function write(list, storage) {
  const s = storageOf(storage)
  if (!s) return
  try {
    if (list.length) s.setItem(RECENT_KEY, JSON.stringify(list))
    else s.removeItem(RECENT_KEY)
  } catch {
    // Full or blocked: the list is simply not kept this time.
  }
}

const same = (a, b) => a.title.toLowerCase() === b.title.toLowerCase() && a.artist.toLowerCase() === b.artist.toLowerCase()

/** The list with *found* first (once: named again, it moves up). */
export function addRecent(list, found, storage) {
  const item = keepable(found)
  if (!item) return list
  const next = [item, ...list.filter((x) => !same(x, item))].slice(0, RECENT_MOST)
  write(next, storage)
  return next
}

export function clearRecent(storage) {
  write([], storage)
  return []
}
