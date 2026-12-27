import { ref, watch } from 'vue'
import API from '/src/model/api'
import { usePlayer, songToTrack } from '/src/model/player'
import { exactTime, setRemoteHook } from '/src/model/player/transport'
import { toast } from '/src/model/toast'
import { isOff, stopIfOff } from '/src/model/control'
import { t } from '/src/i18n'
import { room, inRoom } from '/src/model/room/state'
import { findId, heardTrack, roomTrack, songOf } from '/src/model/room/follow'
import { isAndroid } from '/src/desktop/bridge'
import { OFFERED_KEY, devices, deviceOf, pickerOpen } from './state'
import { whereNow } from './view'

// Your devices, live: what another of this person's devices asks of this one
// (its commands and moves run the player here), and this device controlling
// another (what is pressed here is sent there, through the transport's
// remote hook). The backend (Backend/dannify/devices.py) seals what is sent
// and opens and checks what comes before the window hears of it: here it
// arrives as `dannify:device` events (model/download.js).
//
// A command or a move never runs late: the backend refuses one over a minute
// old, and a move carries a deadline (`by`) a device that cannot start by
// does not start after. Only one device ever plays: a move pauses here only
// once the other says it is playing.

const player = usePlayer()

// What this copy can do, for the others to know.
export const CAPS = ['cmd', 'vol', 'move', 'queue']
export const COMMANDS = ['play', 'pause', 'next', 'prev', 'seek', 'vol', 'list', 'add', 'shuffle', 'repeat']
// A look keeps a device saying its state for two minutes; looks are renewed
// every minute while the picker is open or this device controls another.
export const LOOK_FOR = 120_000
export const LOOK_EVERY = 60_000
const STATE_WAIT = 300
// How long an answer is waited for: a command's, a move's first and last.
export const ACK_WAIT = 5000
export const GOT_WAIT = 5000
export const DONE_WAIT = 20_000
// Asked again after no answer, this long for one before it counts as away.
const DOUBT_WAIT = 5000
// While someone looks and music plays, where it is said this often anyway, so
// a bar shown elsewhere does not run on from a song that stalled.
const STATE_EVERY = 20_000
// Checking on the line when this window is brought to the front: at most this
// often.
const FOCUS_GAP = 20_000
// A volume drag sends at most three a second (the relay closes a line that
// sends too much, and that line carries switches and rooms too).
export const VOL_GAP = 350
const KEPT = 200
const MOVE_MAX = 31
const QUEUE_MAX = 30
const ID = /^[0-9a-f]{16}$/
const YT = /^[A-Za-z0-9_-]{11}$/
const REPEATS = ['off', 'all', 'one']

// The words for what another device answered (an ack's why).
const NOTE_OF = {
  silent: 'silent',
  offline: 'offline',
  unknown: 'unknown',
  stale: 'stale',
  room: 'room',
  off: 'off',
  'no-song': 'noSong',
  'not-ready': 'notReady',
  late: 'didNotStart',
}

const finite = (n) => typeof n === 'number' && Number.isFinite(n)
const clamp01 = (n) => Math.max(0, Math.min(1, Number(n) || 0))
const nameOf = (d) => (deviceOf(d) || {}).name || ''

// --- Sending ------------------------------------------------------------------------------

async function send(to, k, body = {}) {
  try {
    const res = await API.devicesSend(to, k, body)
    const data = (res && res.data) || {}
    return { sent: !!data.sent, i: String(data.i || '') }
  } catch {
    return { sent: false, i: '' }
  }
}

// Answers waited for, and the last few heard (one may come before its wait
// is set up).
const waiting = new Set()
const recentAcks = []
function waitAck(re, ms, accept = () => true) {
  return new Promise((resolve) => {
    const early = recentAcks.find((m) => m.re === re && accept(m))
    if (early) {
      resolve(early)
      return
    }
    const w = { re, accept, resolve, timer: 0 }
    w.timer = setTimeout(() => {
      waiting.delete(w)
      resolve(null)
    }, ms)
    waiting.add(w)
  })
}
function heardAck(msg) {
  recentAcks.push(msg)
  if (recentAcks.length > 50) recentAcks.shift()
  for (const w of [...waiting]) {
    if (w.re === msg.re && w.accept(msg)) {
      waiting.delete(w)
      clearTimeout(w.timer)
      w.resolve(msg)
    }
  }
}

