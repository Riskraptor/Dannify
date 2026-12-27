import { watch } from 'vue'
import { t } from '/src/i18n'
import router from '/src/router'
import { toast } from '/src/model/toast'
import { copyText } from '/src/model/clipboard'
import { reportNetworkFailure, whenOnline } from '/src/model/connectivity'
import { usePlayer } from '/src/model/player'
import { pauseQuietly } from '/src/model/player/decks'
import { syncMediaSession } from '/src/model/player/mediaSession'
import { cancelSleep, sleepMode } from '/src/model/player/sleep'
import { currentIndex, currentTrack, isBuffering, isPlaying, pausePresses, playGen } from '/src/model/player/state'
import { playAt } from '/src/model/player/transport'
import { setStationMenu } from '/src/model/tracks'
import { desktop, shareText } from '/src/desktop/bridge'
import { confirmDialog, promptDialog } from '/src/model/dialog'
import { radioApi } from '/src/model/radio/api'
import { splitTitle } from '/src/model/radio/catalog'
import {
  isFavourite,
  isSavedMine,
  notePlayedStation,
  removeMyStation,
  renameStation,
  saveMyStation,
  toggleFavourite,
} from '/src/model/radio/saved'
import { isListed, isMine, isRadio, logoURL, shortName, stationTrack, waysToPlay, word } from '/src/model/radio/station'

// Playing live radio: a list of stations into the queue, a station that will
// not play (its other addresses tried, then said plainly), a line that
// dropped (taken up again), the song a station says it is playing, and what
// a station's menu offers. Read the first time a station plays, or is put
// back as the app starts (player/session.js), never before.

const MOST_IN_QUEUE = 50

/** Play the station at *index* of *stations* (a list as a page shows it);
 *  the rest of the list follows it, so Next and Back change station. The
 *  station already playing is paused or played instead. */
export function playStation(stations, index, from = null) {
  const player = usePlayer()
  const target = stations[index]
  if (!target) return
  const cur = currentTrack.value
  if (isRadio(cur) && cur.station.uuid === target.uuid) {
    player.toggle()
    return
  }
  const start = Math.max(0, Math.min(index - 10, stations.length - MOST_IN_QUEUE))
  const list = stations.slice(start, start + MOST_IN_QUEUE)
  player.setPlaylist(
    list.map((s) => stationTrack(s)),
    { startIndex: list.indexOf(target), from }
  )
}

/** A station started (player/transport.js): kept among those played lately,
 *  and Radio Browser told, as it asks every app to. "Stop after this song"
 *  means nothing for a station that never ends: it is let go. */
export function stationStarted(track) {
  if (!track || !track.station) return
  notePlayedStation(track.station)
  // Only Radio Browser's own: never one added here, or one it does not list.
  if (isListed(track.station.uuid)) radioApi.played(track.station.uuid).catch(() => {})
  if (sleepMode.value === 'track') cancelSleep()
}

/** A station put back as the app starts (player/session.js): said as one. */
export function restored(track) {
  if (!isRadio(track)) return
  if (!track.artist) track.artist = word('radio.liveRadio', 'Live radio')
  const ways = waysToPlay(track.station)
  track.way = 0
  track.url = ways[0]
  track.cover = logoURL(track.station)
  syncMediaSession()
}

function stopTrying() {
  isPlaying.value = false
  isBuffering.value = false
}

/** The station would not play (player/recovery.js): offline, it waits for
 *  the connection; online, its next way to play is tried, and when none is
 *  left it says so and stops. */
export function stationFailed(track) {
  if (currentTrack.value !== track) return
  const gen = playGen
  const presses = pausePresses
  const name = track.station.name
  pauseQuietly()
  isBuffering.value = true
  const wanted = () => gen === playGen && currentTrack.value === track && presses === pausePresses
  reportNetworkFailure().then((online) => {
    if (!wanted()) return
    if (!online) {
      toast(t('radio.offline', { name }), { icon: 'ph:wifi-slash', key: 'radio', timeout: 8000 })
      const quiet = setTimeout(() => wanted() && stopTrying(), 2 * 60 * 1000)
      whenOnline(() => {
        clearTimeout(quiet)
        if (wanted()) playAt(currentIndex.value, { again: true })
      })
      return
    }
    const ways = waysToPlay(track.station)
    if ((track.way || 0) + 1 < ways.length) {
      track.way = (track.way || 0) + 1
      track.url = ways[track.way]
      playAt(currentIndex.value, { again: true })
      return
    }
    track.way = 0
    track.url = ways[0]
    stopTrying()
    toast(t('radio.cantPlay', { name }), { tone: 'error', key: 'radio', timeout: 9000 })
  })
}

// When a station's line last dropped: a few times a minute it is simply
// taken up again; more often than that, the station is not well.
let drops = []
export function stationEnded() {
  const track = currentTrack.value
  if (!isRadio(track)) return
  const now = Date.now()
  drops = drops.filter((at) => now - at < 60000)
  drops.push(now)
  if (drops.length <= 3) playAt(currentIndex.value, { again: true })
  else stationFailed(track)
}

// --- What the station says it is playing ------------------------------------
let timer = 0
let first = 0

