import { shownTrack } from './view'

// The words and choices of the devices picker, settings and the pairing
// dialog: all opened only when wanted, so kept out of what every start reads.

const ICONS = { windows: 'ph:desktop', macos: 'ph:laptop', linux: 'ph:desktop-tower', android: 'ph:device-mobile', web: 'ph:browser' }
export function platIcon(plat) {
  return ICONS[plat] || 'ph:devices'
}

/** The line under a device in the picker: { key, params, dim }. A device
 *  not on the line says when it was last seen (`since`, seconds). */
export function rowWords(x, now = Date.now()) {
  if (!x) return { key: 'devices.ready', params: {} }
  if (!x.online) {
    return x.last > 0
      ? { key: 'devices.lastSeen', params: {}, since: Math.max(0, now / 1000 - x.last), dim: true }
      : { key: 'devices.notSeen', params: {}, dim: true }
  }
  if (x.room) return { key: 'devices.inRoom', params: {} }
  if (x.ready === 'open-app') return { key: 'devices.openApp', params: {} }
  const st = x.state
  if (st && st.tr && st.pl) {
    return st.tr.artist
      ? { key: 'devices.playing', params: { title: st.tr.title, artist: st.tr.artist } }
      : { key: 'devices.playingSong', params: { title: st.tr.title } }
  }
  if (st && st.tr) return { key: 'devices.paused', params: {} }
  return { key: 'devices.ready', params: {} }
}

/** "2 days ago", in *locale*. */
export function agoText(seconds, locale = 'en') {
  let rtf
  try {
    rtf = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' })
  } catch {
    rtf = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
  }
  const s = Math.max(0, seconds)
  // "Last seen now" says the opposite of what it means: never under a minute.
  if (s < 60) return rtf.format(-1, 'minute')
  if (s < 3600) return rtf.format(-Math.round(s / 60), 'minute')
  if (s < 86400) return rtf.format(-Math.round(s / 3600), 'hour')
  return rtf.format(-Math.round(s / 86400), 'day')
}

/**
 * What tapping a row does (§4 of the plan):
 * - this device's row, while controlling another: 'pull' the music here;
 * - another, with music playing where it plays now: 'move' it there, or
 *   'ask' first when that device is playing something else;
 * - another, with nothing playing: 'control' it;
 * - 'none', 'offline', 'leaveRoom' (this device is in a room) or 'room'
 *   (that one is).
 * *ctx*: { me (the row is this device's), target, playing (a song where the
 * music is now, paused or not), inRoom }.
 */
export function tapAction(x, { me = false, target = '', playing = false, inRoom = false } = {}) {
  if (me) return target ? 'pull' : 'none'
  if (!x || x.d === target) return 'none'
  if (!x.online) return 'offline'
  if (inRoom) return 'leaveRoom'
  if (x.room) return 'room'
  if (playing) return x.state && x.state.tr && x.state.pl ? 'ask' : 'move'
  return 'control'
}

/**
 * What a device is doing, for its row in the picker: rowWords' words and a
 * *kind*: 'moving', 'connecting', 'playing', 'paused', 'ready', 'openApp',
 * 'room' or 'away'. *ctx*: { moving, target, linking }. The device controlled
 * says connecting until it has said what it is doing.
 */
export function rowState(x, { moving = '', target = '', linking = false, now = Date.now() } = {}) {
  if (x && moving && x.d === moving) return { kind: 'moving', key: 'devices.starting', params: {} }
  const w = rowWords(x, now)
  if (w.dim) return { ...w, kind: 'away' }
  if (w.key === 'devices.inRoom') return { ...w, kind: 'room' }
  if (w.key === 'devices.openApp') return { ...w, kind: 'openApp' }
  if (linking || (x && x.d === target && !x.state)) return { kind: 'connecting', key: 'devices.connectingShort', params: {} }
  const st = x && x.state
  if (st && st.tr && st.pl) return { ...w, kind: 'playing' }
  if (st && st.tr) return { kind: 'paused', key: 'devices.pausedSong', params: { title: st.tr.title } }
  return { ...w, kind: 'ready' }
}