// Each message once, however often it comes (the phone's page can be told
// twice: by its live channel and by the app).
const seen = []
const seenSet = new Set()
function fresh(i) {
  if (typeof i !== 'string' || !i || seenSet.has(i)) return false
  seenSet.add(i)
  seen.push(i)
  if (seen.length > KEPT) seenSet.delete(seen.shift())
  return true
}

// The player, moved by another device: never sent back to it as this
// device's own presses.
let acting = false
function local(fn) {
  acting = true
  try {
    return fn()
  } finally {
    acting = false
  }
}

// --- What to say ----------------------------------------------------------------------------

/** Say *key* (devices.note.*) about the device *name*: in the picker when it
 *  is open, else as a quiet toast, and to the system with Dannify out of sight
 *  (no word in the window reaches someone in another app). */
export function say(key, name = '') {
  devices.note = { key, name, at: Date.now() }
  if (pickerOpen.value) return
  const words = t(`devices.note.${key}`, { name })
  toast(words, { icon: 'ph:devices', key: 'devices-note', timeout: 6000 })
  // Not the player's notification on a phone, nor a word it has never asked
  // for: Dannify says only what matters to someone not looking.
  if (key === 'removedHere' || key === 'removedHereAnon' || key === 'gone') {
    import('/src/model/notify').then((m) => m.notifyAway({ title: t('devices.title'), text: words, tag: 'devices-note' })).catch(() => {})
  }
}
function tell(why, d, otherwise = 'didNotStart') {
  say(NOTE_OF[why] || otherwise, nameOf(d))
}

// --- The household, as the backend says it --------------------------------------------------

function takeStatus(st) {
  if (!st || typeof st !== 'object') return
  devices.line = ['up', 'old', 'down'].includes(st.line) ? st.line : 'down'
  devices.on = !!st.on
  if (devices.line === 'up') offer(true)
  else if (devices.line === 'old') offer(false)
  devices.paired = !!st.paired
  devices.joined = !!st.joined
  devices.linking = devices.paired && !(devices.line === 'up' && devices.joined)
  if (devices.paired) {
    devices.removed = false
    devices.removedBy = ''
  }
  devices.me = st.me && typeof st.me === 'object' ? { ...st.me } : null
  devices.pair = st.pair || null
  devices.error = String(st.error || '')
  const listed = Array.isArray(st.list) ? st.list : []
  devices.list = listed
    .filter((x) => x && ID.test(x.d))
    .map((x) => {
      const had = deviceOf(x.d) || {}
      return { ...had, d: x.d, name: String(x.name || had.name || ''), plat: x.plat || had.plat || '', last: Number(x.last) || 0, online: !!x.online && !had.quiet }
    })
  const target = deviceOf(devices.target)
  if (devices.target && !(target && target.online && devices.on)) backHere('gone', target ? target.name : '')
}

// Kept for the next start (state.js reads it), so the button is there at once.
function offer(on) {
  devices.offered = on
  try {
    localStorage.setItem(OFFERED_KEY, on ? '1' : '0')
  } catch {
    // this run only
  }
}

function upsert(d) {
  let entry = deviceOf(d)
  if (!entry) {
    devices.list.push({ d, name: '', plat: '', last: Date.now() / 1000, online: true })
    entry = deviceOf(d)
  }
  return entry
}

function forget(d) {
  const entry = deviceOf(d)
  if (!entry) return
  devices.list = devices.list.filter((x) => x.d !== d)
  if (devices.target === d) backHere('gone', entry.name)
}

function gone(d) {
  const entry = deviceOf(d)
  if (!entry) return
  entry.online = false
  entry.last = Date.now() / 1000
  if (devices.target === d) backHere('gone', entry.name)
}

export async function refresh() {
  try {
    const res = await API.devicesStatus()
    takeStatus(res.data)
  } catch {
    // the backend is back in a moment, and says so on its own
  }
}

// Whether this page is in sight. document.visibilityState is no value Vue
// can follow, so it is kept here as the page hears it change (start): the
// others learn at once that a phone put away while paused needs opening.
const inSight = ref(typeof document === 'undefined' || document.visibilityState !== 'hidden')

// What this device is ready for: a phone out of sight and paused is frozen
// by Android soon after, and cannot start music then.
export function readyNow() {
  if (!isAndroid) return 'yes'
  return inSight.value || player.isPlaying.value ? 'yes' : 'open-app'
}
function facts() {
  return { ready: readyNow(), room: inRoom.value ? room.role || '' : '', caps: CAPS }
}
export async function attach() {
  try {
    const res = await API.devicesAttach(facts())
    takeStatus(res.data)
  } catch {
    // said again when it next changes
  }
}

