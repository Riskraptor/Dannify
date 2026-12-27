import { shallowRef } from 'vue'

// The stations kept on this device: the favourites, the ones played lately,
// and the ones added here by their stream link (model/radio/mine.js). Each
// kept whole (its addresses with it), so every list plays without asking
// Radio Browser again, offline pages included. A station added here is never
// sent anywhere: it lives in this list only.

const FAV_KEY = 'dn.radio.favourites'
const RECENT_KEY = 'dn.radio.recent'
const MINE_KEY = 'dn.radio.mine'
const MOST_RECENT = 30
const MOST_MINE = 200

function read(key) {
  try {
    const list = JSON.parse(localStorage.getItem(key) || '[]')
    return Array.isArray(list) ? list.filter((s) => s && s.uuid && s.name) : []
  } catch {
    return []
  }
}
function write(key, list) {
  try {
    localStorage.setItem(key, JSON.stringify(list))
  } catch {
    // blocked or full: kept for this run
  }
}

// Only what a station is played and shown by: not its distance from here.
function slim(s) {
  const { uuid, name, urls, favicon, homepage, tags, countrycode, state, codec, bitrate, hls } = s
  return { uuid, name, urls, favicon, homepage, tags, countrycode, state, codec, bitrate, hls }
}

export const favourites = shallowRef(read(FAV_KEY))
export const recentStations = shallowRef(read(RECENT_KEY))

export function isFavourite(uuid) {
  return favourites.value.some((s) => s.uuid === uuid)
}

/** Keep the station as a favourite, or let it go; whether it is one now. */
export function toggleFavourite(station) {
  const on = !isFavourite(station.uuid)
  const rest = favourites.value.filter((s) => s.uuid !== station.uuid)
  favourites.value = on ? [slim(station), ...rest] : rest
  write(FAV_KEY, favourites.value)
  return on
}

export function notePlayedStation(station) {
  const rest = recentStations.value.filter((s) => s.uuid !== station.uuid)
  recentStations.value = [slim(station), ...rest].slice(0, MOST_RECENT)
  write(RECENT_KEY, recentStations.value)
}

// --- Stations added here ------------------------------------------------------

export const myStations = shallowRef(read(MINE_KEY).filter((s) => String(s.uuid).startsWith('my-')))

export function isSavedMine(uuid) {
  return myStations.value.some((s) => s.uuid === uuid)
}

/** Keep a station added by its link among this device's own, first. */
export function saveMyStation(station) {
  const rest = myStations.value.filter((s) => s.uuid !== station.uuid)
  myStations.value = [slim(station), ...rest].slice(0, MOST_MINE)
  write(MINE_KEY, myStations.value)
}

const lists = () => [
  [myStations, MINE_KEY],
  [favourites, FAV_KEY],
  [recentStations, RECENT_KEY],
]

/** A station of this device's own called *name* from now on, in every list. */
export function renameStation(uuid, name) {
  for (const [list, key] of lists()) {
    if (!list.value.some((s) => s.uuid === uuid)) continue
    list.value = list.value.map((s) => (s.uuid === uuid ? { ...s, name } : s))
    write(key, list.value)
  }
}

/** A station of this device's own let go, from every list. */
export function removeMyStation(uuid) {
  for (const [list, key] of lists()) {
    if (!list.value.some((s) => s.uuid === uuid)) continue
    list.value = list.value.filter((s) => s.uuid !== uuid)
    write(key, list.value)
  }
}