function show(track, raw) {
  const said = splitTitle(raw, track.station.name)
  // The station by its short name: a long one filled the player and the
  // notification beside the song (station.js shortName).
  const name = shortName(track.station.name)
  const title = said ? said.title : name
  const artist = said ? [said.artist, name].filter(Boolean).join(' · ') : t('radio.liveRadio')
  if (track.title === title && track.artist === artist) return
  track.title = title
  track.artist = artist
  syncMediaSession()
}

async function look() {
  const track = currentTrack.value
  if (!isRadio(track)) return
  try {
    const res = await radioApi.now(track.station.uuid)
    if (currentTrack.value === track) show(track, (res.data && res.data.title) || '')
  } catch {
    // asked again in a moment
  }
}

/** Look for the station's titles while it plays. */
export function followTitles(on) {
  clearInterval(timer)
  clearTimeout(first)
  timer = 0
  if (!on) return
  // Soon after it starts (its first title comes a second or two in), then
  // every few seconds.
  first = setTimeout(look, 2500)
  timer = setInterval(look, 10000)
}

watch(() => isRadio(currentTrack.value) && isPlaying.value, followTitles, { immediate: true })

// --- A station's menu -----------------------------------------------------------

/** The station's own page, to someone else: the phone's share sheet, or
 *  copied. Only a station with a page of its own has one to give. */
export async function shareStation(station) {
  if (!station.homepage) return
  if (await shareText(`${station.name} ${station.homepage}`)) return
  if (await copyText(station.homepage)) toast(t('support.linkCopied'), { icon: 'ph:link' })
}

// --- Stations added on this device ---------------------------------------------

/** The station playing now, if it is *uuid*, takes *changes* (a new name,
 *  or all of it once it is kept). */
export function updatePlaying(uuid, changes) {
  const cur = currentTrack.value
  if (!isRadio(cur) || cur.station.uuid !== uuid) return
  const old = cur.station.name
  cur.station = { ...cur.station, ...changes }
  if (cur.title === shortName(old) || cur.title === old) cur.title = shortName(cur.station.name)
  cur.cover = logoURL(cur.station)
  syncMediaSession()
}

/** Keep a station added by its link (tried, and liked) on this device. */
export function keepMine(station) {
  saveMyStation(station)
  toast(t('radio.savedMine'), { icon: 'ph:check-circle', key: 'radio-mine' })
}

/** Call a station of this device's own something else. */
export async function renameMine(station) {
  const name = await promptDialog({
    title: t('radio.renameTitle'),
    label: t('radio.stationName'),
    value: station.name,
    confirmText: t('radio.save'),
    maxLength: 120,
  })
  if (!name || name === station.name) return
  renameStation(station.uuid, name)
  updatePlaying(station.uuid, { name })
  toast(t('radio.renamed'), { icon: 'ph:pencil-simple', key: 'radio-mine' })
}

/** Let a station of this device's own go, once it is said what that means. */
export async function removeMine(station) {
  const yes = await confirmDialog({
    title: t('radio.removeMineTitle'),
    message: t('radio.removeMineText', { name: station.name }),
    confirmText: t('radio.removeMine'),
    danger: true,
    icon: 'ph:trash',
  })
  if (!yes) return
  removeMyStation(station.uuid)
  toast(t('radio.removedMine'), { icon: 'ph:trash', key: 'radio-mine' })
}

/** What a station's menu offers (from the player, the queue, a list). */
export function stationMenu(station, { cover = '', sub = '', queueIndex = -1, queued = false } = {}) {
  const player = usePlayer()
  const fav = isFavourite(station.uuid)
  const mine = isMine(station.uuid)
  const kept = mine && isSavedMine(station.uuid)
  return [
    { sheetHead: { title: station.name, sub: sub || t('radio.liveRadio'), cover } },
    queued && { label: t('actions.play'), icon: 'ph:play', action: () => player.playAt(queueIndex) },
    mine && !kept && { label: t('radio.saveMine'), icon: 'ph:plus-circle', tile: 1, action: () => keepMine(station) },
    {
      label: fav ? t('radio.removeFavourite') : t('radio.addFavourite'),
      icon: fav ? 'ph:heart-break' : 'ph:heart',
      tile: 1,
      action: () => toast(t(toggleFavourite(station) ? 'radio.added' : 'radio.removed'), { icon: 'ph:heart' }),
    },
    station.homepage && { label: t('radio.share'), icon: 'ph:share-network', tile: 2, action: () => shareStation(station) },
    station.homepage && { label: t('radio.website'), icon: 'ph:globe', action: () => desktop.openExternal(station.homepage) },
    kept && { label: t('radio.rename'), icon: 'ph:pencil-simple', action: () => renameMine(station) },
    kept && { label: t('radio.removeMine'), icon: 'ph:trash', action: () => removeMine(station) },
    { label: t('radio.openRadio'), icon: 'ph:radio', action: () => router.push({ name: 'Radio' }) },
    queued && { label: t('actions.removeFromQueue'), icon: 'ph:x', action: () => player.removeFromQueue(queueIndex) },
  ]
}

setStationMenu((row, ctx) => {
  const queued = !!ctx.queue && !ctx.playing && row.queueIndex !== currentIndex.value
  return stationMenu(row.track.station, { cover: row.cover || '', queueIndex: row.queueIndex, queued })
})