// --- A message from another device --------------------------------------------------------

/** A window message about device control (the backend's
 *  `{type: 'device', ev, ...}`). */
export function onDevice(detail) {
  if (!detail || detail.type !== 'device') return
  switch (detail.ev) {
    case 'line':
      takeStatus(detail.status)
      break
    case 'pair':
      devices.pair = detail.pair || null
      if (detail.pair && detail.pair.state === 'done') refresh()
      break
    case 'left':
      gone(detail.d)
      break
    case 'removed':
      removedHere(String(detail.by || ''))
      break
    case 'frame':
      heard(detail.msg, detail.d, Number(detail.at) || Date.now())
      break
  }
}

/** Another device removed this one: said once, plainly, and nothing left to
 *  control. */
function removedHere(name) {
  backHere()
  devices.removed = true
  devices.removedBy = name
  say(name ? 'removedHere' : 'removedHereAnon', name)
  refresh()
}

// Asked and not answered: asked once more, and if nothing at all is heard from
// it, it is shown as away rather than as a device that seems to work.
function doubt(entries, to) {
  const since = Date.now()
  for (const entry of entries) entry.doubted = since
  look(false, to)
  setTimeout(() => {
    for (const entry of entries) {
      const now = deviceOf(entry.d)
      if (!now || now.doubted !== since) continue
      now.doubted = 0
      now.quiet = true
      gone(entry.d)
    }
  }, DOUBT_WAIT)
}
function doubtOne(d) {
  const entry = deviceOf(d)
  if (entry) doubt([entry], d)
}
/** Whether each device shown as online really is: the list is opened on what
 *  is true, not on what was last heard. */
function checkAll() {
  const shown = devices.list.filter((x) => x.online)
  if (shown.length) doubt(shown, '*')
}

function heard(msg, d, at) {
  if (!msg || typeof msg !== 'object' || !fresh(msg.i)) return
  const from = typeof msg.f === 'string' ? msg.f : d
  if (!ID.test(from || '')) return
  // Anything from it says it is there.
  const known = deviceOf(from)
  if (known) {
    known.doubted = 0
    if (known.quiet) {
      known.quiet = false
      known.online = true
    }
  }
  switch (msg.k) {
    case 'here':
      heardHere(from, msg)
      break
    case 'look':
      heardLook(from, msg)
      break
    case 'state':
      heardState(from, msg, at)
      break
    case 'cmd':
      runCommand(from, msg)
      break
    case 'move':
      runMove(from, msg, at)
      break
    case 'ack':
      heardAck(msg)
      break
    case 'bye':
      forget(from)
      break
    case 'drop':
      if (devices.me && msg.d === devices.me.d) refresh()
      else forget(msg.d)
      break
  }
}

function heardHere(from, msg) {
  const entry = upsert(from)
  if (typeof msg.name === 'string' && msg.name) entry.name = msg.name.slice(0, 32)
  if (typeof msg.plat === 'string') entry.plat = msg.plat
  if (typeof msg.ver === 'string') entry.ver = msg.ver.slice(0, 20)
  entry.caps = Array.isArray(msg.caps) ? msg.caps.filter((c) => typeof c === 'string') : []
  entry.ready = msg.ready === 'open-app' ? 'open-app' : 'yes'
  entry.room = msg.room === 'host' || msg.room === 'guest' ? msg.room : ''
  entry.online = true
  entry.last = Date.now() / 1000
  // Said to all: it came back (its window was opened again) and knows
  // nothing of who looks. Asked again, so what is shown of it is not what
  // it was. (An answer to a look is said to the looker alone; a beat is only
  // a device saying it is still there.)
  if (msg.to === '*' && !msg.hb) {
    if (devices.target === from) look(true, from)
    else if (pickerOpen.value) look(false, from)
  }
}

/** A song from another device, with only what a song may carry. */
function trackFrom(track) {
  const heardOne = heardTrack(track)
  if (!heardOne) return null
  const id = String(heardOne.id || '')
  return {
    id: YT.test(id) ? id : '',
    title: String(heardOne.title || '').slice(0, 300),
    artist: String(heardOne.artist || '').slice(0, 300),
    album: String(heardOne.album || '').slice(0, 300),
    cover: heardOne.cover,
    duration: finite(heardOne.duration) && heardOne.duration > 0 ? heardOne.duration : 0,
  }
}

