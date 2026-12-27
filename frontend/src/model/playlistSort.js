import { sortedBy } from '/src/model/textSort'

// The ways a playlist of the listener's own can be shown (kept with it on the
// backend, Backend/dannify/playlists.py SORTS). Only a way of looking: the
// rows come back in a new order, the playlist's own order is never touched,
// and each row keeps its `playlistIndex`, its place in that order, so
// removing a song still finds the right one.

export const SORTS = ['custom', 'title', 'artist', 'added', 'length']

/** The sort a playlist is shown in: one it knows, else the listener's own order. */
export function sortOf(playlist) {
  const s = playlist && playlist.sort
  return SORTS.includes(s) ? s : 'custom'
}

function firstArtist(row) {
  const a = (row.artists || [])[0]
  return (a && (typeof a === 'string' ? a : a.name)) || ''
}

function addedAt(row) {
  const t = row.entry && row.entry.added
  return typeof t === 'number' && t > 0 ? t : 0
}

/**
 * `rows` (in the playlist's own order) as `sort` shows them. Rows that tie
 * keep their own order, so songs by one artist stay as they were arranged.
 * What a row lacks (no artist, no length) puts it at the end, not the top.
 */
export function sortPlaylistRows(rows, sort) {
  const list = rows || []
  switch (sort) {
    case 'title':
      return sortedBy(list, (r) => (r.title ? 0 : 1), (r) => r.title || '', firstArtist)
    case 'artist':
      return sortedBy(list, (r) => (firstArtist(r) ? 0 : 1), firstArtist, (r) => r.album || '')
    case 'added':
      // Newest first. Songs added before the time was kept have none: they
      // come after the rest, and the later one is in the playlist, the newer
      // it is taken to be. Songs added together stay in the order they came.
      return sortedBy(
        list,
        (r) => (addedAt(r) ? 0 : 1),
        { by: (r) => addedAt(r) || r.playlistIndex || 0, desc: true }
      )
    case 'length':
      return sortedBy(list, (r) => (r.duration > 0 ? 0 : 1), (r) => r.duration || 0)
    default:
      return list
  }
}
