import { radioApi } from '/src/model/radio/api'

// "Add a station": a station not found anywhere, added by its stream link.
// The backend only looks at the link (what it plays, its name: backend
// radio_stream.probe) and plays it as it plays any station, with the same
// care; the station itself is kept on this device alone (saved.js) and is
// never sent anywhere else.

const LINK = /^https?:\/\/[^\s/]+\S*$/i

/** Whether *text* is a web link (what the add sheet asks for). */
export function looksLikeLink(text) {
  return LINK.test(String(text || '').trim())
}

// What went wrong, as the words to say (i18n keys).
const SAID = {
  not_web: 'radio.addNotWeb',
  refused: 'radio.addRefused',
  gone: 'radio.addGone',
  no_answer: 'radio.addNoAnswer',
  timeout: 'radio.addNoAnswer',
}

/** The words for a link that could not be added (*err* from lookAt). */
export function troubleWord(err) {
  if (err && err.code === 'not_web') return SAID.not_web
  const res = err && err.response
  if (!res) return 'radio.addOffline'
  const why = res.data && res.data.detail
  return SAID[why] || 'radio.addDoesNotPlay'
}

/** What *link* plays: ``{uuid, url, name, genre, bitrate, codec, hls,
 *  homepage}``. Not a web link: refused here, before asking. */
export async function lookAt(link) {
  const text = String(link || '').trim()
  if (!looksLikeLink(text)) throw Object.assign(new Error('not_web'), { code: 'not_web' })
  const res = await radioApi.probe(text)
  return res.data
}

/** The station to play and keep: what the link was found to play, with the
 *  name, country and genre given. */
export function myStation(found, { name = '', country = '', genre = '' } = {}) {
  const kind = String(genre || found.genre || '').trim().slice(0, 30)
  return {
    uuid: found.uuid,
    name: String(name || found.name || '').replace(/\s+/g, ' ').trim().slice(0, 120),
    urls: [found.url],
    favicon: '',
    homepage: found.homepage || '',
    tags: kind ? [kind] : [],
    countrycode: /^[A-Z]{2}$/.test(country) ? country : '',
    state: '',
    codec: found.codec || '',
    bitrate: found.bitrate || 0,
    hls: !!found.hls,
  }
}
