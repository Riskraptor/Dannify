import { ref } from 'vue'
import API from '/src/model/api'
import { trackFromSong } from '/src/model/player/makeTrack'
import { addToShuffleOrder } from '/src/model/player/order'
import { setPlaylist } from '/src/model/player/queue'
import {
  YT_ID,
  currentTrack,
  playGen,
  playlist,
  readStored,
  shuffle,
  videoIdOf,
} from '/src/model/player/state'
import { playAt } from '/src/model/player/transport'
import { useLibrary } from '/src/model/library'
import { chooseFromLibrary } from '/src/model/player/libraryRadio'
import { warmStream } from '/src/model/prefetch'

// Autoplay: when the queue runs dry, keep going with YouTube Music's endless
// mix for the last track: the behaviour every streaming app has.
const AUTOPLAY_KEY = 'dannify-autoplay-radio'
export const autoplayRadio = ref(readStored(AUTOPLAY_KEY) !== '0')
let radioSeed = ''

export function setAutoplayRadio(on) {
  autoplayRadio.value = !!on
  try {
    localStorage.setItem(AUTOPLAY_KEY, on ? '1' : '0')
  } catch {
    // ignore
  }
}

// Append the endless mix for `seed` and keep playing. Returns false when
// there is nothing to extend with (offline, no videoId, already tried).
// Fetching a station is a real round trip, and the user keeps clicking while
// it runs. Every one of these captures playGen first and drops its result if
// the queue moved on, so a late answer can never hijack what is playing now.
export async function extendWithRadio() {
  // A live station is never followed by a mix made from it.
  if (!autoplayRadio.value || (currentTrack.value && currentTrack.value.type === 'radio')) return false
  const id = videoIdOf(currentTrack.value)
  const gen = playGen
  if (id && radioSeed !== id) {
    radioSeed = id
    try {
      // Asked for already while the song played (warmRadio), most of the time.
      const ready = early && early.id === id ? await early.songs : null
      early = null
      const songs = ready || ((await API.getRadio(id)).data || {}).songs || []
      if (gen !== playGen) return true
      if (songs.length) {
        append(songs.map(trackFromSong))
        return true
      }
    } catch {
      // Offline, most likely: the library carries on instead.
    }
    if (gen !== playGen) return true
  }
  return continueFromLibrary()
}

// The mix for the song playing, asked for while it plays when nothing is
// queued after it. Asked for only once the song had ended, the next one began
// a second or more late: the round trip to YouTube for the mix, then finding
// the first song of it. Now that song is found ahead too (model/prefetch.js),
// and the music goes on as one song ends.
let early = null // { id, songs: promise of the songs, or of null when it failed }

export function warmRadio() {
  if (!autoplayRadio.value) return
  const current = currentTrack.value
  if (!current || current.type === 'radio') return
  const id = videoIdOf(current)
  if (!id || radioSeed === id || (early && early.id === id)) return
  const songs = API.getRadio(id)
    .then((res) => {
      const found = (res && res.data && res.data.songs) || []
      try {
        if (found.length) warmStream(found[0])
      } catch {
        // found when it plays instead
      }
      return found.length ? found : null
    })
    .catch(() => null) // asked again when it is needed
  early = { id, songs }
}

function append(tracks) {
  const at = playlist.value.length
  const added = shuffle.value ? addToShuffleOrder(at, tracks.length, { mix: true }) : null
  playlist.value = [...playlist.value, ...tracks]
  playAt(added ? added[0] : at)
}

// No mix to be had (offline, or a song YouTube knows nothing of): more from
// the library, by the same artist first (libraryRadio.js).
function continueFromLibrary() {
  const current = currentTrack.value || {}
  const known = useLibrary().tracks.value
  const mine = known.find((tr) => tr.file && tr.file === current.file) || current
  const chosen = chooseFromLibrary(mine, known, playlist.value)
  if (!chosen.length) return false
  append(
    chosen.map((tr) => ({
      type: 'local',
      file: tr.file,
      url: API.downloadFileURL(tr.file),
      cover: API.coverFileURL(tr.file, Math.floor(tr.added || 0)),
      title: tr.title,
      artist: tr.artist_display || tr.artist,
      album: tr.album,
      duration: tr.duration,
      video_id: tr.video_id || '',
    }))
  )
  return true
}

/**
 * The song a station starts from, out of a row of any list (search, the
 * library, the queue, history) or a plain song: its YouTube id wherever the
 * row keeps it, and its name, artists and picture under the names the player
 * reads. Built from the row's raw song alone, a library song (which says
 * "title" and "artist") started its station with no name and, its id kept on
 * the row's track, sometimes no id: a device controlled from here, sent that,
 * answered that it could not find the song.
 */
export function radioSeedSong(item) {
  if (!item) return null
  const row = item.raw !== undefined && typeof item.title === 'string' ? item : null
  const raw = (row ? row.raw : item) || {}
  const track = (row && row.track) || {}
  const id = [raw.video_id, raw.song_id, track.video_id, track.song_id].find((v) => typeof v === 'string' && YT_ID.test(v))
  if (!id) return null
  const names = (list) => (Array.isArray(list) ? list.map((a) => (typeof a === 'string' ? a : a && a.name)).filter(Boolean) : [])
  let artists = names(raw.artists)
  if (!artists.length && row) artists = names(row.artists)
  if (!artists.length) {
    const text = (row && row.artistText) || raw.artist_display || raw.artist || track.artist || ''
    artists = String(text).split(/\s*,\s*/).filter(Boolean)
  }
  return {
    ...raw,
    video_id: id,
    song_id: id,
    name: raw.name || (row && row.title) || raw.title || track.title || '',
    artists,
    album_name: raw.album_name || raw.album || (row && row.album) || '',
    cover_url: raw.cover_url || (row && row.cover) || track.cover || '',
    duration: raw.duration || (row && row.duration) || track.duration || 0,
  }
}

/** A saved song kept with no YouTube id (saved long ago, or added from a
 *  file): the same song on YouTube Music, found by its name and artist. */
async function seedByName(item) {
  const row = item && item.raw !== undefined && typeof item.title === 'string' ? item : null
  const raw = (row ? row.raw : item) || {}
  const title = (row && row.title) || raw.name || raw.title || ''
  const artist = (row && row.artistText) || raw.artist_display || raw.artist || ''
  if (!String(title).trim()) return null
  const { findId } = await import('/src/model/room/follow')
  const id = await findId({ title, artist })
  return id ? radioSeedSong({ ...raw, name: title, artists: artist ? String(artist).split(/\s*,\s*/) : [], video_id: id }) : null
}

/** Replace the queue with a station built around one song (a row of any
 *  list, or a song). Null when there is no song to build it on (no YouTube
 *  id, and none found by name): said by whoever asked (noStation). */
export async function startRadio(item) {
  const song = radioSeedSong(item) || (await seedByName(item))
  if (!song) return null
  const seed = song.video_id
  radioSeed = seed
  setPlaylist([trackFromSong(song)], { startIndex: 0, from: { kind: 'radio', name: song.name } })
  const gen = playGen
  try {
    const res = await API.getRadio(seed)
    const songs = (res.data && res.data.songs) || []
    if (gen !== playGen) return false // the user started something else
    if (songs.length) {
      if (shuffle.value) addToShuffleOrder(playlist.value.length, songs.length, { mix: true })
      playlist.value = [...playlist.value, ...songs.map(trackFromSong)]
    }
    return songs.length > 0
  } catch {
    return false
  }
}