/**
 * The buttons a row offers, the main one first:
 * - this device: 'pull' (play here), while music is on another;
 * - the device controlled: 'release' (stop controlling, the music stays there);
 * - another, with music playing where it plays now: 'move' or 'ask', then
 *   'control'; with none playing: 'control';
 * - none for a device away, in a room, that has to be opened first, or while
 *   this device is in a room.
 * *ctx* is tapAction's, and *elsewhere*: another device plays with nothing
 * playing here.
 */
export function rowActions(x, { me = false, target = '', playing = false, inRoom = false, elsewhere = '' } = {}) {
  if (me) return target || elsewhere ? ['pull'] : []
  if (!x) return []
  if (x.d === target) return ['release']
  const tap = tapAction(x, { target, playing, inRoom })
  if (tap === 'offline' || tap === 'leaveRoom' || tap === 'room' || x.ready === 'open-app') return []
  return tap === 'control' ? ['control'] : [tap, 'control']
}

/**
 * Where the music is right now, for the top of the picker: { kind, track,
 * name, d, here }. kind: 'moving', 'connecting', 'playing', 'paused', 'idle'
 * (the device controlled, with no song) or 'none'. Music on its way there
 * first, then the device controlled, then this one playing, then another
 * playing, then a song paused here.
 */
export function whereMusic({ list = [], target = '', moving = '' } = {}, { track = null, playing = false } = {}) {
  const of = (d) => list.find((x) => x.d === d) || null
  const to = of(moving)
  if (to) {
    const from = of(target)
    return { kind: 'moving', track: from ? shownTrack(from.state && from.state.tr) : track, name: to.name, d: to.d, here: false }
  }
  const there = of(target)
  if (there) {
    const st = there.state
    const kind = !st ? 'connecting' : !st.tr ? 'idle' : st.pl ? 'playing' : 'paused'
    return { kind, track: shownTrack(st && st.tr), name: there.name, d: there.d, here: false }
  }
  if (track && playing) return { kind: 'playing', track, name: '', d: '', here: true }
  const other = list.find((x) => x.online && !x.room && x.state && x.state.tr && x.state.pl)
  if (other) return { kind: 'playing', track: shownTrack(other.state.tr), name: other.name, d: other.d, here: false }
  if (track) return { kind: 'paused', track, name: '', d: '', here: true }
  return { kind: 'none', track: null, name: '', d: '', here: true }
}

/** The colour behind a cover's glow: *tone* ('r g b', dark enough for white
 *  words on it) lifted so it shows as light. '' without one. */
export function glowOf(tone) {
  const parts = String(tone || '').trim().split(/\s+/).map(Number)
  if (parts.length !== 3 || !parts.every(Number.isFinite)) return ''
  return parts.map((v) => Math.min(255, Math.round(v * 2.1 + 24))).join(' ')
}

// --- Pairing ------------------------------------------------------------------------------

/** A pairing code shown as ABCD-EFGH-JKLM-NPQR. */
export function codeShown(code) {
  const c = String(code || '').replace(/[^A-Za-z0-9]/g, '').toUpperCase()
  return (c.match(/.{1,4}/g) || []).join('-')
}

/** The backend's QR code (an SVG it drew) as a picture's address: shown in
 *  an <img>, never put into the page as markup. */
export function qrSource(svg) {
  const s = typeof svg === 'string' ? svg.trim() : ''
  return s.startsWith('<svg') ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(s)}` : ''
}

/** What the pairing dialog says of a pairing (Backend/dannify/devices.py
 *  _pair_view): { key, params }. */
export function pairWords(pair) {
  if (!pair) return { key: '', params: {} }
  const name = pair.name || ''
  if (pair.state === 'open') return { key: 'devices.pair.scan', params: {} }
  if (pair.state === 'choose') return { key: name ? 'devices.pair.tapNumber' : 'devices.pair.tapNumberAny', params: { name } }
  if (pair.state === 'joining') return { key: 'devices.pair.showNumber', params: {} }
  if (pair.state === 'done') {
    if (pair.role === 'visitor') return { key: 'devices.pair.joined', params: { name } }
    return { key: name ? 'devices.pair.added' : 'devices.pair.addedAny', params: { name } }
  }
  const WHY = { ended: 'devices.pair.ended', used: 'devices.pair.used', wrong: 'devices.pair.wrong', line: 'devices.pair.line', taken: 'devices.pair.ended', busy: 'devices.pair.busy' }
  return { key: WHY[pair.why] || 'devices.pair.failed', params: {} }
}