function heardState(from, msg, at) {
  const entry = upsert(from)
  entry.online = true
  const before = entry.state
  const state = {
    s: Number(msg.s) || 0,
    tr: trackFrom(msg.tr),
    pl: !!msg.pl,
    bf: !!msg.bf,
    pos: finite(msg.pos) ? Math.max(0, msg.pos) : 0,
    rate: finite(msg.rate) && msg.rate > 0 ? msg.rate : 1,
    vol: finite(msg.vol) ? clamp01(msg.vol) : before ? before.vol : 1,
    mu: !!msg.mu,
    sh: !!msg.sh,
    rp: REPEATS.includes(msg.rp) ? msg.rp : 'off',
    at,
  }
  if (Array.isArray(msg.q)) state.q = msg.q.slice(0, QUEUE_MAX).map(trackFrom).filter(Boolean)
  else if (before && before.q) state.q = before.q
  entry.state = state
}

// --- This device, as the others see it (target side) -------------------------------------

let lookedUntil = 0
let queueUntil = 0
let seq = 0
let stateTimer = 0

function heardLook(from, msg) {
  const now = Date.now()
  lookedUntil = now + LOOK_FOR
  if (msg.q) queueUntil = now + LOOK_FOR
  upsert(from).online = true
  // Its here goes from the backend, which answers even with this page frozen.
  sendState()
}

// Where the song is: playing, where the music really is; paused, where the
// bar shows it (a song brought back after a restart is not loaded yet, and
// its element says 0).
function posNow() {
  if (!player.currentTrack.value) return 0
  const at = player.isPlaying.value ? exactTime() : player.currentTime.value
  return Math.max(0, Number(at) || 0)
}

function stateNow() {
  const cur = player.currentTrack.value
  const said = {
    s: ++seq,
    tr: roomTrack(cur),
    pl: !!player.isPlaying.value,
    bf: !!player.isBuffering.value,
    pos: posNow(),
    rate: Number(player.playbackRate && player.playbackRate.value) || 1,
    vol: clamp01(player.volume.value),
    mu: !!player.isMuted.value,
    sh: !!player.shuffle.value,
    rp: player.repeatMode.value,
  }
  if (Date.now() < queueUntil) {
    const list = player.playlist.value
    said.q = player.upcoming.value.slice(0, QUEUE_MAX).map((i) => roomTrack(list[i])).filter(Boolean)
  }
  return said
}

function sendState() {
  clearTimeout(stateTimer)
  stateTimer = 0
  if (Date.now() > lookedUntil) return
  send('*', 'state', stateNow())
}

/** Something changed here: said in a moment, while anyone looks. */
function stateSoon() {
  if (Date.now() > lookedUntil) return
  clearTimeout(stateTimer)
  stateTimer = setTimeout(sendState, STATE_WAIT)
}

/** Songs heard from another device, as tracks the player can queue: the one
 *  to start on found by its name when it came without an id, the others
 *  without one left out. Null when the one to start on cannot be found. */
async function playable(list, at) {
  const heardList = (Array.isArray(list) ? list : []).slice(0, MOVE_MAX).map(trackFrom).filter(Boolean)
  if (!heardList.length) return null
  const want = Math.min(heardList.length - 1, Math.max(0, Math.floor(Number(at) || 0)))
  const songs = heardList.map(songOf)
  if (!songs[want].video_id) {
    const id = await findId(heardList[want])
    if (!YT.test(id || '')) return null
    songs[want] = { ...songs[want], video_id: id, song_id: id }
  }
  const tracks = []
  let idx = 0
  songs.forEach((song, n) => {
    if (!song.video_id) return
    if (n === want) idx = tracks.length
    tracks.push(songToTrack(song))
  })
  return { tracks, idx }
}

/** While *check* is false, up to *ms*: whether it came true. */
function until(check, ms) {
  return new Promise((resolve) => {
    if (check()) {
      resolve(true)
      return
    }
    let timer = 0
    const stop = watch(
      check,
      (ok) => {
        if (!ok) return
        clearTimeout(timer)
        stop()
        resolve(true)
      },
      { flush: 'sync' }
    )
    timer = setTimeout(() => {
      stop()
      resolve(false)
    }, Math.max(0, ms))
  })
}

/** A device controlling another plays for itself again: what it plays now
 *  is its own. */
function dropControl() {
  if (devices.target) backHere()
}

