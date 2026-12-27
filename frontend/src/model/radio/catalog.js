import { ref } from 'vue'
import { trimTagline } from '/src/model/radio/station'

export { shortName, LONGEST } from '/src/model/radio/station'

// What the radio pages show, worked out without the network: where "near
// you" is, a station's line of details, the song a station says it plays,
// and the genres offered. Kept apart from the pages so it can be tested.

const COUNTRY_KEY = 'dn.radio.country'
const CODE = /^[A-Z]{2}$/

function read(key) {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

/** The time zone this device is set to ("Africa/Nairobi"), or ''. */
export function deviceZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || ''
  } catch {
    return ''
  }
}

/** The country radio is about: picked on the radio page, or 'auto'. */
export const radioCountryChoice = ref(CODE.test(read(COUNTRY_KEY) || '') ? read(COUNTRY_KEY) : 'auto')

export function setRadioCountry(code) {
  const value = CODE.test(String(code || '')) ? String(code) : 'auto'
  radioCountryChoice.value = value
  try {
    if (value === 'auto') localStorage.removeItem(COUNTRY_KEY)
    else localStorage.setItem(COUNTRY_KEY, value)
  } catch {
    // remembered for this run only
  }
}

/** The country to list: the one picked here, else one picked in Settings
 *  (*picked*), else '' and the backend goes by the time zone, which names the
 *  country and the town at once. Never one only worked out on this side: it
 *  is not known yet as the app starts, and the stations asked for ahead then
 *  must be the ones the page asks for. */
export function radioCountry(picked = '') {
  if (radioCountryChoice.value !== 'auto') return radioCountryChoice.value
  return CODE.test(String(picked || '')) ? String(picked) : ''
}

/** A country's name in the window's language. */
export function countryName(code, locale = 'en') {
  if (!code) return ''
  try {
    return new Intl.DisplayNames([locale, 'en'], { type: 'region' }).of(code) || code
  } catch {
    return code
  }
}

/** "4.2 km", "37 km", or "Under 1 km" (*under* is said in the window's words). */
export function distanceText(km, under = 'Under 1 km') {
  if (!(km >= 0)) return ''
  if (km < 1) return under
  if (km < 10) return `${km.toFixed(1)} km`
  return `${Math.round(km)} km`
}

/** One station's line under its name: where it is (how far, or its town),
 *  how it sounds and what it plays. */
export function stationLine(station, { under = 'Under 1 km', inTown = '', country = '' } = {}) {
  const parts = []
  if (station.distance_km != null && !station.in_town) parts.push(distanceText(station.distance_km, under))
  else if (station.in_town && inTown) parts.push(inTown)
  const sound = [station.codec, station.bitrate > 0 ? `${station.bitrate} kbps` : ''].filter(Boolean).join(' ')
  if (sound) parts.push(sound)
  const place = station.in_town ? '' : station.state || country
  if (place) parts.push(place)
  const tags = (station.tags || []).slice(0, 2).join(', ')
  if (tags) parts.push(tags)
  return parts.join(' · ')
}

/**
 * The song a station says it is playing, from its own title for it
 * ("Sauti Sol - Suzanna"): `{ title, artist }`, or null when it says nothing
 * worth showing (nothing, a dash, an address, its own name).
 */
export function splitTitle(raw, station = '') {
  const text = trimTagline(String(raw || '').replace(/\s+/g, ' ').trim())
  if (text.length < 2 || /^[\s\-–—_.|*~:/\\]+$/.test(text)) return null
  if (/https?:|www\.|\.(com|net|org|fm)\b/i.test(text)) return null
  const low = text.toLowerCase()
  const own = String(station || '').toLowerCase().trim()
  if (own && (low === own || own.startsWith(low))) return null
  if (/^(unknown|untitled|advert|advertisement|commercial|ad break)\b/i.test(text)) return null
  const pair = text.match(/^(.+?)\s+[-–—]\s+(.+)$/)
  if (pair && pair[1].trim() && pair[2].trim()) return { artist: pair[1].trim(), title: pair[2].trim() }
  return { artist: '', title: text }
}

// Genres offered as tiles, each a Radio Browser tag. The ones that are words
// are said in the window's language (radio.genre.<id>); the rest are names.
export const GENRES = [
  { tag: 'pop' },
  { tag: 'news', word: true },
  { tag: 'rock' },
  { tag: 'hiphop', name: 'Hip hop' },
  { tag: 'jazz' },
  { tag: 'talk', word: true },
  { tag: 'gospel' },
  { tag: 'afrobeats', name: 'Afrobeats' },
  { tag: 'classical', word: true },
  { tag: 'reggae' },
  { tag: 'electronic', name: 'Electronic' },
  { tag: 'sports', word: true },
  { tag: 'dance' },
  { tag: 'oldies', word: true },
  { tag: 'chillout', name: 'Chill' },
  { tag: 'country', name: 'Country' },
  { tag: 'latin', name: 'Latin' },
  { tag: '80s', name: '80s' },
  { tag: '90s', name: '90s' },
  { tag: 'lounge', name: 'Lounge' },
]

export function genreName(genre, t) {
  if (genre.word) return t(`radio.genre.${genre.tag}`)
  return genre.name || genre.tag.charAt(0).toUpperCase() + genre.tag.slice(1)
}

const word = (text) => (text ? text.charAt(0).toUpperCase() + text.slice(1) : '')

/** "128 kbps MP3", "AAC", or '': how a station sounds. */
export function soundOf(station) {
  return [station.bitrate > 0 ? `${station.bitrate} kbps` : '', station.codec || ''].filter(Boolean).join(' ')
}

/**
 * What there is to say about a station, each fact once: where it is (its
 * town and country), what it plays (its first genres), how it sounds, and
 * the language it speaks. `{ place, genres, sound, language }`, each a line
 * or ''.
 */
export function stationFacts(station, locale = 'en') {
  const country = countryName(station.countrycode, locale)
  const town = station.state && station.state.toLowerCase() !== country.toLowerCase() ? station.state : ''
  return {
    place: [town, country].filter(Boolean).join(', '),
    // Genres, not how it is sent ("320kbps", "mp3" are tags too).
    genres: (station.tags || []).filter((x) => !/\d\s*k(bps|b)?\b|^(mp3|aac\+?|ogg|hls|stream|radio|fm)$/i.test(x)).slice(0, 3).map(word).join(', '),
    sound: soundOf(station),
    language: word(station.language || ''),
  }
}

/** The facts as one short line (a phone's Now Playing). */
export function factsLine(station, locale = 'en') {
  const f = stationFacts(station, locale)
  return [f.place, f.genres, f.sound].filter(Boolean).join(' · ')
}

/** A colour of a station's own (from its id), for one with no picture. */
export function stationHue(uuid = '') {
  let h = 0
  for (const ch of String(uuid)) h = (h * 31 + ch.charCodeAt(0)) % 360
  return h
}

/** A station's initials, for one with no picture. */
export function initials(name = '') {
  const words = String(name).match(/[\p{L}\p{N}]+/gu) || []
  return (words.slice(0, 2).map((w) => w[0]).join('') || '?').toUpperCase()
}
