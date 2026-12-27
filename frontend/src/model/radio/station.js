import config from '/src/config'
import { t } from '/src/i18n'

// A live radio station as the player holds it (type 'radio'). Read with the
// radio pages and when a station first plays, never with the app's start:
// the player itself only knows a station by its type (player/transport.js),
// and a station put back as the app starts is rebuilt by
// player/sessionFormat.js.
//
// A station has no length and cannot be moved through. It is never counted
// as a song listened to: it has nothing a listen is kept by (no YouTube id,
// no file), and it is not added to what was played lately (Home), the
// account's history or the lyrics lookup.

const API = `${config.BASEURL}/api`

// A word of radio's (i18n en-more.js), or English for the moment before the
// window's words have come.
export function word(key, english) {
  const said = t(key)
  return said === key ? english : said
}

let hlsHere = null
/** Whether this window plays HLS (an .m3u8 station) by itself. */
export function playsHls() {
  if (hlsHere === null) {
    try {
      hlsHere = typeof Audio === 'function' && !!new Audio().canPlayType('application/vnd.apple.mpegurl')
    } catch {
      hlsHere = false
    }
  }
  return hlsHere
}

/** A station added on this device by its stream link ("my-"): kept here
 *  only, so its link goes with every request for it. */
export function isMine(uuid) {
  return String(uuid || '').startsWith('my-')
}

/** Radio Browser's own (a uuid): the only stations a play is told to it for. */
export function isListed(uuid) {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(String(uuid || ''))
}

/** How the backend is told which station: its id, and for one of this
 *  device's own, its link (the backend keeps none of them). */
export function stationQuery(station) {
  const uuid = (station && station.uuid) || ''
  const link = isMine(uuid) && station.urls && station.urls[0]
  return `uuid=${encodeURIComponent(uuid)}${link ? `&u=${encodeURIComponent(link)}` : ''}`
}

/** The ways to play a station, in the order to try them: an HLS station by
 *  the window itself where it can, then through the backend, which tries
 *  every address at once and remembers the one that played; then each
 *  address alone. */
export function waysToPlay(station, hls = playsHls()) {
  const id = stationQuery(station)
  const out = []
  const urls = (station && station.urls && station.urls.length) || 1
  for (let n = 0; n < Math.min(urls, 4); n++) {
    if (station.hls && hls) out.push(`${API}/stream/radio-hls?${id}&n=${n}`)
    out.push(`${API}/stream/radio?${id}&n=${n}`)
  }
  return out
}

export function isRadio(track) {
  return !!track && track.type === 'radio'
}

/** A station's picture, through the backend (kept there once fetched); with
 *  *png*, never a drawing a phone's notification cannot show. One of this
 *  device's own is drawn from its name. */
export function logoURL(station, png = false) {
  const id =
    typeof station === 'string' || !station
      ? `uuid=${encodeURIComponent(station || '')}`
      : stationQuery(station) + (isMine(station.uuid) && station.name ? `&name=${encodeURIComponent(station.name)}` : '')
  return `${API}/radio/logo?${id}${png ? '&png=1' : ''}`
}

// The most a title or name is shown at in the player, its notification and
// the lock screen: past it, cut at a word with "…".
export const LONGEST = 64

function cut(text, most = LONGEST) {
  if (text.length <= most) return text
  const part = text.slice(0, most - 1)
  const space = part.lastIndexOf(' ')
  return `${(space > most * 0.6 ? part.slice(0, space) : part).replace(/[\s,;:·•|/\-–—]+$/, '')}…`
}

/** A station's title without its tagline after a bar ("Still Thinking About
 *  It | Late-Night Vocal Jazz for Overthinking & Quiet Thoughts": the song is
 *  the part before it), and never longer than LONGEST. */
export function trimTagline(text) {
  const first = String(text || '').split(/\s+(?:\||•|\/\/)\s+/)[0]
  return cut(first.length >= 3 ? first : String(text || ''))
}

/**
 * A station's name as the player and its notification say it: the name
 * before its tagline ("Elixir.fm - The Uncompromised Signal" is "Elixir.fm"),
 * never so long it fills them. Lists keep the whole name.
 */
export function shortName(name) {
  const text = String(name || '').replace(/\s+/g, ' ').trim()
  if (text.length > 22) {
    const first = text.split(/\s+(?:[-–—|•:]|\/\/)\s+/)[0]
    if (first.length >= 3 && first !== text) return cut(first, 40)
  }
  return cut(text, 40)
}

/** A station as a track for the queue. *way*: which of waysToPlay. */
export function stationTrack(station, way = 0) {
  const ways = waysToPlay(station)
  const at = Math.max(0, Math.min(way, ways.length - 1))
  return {
    type: 'radio',
    file: null,
    url: ways[at],
    way: at,
    cover: logoURL(station),
    title: shortName(station.name),
    artist: word('radio.liveRadio', 'Live radio'),
    album: '',
    duration: 0,
    station,
  }
}