async function runCommand(from, msg) {
  const answer = (ok, why = '') => send(from, 'ack', ok ? { re: msg.i, ok: true, step: 'done' } : { re: msg.i, ok: false, why })
  if (isOff('devices')) return answer(false, 'off')
  const c = msg.c
  if (!COMMANDS.includes(c)) return answer(false, 'unknown')
  // A guest plays what the room plays: its queue is the host's. Pause and
  // play go through the room's own rules (model/room/engine.js).
  const guest = inRoom.value && room.role === 'guest'
  if (guest && (c === 'list' || c === 'add')) return answer(false, 'room')
  let ok = true
  switch (c) {
    case 'play':
      dropControl()
      local(() => player.play())
      break
    case 'pause':
      local(() => player.pause())
      break
    case 'next':
      local(() => player.next())
      break
    case 'prev':
      local(() => player.prev())
      break
    case 'seek':
      ok = finite(msg.pos)
      if (ok) local(() => player.seek(Math.max(0, msg.pos)))
      break
    case 'vol':
      // The level is `vol`, as in a state: a body's `v` is the backend's
      // (each message's version), and never reaches here as sent.
      ok = finite(msg.vol) || typeof msg.mu === 'boolean'
      if (finite(msg.vol)) local(() => player.setVolume(clamp01(msg.vol)))
      if (typeof msg.mu === 'boolean' && msg.mu !== !!player.isMuted.value) local(() => player.toggleMute())
      break
    case 'shuffle':
      local(() => player.setShuffle(!!msg.on))
      break
    case 'repeat':
      ok = REPEATS.includes(msg.mode)
      if (ok) local(() => player.setRepeat(msg.mode))
      break
    case 'add': {
      const got = await playable([msg.track], 0)
      if (!got) return answer(false, 'no-song')
      local(() => player.enqueue(got.tracks, { next: !!msg.next }))
      break
    }
    case 'list': {
      const got = await playable(msg.tracks, msg.idx)
      if (!got) return answer(false, 'no-song')
      dropControl()
      local(() => player.setPlaylist(got.tracks, { startIndex: got.idx }))
      break
    }
  }
  answer(ok, ok ? '' : 'unknown')
  stateSoon()
}

async function runMove(from, msg, at) {
  const answer = (body) => send(from, 'ack', { re: msg.i, ...body })
  const no = (why) => answer({ ok: false, why })
  if (isOff('devices')) return no('off')
  if (inRoom.value) return no('room')
  // How long it has, from when it came here: another device's clock says
  // nothing of this one's, and a move refused for that never starts anywhere.
  const by = finite(msg.within) ? at + msg.within : Number(msg.by) || 0
  if (Date.now() > by) return no('late')
  answer({ ok: true, step: 'got' })
  const got = await playable(msg.tracks, msg.idx)
  if (!got) return no('no-song')
  if (Date.now() > by) return no('late')
  if (inRoom.value) return no('room')
  dropControl()
  const pl = !!msg.pl
  // Where it was there, and the time since it came.
  const startAt = () => whereNow({ pos: Number(msg.pos) || 0, pl, rate: 1, at }, Date.now())
  local(() => {
    player.setRepeat(REPEATS.includes(msg.rp) ? msg.rp : 'off')
    player.setShuffle(!!msg.sh)
    if (pl) player.setPlaylist(got.tracks, { startIndex: got.idx })
    else {
      player.setPlaylist(got.tracks)
      player.playAt(got.idx, { autoplay: false })
    }
    const pos = startAt()
    if (pos > 0.5) player.seek(pos)
  })
  if (pl) {
    const started = await until(() => player.isPlaying.value && !player.isBuffering.value, by - Date.now())
    if (!started) {
      // Too late: the other device has kept it, and only one plays.
      local(() => player.pause())
      return no('late')
    }
    // The song took a moment to start: back to where it should be.
    const want = startAt()
    if (Math.abs((exactTime() || 0) - want) > 2) local(() => player.seek(want))
  }
  answer({ ok: true, step: 'done' })
  if (pl) {
    const moved = t('devices.playingHere', { name: nameOf(from) })
    toast(moved, { icon: 'ph:devices', key: 'devices-here' })
    import('/src/model/notify').then((m) => m.notifyAway({ title: t('devices.title'), text: moved, tag: 'devices-here' })).catch(() => {})
  }
  stateSoon()
}

// --- Controlling another device (controller side) ------------------------------------------

let lookTimer = 0

/** Ask *to* ('*', every device) to say where it is, and its queue too when
 *  *withQueue*: it says so for the next two minutes. */
