import API from '/src/model/api'

// Where a room's song should be now, and what to do about being elsewhere.

// Close enough: nobody hears 60 ms.
export const IN_STEP = 0.06
// Further than this, a jump: catching up by speed would take too long.
export const JUMP = 0.75
// How much faster or slower to play while catching up.
export const NUDGE = 0.02

/**
 * The second of the song the room is at, at relay time `serverNow` (ms):
 * where the host was when it said so, plus the time since, at its speed.
 */
export function targetOf(state, serverNow) {
  if (!state) return 0
  const pos = Number(state.pos) || 0
  if (!state.playing) return pos
  const since = Math.max(0, (serverNow - (Number(state.at) || serverNow)) / 1000)
  return pos + since * (Number(state.rate) || 1)
}

/** For a drift (target minus where this device is, in seconds): jump there,
 *  or play this much faster or slower. */
export function correction(drift) {
  const size = Math.abs(drift)
  if (size >= JUMP) return { jump: true, rate: 1 }
  if (size <= IN_STEP) return { jump: false, rate: 1 }
  return { jump: false, rate: drift > 0 ? 1 + NUDGE : 1 - NUDGE }
}

// Where songs' pictures come from: YouTube Music and Google, Spotify, Apple.
// A picture from anywhere else, sent by somebody in the room, would have
// every device in it ask that address for it, and so tell whoever is behind
// it who is listening, and from where.
const PICTURE_HOSTS = /(^|\.)(ytimg\.com|ggpht\.com|googleusercontent\.com|scdn\.co|spotifycdn\.com|mzstatic\.com)$/

/** *url* when it is a song's picture from where pictures come from, else ''. */
export function pictureOf(url) {
  try {
    const u = new URL(String(url || ''))
    if (u.protocol !== 'https:' || u.username || u.password || u.port) return ''
    return PICTURE_HOSTS.test(u.hostname) ? u.href : ''
  } catch {
    return ''
  }
}

/** A song heard from the room, with only a picture from where pictures come from. */
export function heardTrack(track) {
  if (!track || typeof track !== 'object') return null
  return { ...track, cover: pictureOf(track.cover) }
}

/** The same song, whichever way each side came by it. */
export function sameSong(track, want) {
  if (!track || !want) return false
  const id = track.video_id || ''
  if (id && want.id) return id === want.id
  const norm = (s) => String(s || '').toLowerCase().replace(/\s+/g, ' ').trim()
  return norm(track.title) === norm(want.title) && norm(track.artist) === norm(want.artist)
}

// A song as it goes between devices (a room's host and guests, one person's
// devices): its id, words, picture and length, never a file or an address.
export function roomTrack(track) {
  if (!track) return null
  const song = track._song || {}
  const cover = [track.cover, song.cover_url].find((c) => typeof c === 'string' && c.startsWith('https://')) || ''
  return {
    id: track.video_id || '',
    title: track.title || '',
    artist: track.artist || '',
    album: track.album || '',
    cover,
    duration: Number(track.duration) || 0,
  }
}

// A song from another device, as the player queues it.
export function songOf(track) {
  return {
    name: track.title,
    artists: track.artist ? [track.artist] : [],
    album_name: track.album || '',
    cover_url: track.cover || '',
    duration: track.duration || 0,
    video_id: track.id || '',
    song_id: track.id || '',
  }
}

/** A song the host plays that came without a YouTube id: found by name. */
export async function findId(track) {
  // With no name there is nothing to look for: an empty search answered with
  // whatever was popular, and a stranger's song played.
  if (!track || !String(track.title || '').trim()) return ''
  try {
    const res = await API.search(`${track.title} ${track.artist}`.trim())
    const rows = Array.isArray(res.data) ? res.data : (res.data && res.data.songs) || []
    const playable = rows.filter((r) => /^[A-Za-z0-9_-]{11}$/.test(r.video_id || r.song_id || ''))
    // The same artist first: a cover or a remix by someone else can come
    // above the song itself.
    const who = String(track.artist || '').toLowerCase()
    const byArtist = (r) => (r.artists || []).some((a) => who.includes(String((a && a.name) || a || '').toLowerCase()) && String((a && a.name) || a || '').trim())
    const hit = (who && playable.find(byArtist)) || playable[0]
    return hit ? hit.video_id || hit.song_id : ''
  } catch {
    return ''
  }
}
