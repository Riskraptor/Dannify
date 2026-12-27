import { computed, ref, watch } from 'vue'
import router from '/src/router'
import { desktop, sendWidgetPicks } from '/src/desktop/bridge'
import { useRecent, trackKey } from '/src/model/recent'
import { fetchStats, listensEpoch } from '/src/model/listens'
import { artistPhoto, useArtistLinks } from '/src/model/artistLinks'
import { useLibrary } from '/src/model/library'
import { coverURL } from '/src/model/playlists'
import { queueRow, playRows } from '/src/model/tracks'
import { usePlayer } from '/src/model/player'

// The home screen player's shortcuts (android/…/PlayerWidget.kt, at 4 x 3
// and up), the way Spotify's widget has them: the songs played last, then the
// artists played most, eight in all. Said to the app as they change; a tap
// comes back as "pick:<id>" (desktop/integration.js) and plays the song or
// opens the artist. Off a phone, nothing.

const KEY = 'dn.widgetPicks'
const SLOTS = 8
const SONGS = 4

const topArtists = ref([])

function remember(list) {
  try {
    localStorage.setItem(KEY, JSON.stringify(list))
  } catch {
    // the widget's taps then open Home
  }
}
function remembered() {
  try {
    return JSON.parse(localStorage.getItem(KEY) || '[]') || []
  } catch {
    return []
  }
}

/** The shortcuts, from the songs played last and the artists played most;
 *  not the song *playing*, which the player above them already shows. */
export function pickList(played, artists, photo = () => '', playing = '') {
  const list = []
  const seen = new Set(playing ? [playing] : [])
  for (const track of played) {
    if (list.length >= SONGS) break
    const id = trackKey(track)
    if (!id || seen.has(id)) continue
    seen.add(id)
    const row = queueRow(track, 0)
    list.push({ id, kind: 'song', title: row.title || '', cover: row.cover || '', round: false, track })
  }
  for (const a of artists) {
    if (list.length >= SLOTS) break
    if (!a || !a.name) continue
    list.push({
      id: `a:${a.name}`,
      kind: 'artist',
      title: a.name,
      cover: photo(a.name) || coverURL(a.cover) || '',
      round: true,
      artist: { name: a.name, id: a.id || '' },
    })
  }
  return list.filter((p) => p.title)
}

async function loadTopArtists() {
  try {
    const stats = await fetchStats(30, 8)
    topArtists.value = (stats && stats.top_artists) || []
  } catch {
    // kept as they were
  }
}

export function installWidgetPicks() {
  if (!desktop.isAndroid) return
  // The artists' own pictures, rather than one of their songs' covers.
  useArtistLinks()
  const recent = useRecent()
  const player = usePlayer()
  const picks = computed(() =>
    pickList(recent.played.value, topArtists.value, (name) => artistPhoto(name, 240), trackKey(player.currentTrack.value))
  )
  let said = ''
  watch(
    picks,
    (list) => {
      remember(list)
      const wire = list.map(({ id, title, cover, round }) => ({ id, title, cover, round }))
      const text = JSON.stringify(wire)
      if (text === said) return
      said = text
      sendWidgetPicks(wire)
    },
    { immediate: true }
  )
  loadTopArtists()
  let timer = 0
  watch(listensEpoch, () => {
    clearTimeout(timer)
    timer = setTimeout(loadTopArtists, 5000)
  })
}

/** A shortcut tapped on the home screen: its song plays, its artist opens. */
export function openPick(id) {
  const pick = remembered().find((p) => p.id === id)
  if (!pick) return
  if (pick.kind === 'song' && pick.track) {
    playRows([queueRow(pick.track, 0)], 0, { toggle: false, from: null })
    router.push({ name: 'NowPlaying' })
    return
  }
  const artist = pick.artist || { name: pick.title, id: '' }
  // Their page in the library when there is one, as Your listening opens it.
  const saved = useLibrary().artists.value.some((a) => a.name === artist.name)
  if (saved) router.push({ name: 'Artist', params: { name: artist.name } })
  else if (artist.id) router.push({ name: 'ExploreArtist', params: { id: artist.id } })
  else router.push({ name: 'Search', params: { query: artist.name } })
}