export function look(withQueue = false, to = '*') {
  if (!devices.on) return
  send(to, 'look', { q: !!withQueue })
}

function keepLooking() {
  clearInterval(lookTimer)
  lookTimer = 0
  if (!devices.target && !pickerOpen.value) return
  lookTimer = setInterval(() => {
    if (devices.target) look(true, devices.target)
    if (pickerOpen.value) checkAll()
  }, LOOK_EVERY)
}

/** Ask device *d* to do *c* ({ok, why}): why 'offline' when it could not be
 *  sent, 'silent' when no answer came. */
export async function command(d, c, args = {}) {
  if (isOff('devices')) {
    stopIfOff('devices')
    return { ok: false, why: 'off' }
  }
  const res = await send(d, 'cmd', { c, ...args })
  if (!res.sent) return { ok: false, why: 'offline' }
  const ack = await waitAck(res.i, ACK_WAIT)
  if (!ack) {
    doubtOne(d)
    return { ok: false, why: 'silent' }
  }
  return { ok: !!ack.ok, why: ack.ok ? '' : String(ack.why || 'unknown') }
}

// What a press will do there, shown at once: the device's own word follows.
function guess(d, c, args) {
  const entry = deviceOf(d)
  const st = entry && entry.state
  if (!st) return
  const now = Date.now()
  const where = whereNow(st, now)
  switch (c) {
    case 'play':
      entry.state = { ...st, pos: where, at: now, pl: true }
      break
    case 'pause':
      entry.state = { ...st, pos: where, at: now, pl: false }
      break
    case 'seek':
      entry.state = { ...st, pos: args.pos, at: now }
      break
    case 'vol':
      entry.state = { ...st, ...(finite(args.vol) ? { vol: args.vol } : {}), ...(typeof args.mu === 'boolean' ? { mu: args.mu } : {}) }
      break
    case 'shuffle':
      entry.state = { ...st, sh: !!args.on }
      break
    case 'repeat':
      entry.state = { ...st, rp: args.mode }
      break
  }
}

/** *c* on the device this one controls; false when it controls none. */
export function press(c, args = {}) {
  const d = devices.target
  if (!d) return false
  guess(d, c, args)
  command(d, c, args).then((r) => {
    if (!r.ok) tell(r.why, d, 'unknown')
  })
  return true
}

let volWant = null
let volTimer = 0
let volLast = -Infinity
function sendVolume() {
  volTimer = 0
  const d = devices.target
  if (volWant == null || !d) return
  const vol = volWant
  volWant = null
  volLast = Date.now()
  command(d, 'vol', { vol }).then((r) => {
    if (!r.ok) tell(r.why, d, 'unknown')
  })
}
/** The volume there, dragged: the last value wins, at most three a second. */
export function volumeThere(v) {
  const d = devices.target
  if (!d) return
  volWant = clamp01(v)
  guess(d, 'vol', { vol: volWant })
  if (volTimer) return
  const wait = volLast + VOL_GAP - Date.now()
  if (wait <= 0) sendVolume()
  else volTimer = setTimeout(sendVolume, wait)
}

// A queue from the window (a song or list picked while controlling): played
// there.
function asTrack(f) {
  if (!f || typeof f !== 'object') return null
  if (f.url && (f.type === 'local' || f.type === 'stream')) return f
  return songToTrack(f)
}
function playThere(files, options = {}) {
  const start = Number.isInteger(options.startIndex) ? options.startIndex : options.autoplay ? 0 : -1
  if (start < 0) return false
  const tracks = (files || []).slice(start, start + MOVE_MAX).map(asTrack).map(roomTrack).filter(Boolean)
  if (tracks.length) press('list', { tracks, idx: 0 })
  return true
}

