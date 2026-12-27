import config from '/src/config'
import { createClient } from '/src/model/http'
import { regionChoice } from '/src/model/occasions'
import { deviceZone, radioCountry } from '/src/model/radio/catalog'
import { isMine } from '/src/model/radio/station'

// What the radio and podcast pages ask the backend (routes/radio.py,
// routes/podcasts.py). Kept out of model/api.js so none of it comes with the
// app's start: it is read with the pages.

const http = createClient({
  baseURL: `${config.PROTOCOL}//${config.BACKEND}:${config.PORT}${config.BASEURL}`,
})
const LIST = { timeout: 40000 }
/** Stations asked for at a time; scrolling on asks for the next ones. */
export const PAGE = 60

export const radioApi = {
  near: (country, zone) => http.get('/api/radio/near', { ...LIST, params: { country, zone, limit: PAGE } }),
  popular: (country = '', offset = 0, order = 'clickcount') =>
    http.get('/api/radio/popular', { ...LIST, params: { country, limit: PAGE, offset, order } }),
  tag: (tag, country = '', offset = 0) => http.get('/api/radio/tag', { ...LIST, params: { tag, country, limit: PAGE, offset } }),
  search: (q, country = '') => http.get('/api/radio/search', { ...LIST, params: { q, country, limit: PAGE } }),
  countries: () => http.get('/api/radio/countries', LIST),
  regions: (country) => http.get('/api/radio/regions', { ...LIST, params: { country } }),
  region: (country, region, offset = 0) =>
    http.get('/api/radio/region', { ...LIST, params: { country, region, limit: PAGE, offset } }),
  played: (uuid) => http.post('/api/radio/played', null, { params: { uuid }, timeout: 10000 }),
  warm: (station, hls) =>
    http.post('/api/stream/radio-warm', null, {
      params: { uuid: station.uuid, hls: hls ? 1 : 0, ...(isMine(station.uuid) ? { u: (station.urls || [])[0] || '' } : {}) },
      timeout: 10000,
    }),
  // What a link someone wants to add plays (backend radio_stream.probe).
  probe: (u) => http.get('/api/stream/radio-probe', { params: { u }, timeout: 40000 }),
  now: (uuid) => http.get('/api/stream/radio-now', { params: { uuid }, timeout: 8000 }),
  podcasts: (q) => http.get('/api/explore/podcasts', { ...LIST, params: { q, limit: 24 } }),
  podcast: (id) => http.get('/api/explore/playlist', { ...LIST, params: { id, limit: 100 } }),
}

// "Near you", asked for ahead of time (when the way into Radio is in sight)
// and kept a few minutes, so the page opens on it at once.
const KEEP_NEAR = 5 * 60 * 1000
let nearAsked = null

/** What "near you" is asked by, the same for the page and for asking ahead:
 *  the country picked (for radio, or in Settings) or none, and the time zone. */
export function nearParams() {
  return { country: radioCountry(regionChoice.value), zone: deviceZone() }
}

/** The stations near this device, from what was asked ahead when it is fresh. */
export function nearStations() {
  const { country, zone } = nearParams()
  const key = `${country}|${zone}`
  if (!nearAsked || nearAsked.key !== key || Date.now() - nearAsked.at > KEEP_NEAR) {
    const answer = radioApi.near(country, zone).then((res) => res.data)
    nearAsked = { key, at: Date.now(), answer }
    answer.catch(() => {
      if (nearAsked && nearAsked.answer === answer) nearAsked = null
    })
  }
  return nearAsked.answer
}

// A station about to be played, started ahead by the backend: as a finger
// lands on it, or the pointer rests on it. Once in a few seconds each.
let warmed = { uuid: '', at: 0 }
export function warmStation(station, hls = false) {
  const now = Date.now()
  if (!station || (warmed.uuid === station.uuid && now - warmed.at < 8000)) return
  warmed = { uuid: station.uuid, at: now }
  radioApi.warm(station, hls && station.hls).catch(() => {})
}

/** Ask for "near you" ahead, when radio has been used here before (someone
 *  who never opens it is not made to fetch it), or when *anyway*. */
export function warmRadio(anyway = false) {
  let used = anyway
  try {
    used = used || !!localStorage.getItem('dn.radio.recent') || !!localStorage.getItem('dn.radio.favourites')
  } catch {
    // no storage: only when asked to
  }
  if (used) nearStations().catch(() => {})
}