// What is pressed here while this device controls another goes there.
function hook(kind, detail = {}) {
  if (acting || !devices.target) return false
  // In a listening room, the room's own rules: nothing goes elsewhere.
  if (inRoom.value || isOff('devices')) {
    backHere()
    return false
  }
  const target = deviceOf(devices.target)
  const st = target && target.state
  switch (kind) {
    case 'play':
    case 'pause':
    case 'next':
    case 'prev':
      return press(kind)
    case 'toggle':
      return press(st && st.pl ? 'pause' : 'play')
    case 'seek':
      if (finite(detail.seconds)) press('seek', { pos: Math.max(0, detail.seconds) })
      return true
    case 'seekBy':
      // A step back or on (the keyboard's arrows): from where it is there.
      if (st && finite(detail.delta)) press('seek', { pos: Math.max(0, whereNow(st) + detail.delta) })
      return true
    case 'volume':
      volumeThere(detail.v)
      return true
    // The keyboard's volume steps, M, S and R: from what it is there.
    case 'volumeBy':
      if (st && finite(detail.delta)) volumeThere((finite(st.vol) ? st.vol : 0) + detail.delta)
      return true
    case 'mute':
      press('vol', { mu: !(st && st.mu) })
      return true
    case 'shuffle':
      press('shuffle', { on: !(st && st.sh) })
      return true
    case 'repeat': {
      const order = ['off', 'all', 'one']
      press('repeat', { mode: order[(order.indexOf((st && st.rp) || 'off') + 1) % order.length] })
      return true
    }
    case 'setPlaylist':
      return playThere(detail.files, detail.options || {})
    case 'enqueue': {
      const first = detail.tracks && roomTrack(asTrack(detail.tracks[0]))
      if (first) press('add', { track: first, next: !!detail.next })
      return true
    }
    case 'playAt':
      // Picked from the queue here: played there, from that song on.
      if (detail.autoplay === false) return false
      return playThere(player.playlist.value, { startIndex: detail.index })
    case 'radio':
      return true
  }
  return false
}

/** Control device *d*: what is pressed here plays there. */
export function control(d) {
  const entry = deviceOf(d)
  if (!entry || (devices.me && d === devices.me.d)) return false
  if (inRoom.value) {
    say('leaveRoom')
    return false
  }
  devices.target = d
  look(true, d)
  keepLooking()
  return true
}

/** Back to this device's own player; *key* says why (devices.note.*). */
export function backHere(key = '', name = '') {
  const was = deviceOf(devices.target)
  devices.target = ''
  clearTimeout(volTimer)
  volTimer = 0
  volWant = null
  keepLooking()
  if (key) say(key, name || (was ? was.name : ''))
}

function sourceHere() {
  const cur = player.currentTrack.value
  if (!cur) return null
  const list = player.playlist.value
  const order = [player.currentIndex.value, ...player.upcoming.value.slice(0, MOVE_MAX - 1)]
  const tracks = order.map((i) => roomTrack(list[i])).filter(Boolean)
  if (!tracks.length) return null
  return {
    tracks,
    idx: 0,
    pos: posNow(),
    pl: !!player.isPlaying.value,
    sh: !!player.shuffle.value,
    rp: player.repeatMode.value,
  }
}
function sourceThere(entry) {
  const st = entry && entry.state
  if (!st || !st.tr) return null
  return { tracks: [st.tr, ...(st.q || [])].slice(0, MOVE_MAX), idx: 0, pos: whereNow(st, Date.now()), pl: st.pl, sh: st.sh, rp: st.rp }
}

/** Move what plays (here, or on the device this one controls) to device
 *  *d*. Paused where it was only once it plays there; on any failure it
 *  goes on where it was, with a word why. Whether it moved. */
export async function moveTo(d) {
  const to = deviceOf(d)
  if (!to) return false
  if (stopIfOff('devices')) return false
  if (inRoom.value) {
    say('leaveRoom')
    return false
  }
  const from = devices.target
  const source = from ? sourceThere(deviceOf(from)) : sourceHere()
  if (!source) return false
  devices.moving = d
  devices.note = null
  try {
    const res = await send(d, 'move', { ...source, by: Date.now() + DONE_WAIT, within: DONE_WAIT })
    if (!res.sent) {
      say('offline', to.name)
      return false
    }
    const got = waitAck(res.i, GOT_WAIT)
    const done = waitAck(res.i, DONE_WAIT, (m) => m.step === 'done' || !m.ok)
    const first = await got
    if (!first) {
      doubtOne(d)
      say('didNotStart', to.name)
      return false
    }
    if (!first.ok) {
      tell(first.why, d)
      return false
    }
    const last = await done
    if (!last) {
      // It may yet start: it must not, with the music still going here.
      send(d, 'cmd', { c: 'pause' })
      say('didNotStart', to.name)
      return false
    }
    if (!last.ok) {
      tell(last.why, d)
      return false
    }
    if (from && from !== d) send(from, 'cmd', { c: 'pause' })
    else if (!from) local(() => player.pause())
    control(d)
    return true
  } finally {
    devices.moving = ''
  }
}

/** The music on the device this one controls, here: started where it is
 *  there, then paused there. */
export async function pullHere() {
  const d = devices.target
  const entry = deviceOf(d)
  const st = entry && entry.state
  backHere()
  if (!st || !st.tr) return false
  if (inRoom.value) {
    say('leaveRoom')
    return false
  }
  const got = await playable([st.tr, ...(st.q || [])], 0)
  if (!got) {
    say('noSong', entry.name)
    return false
  }
  const pos = whereNow(st, Date.now())
  local(() => {
    player.setRepeat(st.rp)
    player.setShuffle(!!st.sh)
    if (st.pl) player.setPlaylist(got.tracks, { startIndex: got.idx })
    else {
      player.setPlaylist(got.tracks)
      player.playAt(got.idx, { autoplay: false })
    }
    if (pos > 0.5) player.seek(pos)
  })
  send(d, 'cmd', { c: 'pause' })
  return true
}

// --- Pairing and the household, for the dialogs -------------------------------------------

async function ask(call, fallback) {
  try {
    const res = await call()
    return (res && res.data) || fallback
  } catch {
    return fallback
  }
}
export const openPairing = () => ask(() => API.devicesPairOpen(), { ok: false, why: 'offline' })
export const joinPairing = (code) => ask(() => API.devicesPairJoin(code), { ok: false, why: 'offline' })
export const answerPairing = (number) => ask(() => API.devicesPairAnswer(number), { ok: false })
export const closePairing = () => ask(() => API.devicesPairClose(), { ok: false })
export async function rename(name) {
  const res = await ask(() => API.devicesRename(name), { ok: false })
  refresh()
  return !!res.ok
}
export async function drop(d) {
  const res = await ask(() => API.devicesDrop(d), { ok: false })
  if (res.ok) forget(d)
  refresh()
  return !!res.ok
}
export async function leave() {
  backHere()
  const res = await ask(() => API.devicesLeave(), { ok: false })
  refresh()
  return !!res.ok
}
export async function startOver() {
  backHere()
  const res = await ask(() => API.devicesStartOver(), { ok: false })
  refresh()
  return !!res.ok
}

// --- Start ----------------------------------------------------------------------------------

let touchedAt = 0
/** Back in sight, or back on the network: the line checked on, this device
 *  said to be here, and what is shown asked afresh. */
export function backInTouch() {
  touchedAt = Date.now()
  attach()
  if (devices.target) look(true, devices.target)
  else if (pickerOpen.value) look(false)
}

let started = false
/** Device control listens: for what the backend says, for what changes here
 *  while anyone looks, and for presses while this device controls another. */
export async function start() {
  if (started) return
  started = true
  if (typeof window !== 'undefined') window.addEventListener('dannify:device', (e) => onDevice(e && e.detail))
  setRemoteHook(hook)
  watch(() => [inRoom.value, room.role, readyNow()].join('|'), attach)
  watch(inRoom, (on) => on && devices.target && backHere())
  watch(pickerOpen, (open) => {
    if (open) checkAll()
    keepLooking()
  })
  watch(
    () => isOff('devices'),
    (offNow) => offNow && devices.target && backHere()
  )
  watch(
    () => {
      const cur = player.currentTrack.value
      return [
        cur && (cur.video_id || cur.title),
        player.currentIndex.value,
        player.isPlaying.value,
        player.isBuffering.value,
        player.volume.value,
        player.isMuted.value,
        player.shuffle.value,
        player.repeatMode.value,
        player.seeks && player.seeks.value,
        player.playbackRate && player.playbackRate.value,
      ].join('|')
    },
    stateSoon
  )
  watch(
    () => player.upcoming.value.join(','),
    () => Date.now() < queueUntil && stateSoon()
  )
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', () => {
      // Followed by readyNow (watched above: the others are told).
      inSight.value = document.visibilityState !== 'hidden'
      // Back on screen: the line may have died meanwhile (a phone frozen, a
      // computer asleep). Attaching checks on it, and says this device is here.
      if (inSight.value) backInTouch()
    })
  }
  if (typeof window !== 'undefined') {
    window.addEventListener('online', backInTouch)
    window.addEventListener('focus', () => {
      if (Date.now() - touchedAt >= FOCUS_GAP) backInTouch()
    })
  }
  // A song that stalled or ran on says so: bars elsewhere follow what is said.
  setInterval(() => {
    if (player.isPlaying.value) sendState()
  }, STATE_EVERY)
  await refresh()
  await attach()
}
