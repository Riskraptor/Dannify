import { watch } from 'vue'
import API from '/src/model/api'
import { usePlayer, songToTrack } from '/src/model/player'
import { setPlaylist } from '/src/model/player/queue'
import { asRoom, exactTime, nudgeRate, setRoomHook } from '/src/model/player/transport'
import { currentIndex, playbackRate, playlist, repeatMode, shuffle } from '/src/model/player/state'
import { setRepeat, setShuffle } from '/src/model/player/order'
import { toast } from '/src/model/toast'
import { notify, looking, notifyAway } from '/src/model/notify'
import { play } from '/src/model/sounds'
import { stopIfOff, sayOff, limits } from '/src/model/control'
import { useAccount } from '/src/model/account'
import { t, currentLocale } from '/src/i18n'
import { room, can, openRoom, openPrivate, allowed, privateRefusal, PRIVATE_TAG, DEFAULT_PERMS } from './state'
import { ServerClock } from './clock'
import { correction, findId, heardTrack, roomTrack, sameSong, songOf, targetOf } from './follow'
import { cleanName as relayName, cleanSay, isolate, left, mentionsIn, names } from './chat'
import { partsOf, relayBase, shrinkImage, sizeLabel } from './media'
import { stickerLabel } from './stickers'

// A listening room, live: the connection to the relay (rooms/server.py),
// the host telling it what plays, and a guest's player following along.
//
// Every device plays the song itself. The host says which song, where in it
// and when (in the relay's time, which every device measures its distance
// from), and each guest works out where that puts the song now: a little
// off and it plays 2% faster or slower until it is back; far off and it
// jumps. A guest's own presses are the room's to answer: pause is for that
// guest alone, "play" catches up, and choosing another song becomes a
// suggestion to the host.
//
// This device says it understands the relay's newer messages ("v": 2):
// who is typing, marks on a message, a new code. A relay from before them
// says nothing of them, and this device then does without.

const SAVED = 'dn.room'
const NAME_KEY = 'dn.roomName'
const V = 3
// What this device can show, said when it comes in, so a relay passes nothing
// on that would be dropped here without a word.
// 'changes': coming back, it takes the edits and unsends of what it saw before.
const CAPS = ['private', 'receipts', 'changes']
const WAKE_TIMEOUT = 75_000 // a free relay asleep takes up to a minute to start
const FOLLOW_EVERY = 250
const HEARTBEAT = 5000
const JUMP_GAP = 2000 // after a jump, buffering: no second jump straight away

const player = usePlayer()
const clock = new ServerClock()
let ws = null
let base = '' // where the relay's pictures and files are fetched from (https://host)
let creds = null // { code, key, token, name, role }
let intent = null // what to send once connected: { t: 'create' | 'join', ... }
let leaving = false
let retries = 0
let retryTimer = 0
let pingTimer = 0
let followTimer = 0
let beatTimer = 0
let pendingPings = new Map()
let lastState = null
let loadingFor = ''
let lastJump = 0
let rev = 0
let ownRate = null
// A guest's own shuffle and repeat, set aside while the host's order plays.
let ownOrder = null
let queueRev = -1
let stopWatching = null
let reactionKey = 0

// --- Names and memory -----------------------------------------------------------

export function defaultName() {
  try {
    const kept = localStorage.getItem(NAME_KEY)
    if (kept) return kept
  } catch {
    // nothing kept
  }
  // Your Dannify profile's name, else the Google account's.
  return (useAccount().displayName.value || '').split(' ')[0] || ''
}

/** The name a room offers before one is typed: the one used last, or this
 *  device's own (a phone's name, as Bluetooth shows it; the person signed in
 *  to a computer), or the Google account's first name. Changed once, the
 *  changed one is kept. */
export async function suggestedName() {
  try {
    if (localStorage.getItem(NAME_KEY)) return defaultName()
  } catch {
    // nothing kept
  }
  try {
    const res = await API.getRoomsConfig()
    // Cut whole: a phone named with emoji, cut in the middle of one, made a
    // name the relay could not pass on.
    const device = relayName((res.data && res.data.device) || '')
    if (device) return device
  } catch {
    // not known
  }
  return defaultName()
}

/** Keep a name typed for rooms, for next time. */
export function keepName(name) {
  const clean = relayName(name)
  if (!clean) return
  try {
    localStorage.setItem(NAME_KEY, clean)
  } catch {
    // not kept
  }
}

let rememberedAt = 0
function remember() {
  rememberedAt = Date.now()
  try {
    // With the newest message seen: a restart (Android let it go while put
    // away) is given what was said since.
    if (creds) localStorage.setItem(SAVED, JSON.stringify({ ...creds, since: lastSaidAt, at: Date.now() }))
    else localStorage.removeItem(SAVED)
    if (creds && creds.name) localStorage.setItem(NAME_KEY, creds.name)
  } catch {
    // not kept: no coming back after a restart
  }
}

// The newest message seen, kept a moment after it comes (not only once a
// minute): after a restart what was seen is drawn again quietly, and only what
// is new is new (it was a minute's worth of messages told again).
let rememberTimer = 0
function rememberSoon() {
  if (!rememberTimer) {
    rememberTimer = setTimeout(() => {
      rememberTimer = 0
      if (creds) remember()
    }, 1500)
  }
}

// --- The connection ---------------------------------------------------------------

async function relayUrl() {
  const res = await API.getRoomsConfig()
  const servers = (res.data && res.data.servers) || []
  if (!servers.length) throw new Error('no relay')
  return servers[0]
}

/** A free relay sleeps when nobody uses it: a plain request wakes it. */
async function wake(url) {
  const http = url.replace(/^ws/, 'http').replace(/\/ws(\?.*)?$/, '/')
  const until = Date.now() + WAKE_TIMEOUT
  while (Date.now() < until) {
    if (leaving) return false
    try {
      const ctrl = new AbortController()
      const timer = setTimeout(() => ctrl.abort(), 20_000)
      const res = await fetch(http, { cache: 'no-store', signal: ctrl.signal })
      clearTimeout(timer)
      if (res.ok) return true
    } catch {
      // still waking, or offline: try again shortly
    }
    await new Promise((r) => setTimeout(r, 2500))
  }
  return false
}

// The connect in progress, so a second (a wake while one is waiting on a
// sleeping relay) does not run beside it.
let connecting = 0
let connectGen = 0

async function connect() {
  if (stopIfOff('rooms')) {
    room.status = 'idle'
    return
  }
  clearTimeout(retryTimer)
  const gen = ++connectGen
  connecting = gen
  try {
    await connectOnce(gen)
  } finally {
    if (connecting === gen) connecting = 0
  }
}

async function connectOnce(gen) {
  const stale = () => gen !== connectGen
  let url
  try {
    url = await relayUrl()
    if (stale()) return
    base = relayBase(url)
  } catch (err) {
    if (err && err.ownerRefused) sayOff('rooms')
    if (room.status === 'lost') return retry()
    fail('rooms.failed')
    return
  }
  if (leaving || stale()) return
  if (room.status !== 'lost') room.status = 'waking'
  if (!(await wake(url))) {
    if (leaving || stale()) return
    if (room.status === 'lost') return retry()
    fail('rooms.failed')
    return
  }
  if (leaving || stale()) return
  if (room.status !== 'lost') room.status = 'connecting'
  let socket
  try {
    socket = new WebSocket(url)
  } catch {
    return room.status === 'lost' ? retry() : fail('rooms.failed')
  }
  // One line at a time: one left from before is let go.
  const before = ws
  ws = socket
  if (before && before !== socket) {
    try {
      before.close()
    } catch {
      // gone already
    }
  }
  socket.onopen = () => {
    if (ws !== socket) return
    retries = 0
    lastHeardAt = Date.now()
    lastPingAt = 0
    clock.reset()
    pingBurst()
    if (intent) {
      // Coming back: what was said since the newest message seen (after a
      // restart, since this device came in: what it had seen is drawn again).
      const since = intent.token ? askFrom || lastSaidAt : 0
      askedSince = since
      send(since ? { ...intent, since } : intent)
    }
  }
  socket.onmessage = (event) => {
    if (ws !== socket) return
    lastHeardAt = Date.now()
    let msg
    try {
      msg = JSON.parse(event.data)
    } catch {
      return
    }
    if (msg && typeof msg === 'object') hear(msg)
  }
  socket.onclose = (event) => lineGone(socket, event && event.code)
}

function lineGone(socket, code = 0) {
  if (ws !== socket) return
  ws = null
  // What was on its way is either in (the missed messages say, and it is
  // let go then) or not: put back to go again, in order.
  if (unechoed.length) outbox.unshift(...unechoed.splice(0))
  if (uploading) uploading.fail({ code: 'lost' })
  staleStarts = 0
  privateLineLost()
  clearInterval(pingTimer)
  clearTimeout(pongTimer)
  pongTimer = 0
  if (leaving || !creds) {
    if (room.status !== 'idle' && !creds) room.status = 'idle'
    return
  }
  // At the door: knocked again once back. Never in yet (a first try that
  // did not get through): no room to get back into.
  if (room.status === 'waiting') {
    room.status = 'connecting'
    retry()
    return
  }
  if (room.status !== 'in' && room.status !== 'lost') {
    fail('rooms.failed')
    return
  }
  room.status = 'lost'
  room.lostAt = room.lostAt || Date.now()
  room.typing.splice(0)
  typingSent = 0
  // More than a line may send in a moment closes it: said in words, and it
  // goes back in by itself.
  if (code === 4008) toast(t('rooms.tooManyLine'), { icon: 'ph:hourglass-medium', key: 'room-slow' })
  retry()
}

// Asked of a line that may be dead without knowing it (a computer back from
// sleep, a change of network): any answer soon says it lives; none, and it is
// let go and opened again rather than waiting minutes for the system to see.
// Only while on screen: a page put away has its answers held back by the
// system (below), and there silence says nothing.
let lastHeardAt = 0
let lastPingAt = 0
let pongTimer = 0
const PONG_WAIT = 6000
const QUIET_MAX = 25_000

function onScreen() {
  return typeof document === 'undefined' || document.visibilityState !== 'hidden'
}

function askIfAlive() {
  if (pongTimer || !onScreen() || !ws) return
  const socket = ws
  const asked = Date.now()
  pongTimer = setTimeout(() => {
    pongTimer = 0
    if (ws !== socket || lastHeardAt >= asked || !onScreen()) return
    socket.onclose = null
    lineGone(socket)
    try {
      socket.close()
    } catch {
      // gone already
    }
  }, PONG_WAIT)
}

/** What this device says to come back into its room. */
function comeBack() {
  return creds.role === 'host'
    ? { t: 'create', v: V, caps: CAPS, name: creds.name, code: creds.code, key: creds.key, token: creds.token, ask: !!creds.ask }
    : { t: 'join', v: V, caps: CAPS, name: creds.name, code: creds.code, token: creds.token }
}

// Woken by a phone's own side while put away (every 20 s in a room), or
// back on screen. Out of sight the page runs only what such a call does at
// once: its timers, and even the answers to what it sent, wait until it is
// shown again (seen on a Galaxy S23, Android 16). The line itself is kept
// open by the system, so silence is no sign it is dead, and it is never
// closed for that. A line that did drop is opened again: at once when it
// can, else the moment the page runs again.
export function wakeUp() {
  if (leaving || !creds || (room.status !== 'in' && room.status !== 'lost')) return
  const socket = ws
  if (socket && socket.readyState === 1) {
    ping()
    askIfAlive()
    return
  }
  if ((socket && socket.readyState === 0) || connecting) return // on its way up
  // Closing or closed: lost, so a failure on the way back is tried again
  // rather than ending the room.
  room.status = 'lost'
  room.lostAt = room.lostAt || Date.now()
  clearTimeout(retryTimer)
  intent = comeBack()
  connect()
}

function retry() {
  clearTimeout(retryTimer)
  if (leaving || !creds) return
  // Not all in step: a whole room coming back at once is spread out a little.
  const wait = Math.min(15000, 1000 * 2 ** Math.min(retries, 4)) * (0.8 + Math.random() * 0.4)
  retries += 1
  intent = comeBack()
  retryTimer = setTimeout(connect, wait)
}

function send(msg) {
  if (ws && ws.readyState === 1) {
    ws.send(JSON.stringify(msg))
    return true
  }
  return false
}

function fail(word, params = null) {
  room.status = 'idle'
  room.error = word
  room.errorParams = params
}

function ping() {
  const c = clock.local()
  const stamp = Date.now()
  // A long gap between pings on screen: the computer slept. A long silence:
  // the line may have died unseen. Either way it is asked.
  if ((lastPingAt && stamp - lastPingAt > 20_000) || stamp - lastHeardAt > QUIET_MAX) askIfAlive()
  lastPingAt = stamp
  pendingPings.set(Math.round(c), c)
  if (pendingPings.size > 20) pendingPings = new Map([...pendingPings].slice(-10))
  send({ t: 'ping', c: Math.round(c) })
}

// A few quick pings to learn the clock, then one every ten seconds.
function pingBurst() {
  clearInterval(pingTimer)
  let quick = 0
  ping()
  pingTimer = setInterval(() => {
    ping()
    quick += 1
    if (quick === 6) {
      clearInterval(pingTimer)
      pingTimer = setInterval(ping, 10_000)
    }
  }, 400)
}

/** A time in the relay's clock, in this device's. */
function localTime(serverMs, serverNow) {
  if (!(serverMs > 0)) return 0
  if (clock.ready) return serverMs - clock.offset
  return serverNow > 0 ? serverMs - (serverNow - Date.now()) : serverMs
}

// --- What the relay says --------------------------------------------------------------

function hear(msg) {
  switch (msg.t) {
    case 'pong': {
      const sent = pendingPings.get(msg.c)
      pendingPings.delete(msg.c)
      if (sent) clock.record(sent, msg.s)
      // Still here: a restart within the next few minutes goes back in.
      if (creds && room.status === 'in' && Date.now() - rememberedAt > 60_000) remember()
      break
    }
    case 'room': {
      const again = known !== null
      // A relay that restarted remembers nothing of how the admin set the
      // room: said again below.
      const had = again && room.role === 'host' ? { chat: room.chatOn, perms: { ...room.perms }, cos: room.members.filter((m) => m.role === 'co').map((m) => m.id) } : null
      // The same id as before: the relay knows who everyone is (it signed what
      // they came back with), so ids in hand still mean the same people.
      const sameIds = !!(again && room.you && msg.you && room.you.id === msg.you.id)
      refusedSince = 0
      if (again && room.code && msg.code !== room.code) line('code')
      // Back under a new id (the relay restarted): the old one is not
      // somebody who left.
      if (again && room.you && msg.you && room.you.id !== msg.you.id) known.delete(room.you.id)
      room.status = 'in'
      room.error = ''
      room.errorParams = null
      room.lostAt = 0
      room.code = msg.code
      room.you = msg.you
      // A relay from before the chat says nothing of it: no chat there.
      room.canChat = msg.chat !== undefined
      room.features = Array.isArray(msg.features) ? msg.features.filter((f) => typeof f === 'string') : []
      room.codeEnds = localTime(Number(msg.codeEnds) || 0, Number(msg.now) || 0)
      room.grace = Number(msg.grace) || 90
      setMembers(msg, again ? 'back' : 'fresh', !!msg.restored && sameIds)
      codesHad.add(msg.code)
      // A name changed while the line was down: the relay still has the old
      // one, and taking it from the welcome undid the change.
      const wanted = renamedAway && creds && creds.name ? creds.name : ''
      renamedAway = false
      // What was said until now is in the missed messages that follow (asked
      // for with *since*), so the next time back asks from here. A device that
      // had heard nothing yet used to ask for nothing, and missed all of it.
      // (A millisecond before it: one said in the same one is not lost.)
      const relayNow = Number(msg.now) || 0
      if (relayNow - 1 > lastSaidAt) lastSaidAt = relayNow - 1
      creds = {
        ...(creds || {}),
        code: msg.code,
        token: msg.token,
        key: msg.key || (creds && creds.key) || '',
        name: msg.you.name,
        role: msg.host === msg.you.id ? 'host' : 'guest',
        // When this device came in (the relay's clock): after a restart it asks
        // from then, and what it had seen is drawn again (in memory only).
        joinedAt: (creds && creds.joinedAt) || relayNow,
        // The codes it has had, for the notifications shown under each.
        codes: [...codesHad].slice(-10),
      }
      if (wanted && wanted !== msg.you.name) {
        creds.name = wanted
        send({ t: 'rename', name: wanted })
      }
      // The missed messages that come next: those it had seen before a
      // restart are drawn again without a sound or a count.
      quietUntil = seenUntil
      seenUntil = 0
      askFrom = 0
      remember()
      intent = null
      becomeRole()
      if (msg.state && room.role === 'guest') takeState(msg.state)
      if (had && room.role === 'host') setRoomAgain(had, msg, sameIds)
      typingSent = 0
      // A picture cut off with the line: not waited on (it would hold up the
      // next one for two minutes).
      if (abandoned) {
        send({ t: 'media-cancel', id: abandoned })
        abandoned = ''
      }
      // Said while the line was down: sent now, in order.
      if (outbox.length && !drainTimer) drainTimer = setTimeout(drain, 300)
      askForReplies()
      break
    }
    case 'private':
      heardPrivate(msg)
      break
    case 'private-got':
      heardGot(msg)
      break
    case 'history':
      heardHistory(msg)
      break
    case 'members':
      setMembers(msg)
      if (creds) {
        const role = msg.host === (room.you && room.you.id) ? 'host' : 'guest'
        if (role !== creds.role) {
          creds.role = role
          remember()
          if (role === 'host') toast(t('rooms.youAreHost'), { icon: 'ph:crown-simple-fill' })
        }
      }
      becomeRole()
      break
    case 'key':
      if (creds) {
        creds.key = msg.key
        remember()
      }
      break
    case 'code':
      // The host made a new code: the old one lets nobody new in.
      if (typeof msg.code !== 'string' || !msg.code) break
      if (room.code && room.code !== msg.code) line('code')
      room.code = msg.code
      codesHad.add(msg.code)
      room.codeEnds = localTime(Number(msg.codeEnds) || 0, 0)
      if (creds) {
        creds.code = msg.code
        creds.codes = [...codesHad].slice(-10)
        remember()
      }
      break
    case 'state':
      if (room.role === 'guest') takeState(msg.state)
      break
    case 'waiting':
      room.status = 'waiting'
      room.code = msg.code
      break
    case 'knock':
      if (!room.knocks.some((k) => k.id === msg.id)) room.knocks.push({ id: msg.id, name: msg.name })
      play('join')
      if (!looking()) {
        notify({ title: t('rooms.knockToast', { name: msg.name }), text: '', tag: 'room-knock', onClick: () => openRoom(), source: t('rooms.title'), hidden: { title: t('notices.hiddenKnock') }, steady: true })
      } else if (!panelShown) {
        toast(t('rooms.knockToast', { name: isolate(msg.name) }), {
          icon: 'ph:hand-waving',
          key: 'room-knock',
          action: { label: t('rooms.open'), run: () => openRoom() },
        })
      }
      break
    case 'knock-gone':
      room.knocks = room.knocks.filter((k) => k.id !== msg.id)
      break
    case 'suggest': {
      const track = heardTrack(msg.track)
      if (!track || !msg.from) break
      room.suggestions.unshift({ id: msg.id, from: msg.from, track })
      room.suggestions.splice(20)
      toast(t('rooms.suggestFrom', { name: isolate(msg.from.name), title: isolate(track.title) }), {
        icon: 'ph:hand-waving',
        action: { label: t('rooms.playNext'), run: () => acceptSuggestion(msg.id) },
      })
      break
    }
    case 'suggested':
      toast(t('rooms.suggested'), { icon: 'ph:paper-plane-tilt', tone: 'success' })
      break
    case 'react': {
      const key = ++reactionKey
      room.reactions.push({ key, e: msg.e, name: msg.name })
      if (room.reactions.length > 12) room.reactions.splice(0, room.reactions.length - 12)
      setTimeout(() => {
        const i = room.reactions.findIndex((r) => r.key === key)
        if (i >= 0) room.reactions.splice(i, 1)
      }, 3200)
      if (!room.you || msg.from !== room.you.id) play('reaction')
      break
    }
    case 'said':
      heardSaid(msg)
      break
    case 'said-ok':
      // A reply sent again that was in the room already.
      saidAlready(String(msg.ref || ''))
      break
    case 'cmd':
      if (room.role === 'host') runCommand(msg)
      break
    case 'beat':
      // Where the room's song is now: the last state, brought up to date.
      if (room.role === 'guest' && lastHeard && Number.isFinite(msg.pos)) {
        takeState({ ...lastHeard, pos: msg.pos, at: Number(msg.at) || lastHeard.at, playing: !!msg.playing, rate: Number(msg.rate) || 1 })
      }
      break
    case 'host':
      // Why the admin changed, for the line the members' update makes.
      handedOver = { why: String(msg.why || ''), at: Date.now() }
      break
    case 'idle':
      heardIdle(msg)
      break
    case 'edited':
      heardEdit(msg)
      break
    case 'unsent':
      heardUnsend(msg)
      break
    case 'typing':
      heardTyping(msg)
      break
    case 'mark':
      heardMark(msg)
      break
    case 'denied':
      finish(msg.why === 'wait' ? 'rooms.doorWaited' : 'rooms.denied')
      break
    case 'kicked':
      finish('rooms.kicked')
      break
    case 'ended':
      finish('rooms.ended')
      break
    case 'media-go':
      // The answer to one taken back before it came: that one, let go, and
      // not taken for the next.
      if (staleStarts > 0) {
        staleStarts -= 1
        if (typeof msg.id === 'string') send({ t: 'media-cancel', id: msg.id })
        break
      }
      if (uploading) uploading.go(msg)
      break
    case 'media-ok':
      if (uploading) uploading.ok(msg)
      break
    case 'error':
      // Words for one person refused: said in that conversation, nothing else.
      if (msg.do === 'private') {
        privateRefused(msg)
        break
      }
      // A picture or a file refused: that one fails, nothing else. (The
      // answer to one already taken back says nothing of the next.)
      if (msg.do === 'media') {
        if (staleStarts > 0) staleStarts -= 1
        else if (uploading) uploading.fail(msg)
        break
      }
      // What one thing was refused: the room goes on.
      if (msg.code === 'too-fast') {
        // Said faster than the room takes: sent again in its turn, not lost,
        // and the person told why it has not appeared yet.
        const refused = takeUnechoed(msg.ref)
        if (refused) outbox.splice(held++, 0, refused)
        room.holding = outbox.length
        toast(t('rooms.tooFastHold'), { icon: 'ph:hourglass-medium', key: 'room-slow' })
        if (!drainTimer) drainTimer = setTimeout(drain, Math.max(200, (Number(msg.wait) || 0.8) * 1000))
        break
      }
      if (msg.code === 'not-allowed') {
        toast(t('rooms.notAllowed'), { icon: 'ph:lock-simple', key: 'room-not-allowed' })
        break
      }
      if (msg.code === 'too-late' || msg.code === 'not-yours' || msg.code === 'gone') {
        toast(t(msg.code === 'too-late' ? 'rooms.editTooLate' : 'rooms.cannotChange'), { icon: 'ph:clock', key: 'room-edit' })
        break
      }
      if (msg.code === 'chat-off') {
        // Refused: it will not come back. Its words go back in the box (when
        // nothing else is being written there), not lost.
        const refused = takeUnechoed(msg.ref) || {}
        replyOver(refused.ref)
        if (refused.text && !room.draft && !repliesTaken.has(refused.ref)) room.draft = refused.text
        // Off for everyone, or only for this person (the admin limited who
        // may write: the room's word on that came first, and stands).
        const limited = can('roles') && !allowed('chat')
        if (!limited) room.chatOn = false
        toast(t(limited ? 'rooms.chatNotAllowed' : 'rooms.chatOffToast'), { icon: 'ph:chat-circle-slash', key: 'room-chat' })
        break
      }
      if (msg.code === 'taken' && creds && creds.role === 'host') {
        // The room went on with someone else as host: join it as a guest.
        creds.role = 'guest'
        intent = comeBack()
        send(intent)
        break
      }
      if ((msg.code === 'no-room' || msg.code === 'slow-down') && room.status === 'lost' && creds && creds.token) {
        // Coming back after the relay restarted: the room is back once its
        // host is. Tried again while the place would have been kept, and a
        // while after the relay first answered: one that took most of that
        // time to come back up leaves the host its moment to come back too.
        const stamp = Date.now()
        if (!refusedSince) refusedSince = stamp
        const since = stamp - (room.lostAt || stamp)
        if (since < (room.grace || 90) * 1000 || stamp - refusedSince < HOST_BACK_WAIT) {
          const socket = ws
          ws = null
          clearInterval(pingTimer)
          if (socket) socket.close()
          retry()
          break
        }
      }
      finish(
        {
          'no-room': 'rooms.noRoom',
          'room-full': 'rooms.roomFull',
          'slow-down': msg.wait > 0 ? 'rooms.slowDownFor' : 'rooms.slowDown',
          'old-code': 'rooms.oldCode',
          'code-ended': 'rooms.codeEnded',
          full: 'rooms.failed',
          taken: 'rooms.noRoom',
        }[msg.code] || 'rooms.failed',
        { quiet: true, params: msg.wait > 0 ? { time: left(Date.now() + msg.wait * 1000, Date.now(), currentLocale.value) } : null }
      )
      break
  }
}

// Who is in the room, as last said: to tell who came, went, or changed name.
let known = null // Map id -> { name, away }
let handedOver = null // { why, at }: the relay said why the admin changed
let knownHost = null // { name, me }

// Back in after the connection went: those not there yet are expected back
// a while (the relay may have restarted, and everyone comes back one by
// one, under new ids). Their coming back says nothing.
let expected = new Map() // name -> until

// mode: 'fresh' (just in), 'back' (in again after the connection went), or
// 'update'. *restored*: the relay restarted and everyone is on their way back
// under the ids they had.
function setMembers(msg, mode = 'update', restored = false) {
  const list = Array.isArray(msg.members) ? msg.members : []
  const me = room.you && room.you.id
  const next = new Map(list.map((m) => [m.id, { name: m.name, away: !!m.away }]))
  if (mode === 'fresh') expected = new Map()
  if (known && mode !== 'fresh') {
    const now = Date.now()
    const came = []
    const went = []
    for (const [id, m] of next) {
      const was = known.get(id)
      if (id === me) continue
      if (!was) {
        if ((expected.get(m.name) || 0) > now) expected.delete(m.name)
        else came.push(m.name)
      } else if (was.name !== m.name) line('rename', { name: was.name, to: m.name })
      if (m.away) dropTyping(id)
    }
    for (const [id, m] of known) {
      if (!next.has(id) && id !== me) {
        dropTyping(id)
        // The same name gone and come at once is the same person back under
        // a new id: nothing to say.
        const again = came.indexOf(m.name)
        if (again >= 0) came.splice(again, 1)
        else if (mode === 'back') expected.set(m.name, now + (room.grace || 90) * 1000)
        else went.push(m.name)
      }
    }
    for (const name of came) line('join', { name })
    for (const name of went) line('leave', { name })
    // A new host: told by who it is, not by its id (which a restarted relay
    // changes for everyone).
    const host = next.get(msg.host)
    const hostIsMe = msg.host === me
    if (knownHost && host && (hostIsMe !== knownHost.me || (!hostIsMe && host.name !== knownHost.name))) {
      const why = handedOver && Date.now() - handedOver.at < 10_000 ? handedOver.why : ''
      line('host', { name: host.name, me: hostIsMe, why, was: knownHost.name })
      handedOver = null
    }
    const chatOn = msg.chat !== false
    if (room.canChat && chatOn !== room.chatOn) line(chatOn ? 'chatOn' : 'chatOff')
    if (came.length) play('join')
    else if (went.length) play('leave')
  }
  known = next
  knownHost = next.has(msg.host) ? { name: next.get(msg.host).name, me: msg.host === me } : null
  room.host = msg.host
  room.members = list
  if (msg.perms && typeof msg.perms === 'object') room.perms = { ...DEFAULT_PERMS, ...msg.perms }
  room.ask = !!msg.ask
  room.chatOn = msg.chat !== false
  if (creds) creds.ask = room.ask
  const mine = me && next.get(me)
  if (mine && room.you.name !== mine.name) room.you = { ...room.you, name: mine.name }
  if (room.you) room.role = msg.host === room.you.id ? 'host' : 'guest'
  // A private conversation is with that person, whose name may change. Gone
  // under this id, it is over: someone else may have taken the name, so it is
  // never moved to a new id. A relay that restarted and kept the ids has them
  // on their way back, under the same one, and it carries on when they are.
  if (restored) privatesBackBy = Date.now() + (room.grace || 90) * 1000 + HOST_BACK_WAIT
  for (const c of Object.values(room.privates)) {
    const m = next.get(c.id)
    if (m) {
      c.name = m.name
      c.backBy = 0
    } else if (restored) c.backBy = privatesBackBy
  }
  settlePrivates()
}

// Who a conversation waits for, and for how long.
let privatesBackBy = 0
let privatesTimer = 0

function settlePrivates() {
  clearTimeout(privatesTimer)
  const now = Date.now()
  let waiting = 0
  for (const c of Object.values(room.privates)) {
    const here = room.members.some((m) => m.id === c.id)
    c.gone = !here && !(c.backBy > now)
    if (!here && c.backBy > now) waiting = Math.max(waiting, c.backBy)
  }
  if (waiting) privatesTimer = setTimeout(settlePrivates, waiting - now + 50)
}

// Back in a room a restarted relay made anew: how the admin had it set, and,
// where everyone came back as themselves, who the co-admins were (they may not
// be back yet) and who was removed (they stay out, whatever they kept).
function setRoomAgain(had, msg, sameIds) {
  if (room.canChat && had.chat !== (msg.chat !== false)) send({ t: 'chat', on: had.chat })
  if (can('roles') && msg.perms && Object.keys(had.perms).some((k) => had.perms[k] !== msg.perms[k])) send({ t: 'perms', perms: had.perms })
  if (!sameIds || !can('steady')) return
  const members = Array.isArray(msg.members) ? msg.members : []
  const cos = had.cos.filter((id) => !members.some((m) => m.id === id && m.role === 'co'))
  const out = msg.restored ? [...removed] : []
  if (cos.length || out.length) send({ t: 'restore', cos, out })
}

// --- Host -------------------------------------------------------------------------------

function snapshot() {
  const list = player.playlist.value
  const track = player.currentTrack.value
  rev += 1
  const state = {
    track: roomTrack(track),
    playing: player.isPlaying.value && !player.isBuffering.value,
    pos: track ? exactTime() : 0,
    at: Math.round(clock.now()),
    rate: playbackRate.value || 1,
    queue: player.upcoming.value.slice(0, 20).map((i) => roomTrack(list[i])).filter(Boolean),
    rev,
  }
  showNow(state)
  return state
}

// What the room's window shows of what plays: the song and the next few.
function showNow(state) {
  room.now = state && state.track
    ? {
        track: state.track,
        queue: (state.queue || []).slice(0, 5),
        playing: !!state.playing,
        // Where it was, and when by this device's clock: the window counts on.
        pos: Number(state.pos) || 0,
        local: localTime(Number(state.at) || 0, 0) || Date.now(),
        rate: Number(state.rate) || 1,
      }
    : null
}

let tellTimer = 0
function tell() {
  clearTimeout(tellTimer)
  tellTimer = setTimeout(() => {
    if (room.role === 'host' && room.status === 'in') send({ t: 'state', state: snapshot() })
  }, 120)
}

// Now and then while playing, a relay from 5.0 is told only where the song
// is (a few dozen bytes); the song and the queue go when they change. Ten
// times less to send to everyone in the room.
function beat() {
  if (room.role !== 'host' || room.status !== 'in' || !player.currentTrack.value) return
  send({
    t: 'beat',
    pos: exactTime(),
    at: Math.round(clock.now()),
    playing: player.isPlaying.value && !player.isBuffering.value,
    rate: playbackRate.value || 1,
    rev,
  })
}

function becomeRole() {
  if (stopWatching) stopWatching()
  stopWatching = null
  clearInterval(beatTimer)
  clearInterval(followTimer)
  if (room.status !== 'in') return
  setRoomHook(hook)
  if (room.role === 'host') {
    nudgeRate(1)
    restoreRate()
    restoreOrder()
    const stops = [
      watch(() => [player.currentTrack.value && player.currentTrack.value.video_id, player.currentIndex.value], tell),
      watch(() => [player.isPlaying.value, player.isBuffering.value], tell),
      watch(() => player.upcoming.value.join(','), tell),
      watch(playbackRate, tell),
    ]
    stopWatching = () => stops.forEach((s) => s())
    // Now and then, so a late joiner and every guest's sense of where the
    // host is stay fresh.
    beatTimer = setInterval(() => player.isPlaying.value && (can('beat') ? beat() : tell()), HEARTBEAT)
    tell()
  } else {
    room.following = true
    setAsideOrder()
    followTimer = setInterval(follow, FOLLOW_EVERY)
    document.addEventListener('visibilitychange', onShown)
    const stopShown = () => document.removeEventListener('visibilitychange', onShown)
    stopWatching = stopShown
  }
}

// Back on screen after the phone was put away: wherever the room got to,
// at once (a page out of sight may have been held back by the system).
function onShown() {
  if (document.visibilityState !== 'visible' || room.role !== 'guest') return
  lastJump = 0
  loadingFor = ''
  follow()
}

export function acceptSuggestion(id) {
  const i = room.suggestions.findIndex((s) => s.id === id)
  if (i < 0) return
  const { track } = room.suggestions[i]
  room.suggestions.splice(i, 1)
  asRoom(() => player.enqueueNext(songOf(track)))
}

export function dismissSuggestion(id) {
  const i = room.suggestions.findIndex((s) => s.id === id)
  if (i >= 0) room.suggestions.splice(i, 1)
}

export function letIn(id, yes) {
  room.knocks = room.knocks.filter((k) => k.id !== id)
  send({ t: 'let', id, yes: !!yes })
}

export function setAsk(on) {
  send({ t: 'ask', on: !!on })
}

// Who the admin removed: said again to a relay that restarted.
const removed = new Set()

export function removeMember(id) {
  if (send({ t: 'kick', id })) removed.add(id)
}

export function makeHost(id) {
  send({ t: 'promote', id })
}

/** The host makes a new code: the old one lets nobody new in from now on,
 *  and everyone in the room moves to the new one. False where the relay
 *  cannot. */
export function renew() {
  if (room.role !== 'host' || room.status !== 'in' || !can('renew')) return false
  // The relay takes one in a few seconds and says nothing of the rest.
  const stamp = Date.now()
  if (stamp - lastRenew < RENEW_GAP) {
    toast(t('rooms.slowerPlease'), { icon: 'ph:hourglass-medium', key: 'room-slow' })
    return false
  }
  lastRenew = stamp
  return send({ t: 'renew' })
}

// --- Guest --------------------------------------------------------------------------------

// The state as the relay said it last, for a beat to bring up to date.
let lastHeard = null

function takeState(heard) {
  if (heard && heard.playing) room.idle = null
  if (!heard) return
  lastHeard = heard
  const queue = Array.isArray(heard.queue) ? heard.queue.map(heardTrack).filter(Boolean) : []
  const state = { ...heard, track: heardTrack(heard.track), queue }
  lastState = state
  showNow(state)
  if (state.rate && state.rate !== playbackRate.value) {
    if (ownRate == null) ownRate = playbackRate.value
    asRoom(() => player.setPlaybackRate(state.rate))
  }
  follow()
}

async function load(state) {
  const want = state.track
  const key = `${want.id}|${want.title}|${state.rev}`
  if (loadingFor === key) return
  loadingFor = key
  let song = songOf(want)
  if (!song.video_id) {
    const id = await findId(want)
    if (!id) {
      room.sync = 'missing'
      return
    }
    song = { ...song, video_id: id, song_id: id }
  }
  // Still the room's song after the look-up (it may have moved on, or ended).
  if (!lastState || (lastState !== state && !sameSong({ title: want.title, artist: want.artist, video_id: song.video_id }, lastState.track))) return
  // Already in this device's queue (the host moved on to the next song):
  // played from there, loaded ahead, so there is no gap of silence.
  const list = player.playlist.value
  const queued = player.upcoming.value.find((i) => sameSong(list[i], { ...want, id: song.video_id }))
  if (queued !== undefined) {
    asRoom(() => player.playAt(queued))
    return
  }
  // Its queue is the room's: "Up next" shows what the host has lined up.
  const rest = (state.queue || []).map(songOf)
  asRoom(() => setPlaylist([songToTrack(song), ...rest.map(songToTrack)], { startIndex: 0 }))
}

function follow() {
  if (room.role !== 'guest' || room.status !== 'in') return
  const state = lastState
  if (!state || !state.track) {
    room.sync = 'waiting'
    if (player.isPlaying.value) asRoom(() => player.pause())
    return
  }
  if (!sameSong(player.currentTrack.value, state.track)) {
    // This device reached the end a moment before the host and is already
    // on the song after: the host's word comes in a second.
    const ending = state.playing && state.track.duration && targetOf(state, clock.now()) > state.track.duration - 3
    if (ending && state.queue && state.queue[0] && sameSong(player.currentTrack.value, state.queue[0])) return
    if (room.sync !== 'missing') room.sync = 'loading'
    load(state)
    return
  }
  loadingFor = ''
  syncQueue(state)
  if (!room.following) {
    room.sync = 'paused'
    nudgeRate(1)
    return
  }
  const here = exactTime()
  if (state.playing) {
    if (player.isBuffering.value) {
      room.sync = 'loading'
      return
    }
    const target = targetOf(state, clock.now())
    if (state.track.duration && target > state.track.duration + 1) return // the host is changing song
    if (!player.isPlaying.value) asRoom(() => player.play())
    const drift = target - here
    const fix = correction(drift)
    if (fix.jump) {
      if (Date.now() - lastJump > JUMP_GAP) {
        lastJump = Date.now()
        // A little ahead: the jump itself takes a moment to sound.
        asRoom(() => player.seek(target + 0.12))
      }
      nudgeRate(1)
      room.sync = 'catching'
      return
    }
    nudgeRate(fix.rate)
    room.sync = fix.rate === 1 ? 'synced' : 'catching'
  } else {
    nudgeRate(1)
    if (player.isPlaying.value) asRoom(() => player.pause())
    if (Math.abs(state.pos - here) > 0.5 && Date.now() - lastJump > JUMP_GAP) {
      lastJump = Date.now()
      asRoom(() => player.seek(state.pos))
    }
    room.sync = 'synced'
  }
}

// The songs after this one are the host's, kept so as the host changes
// them (a suggestion taken, a song added): at the end of this song the
// next one is the host's next, loaded ahead, with no gap.
function syncQueue(state) {
  if (state.rev === queueRev) return
  queueRev = state.rev
  const at = currentIndex.value
  if (at < 0) return
  const want = state.queue || []
  const have = playlist.value.slice(at + 1)
  if (have.length === want.length && have.every((track, i) => sameSong(track, want[i]))) return
  playlist.value = [...playlist.value.slice(0, at + 1), ...want.map((q) => songToTrack(songOf(q)))]
}

// A guest plays the host's order: its own shuffle and repeat wait until it
// leaves (not saved, so a restart in between keeps them as they were).
function setAsideOrder() {
  if (ownOrder) return
  ownOrder = { shuffle: shuffle.value, repeat: repeatMode.value }
  shuffle.value = false
  repeatMode.value = 'off'
}

function restoreOrder() {
  if (!ownOrder) return
  const { shuffle: was, repeat } = ownOrder
  ownOrder = null
  if (was) setShuffle(true)
  setRepeat(repeat)
}

/** "Catch up": a guest that paused for itself goes back to the room. */
export function catchUp() {
  room.following = true
  lastJump = 0
  follow()
}

// What a guest presses, answered by the room. True: the room has answered.
function hook(kind, detail) {
  if (room.status !== 'in' && room.status !== 'lost') return false
  if (room.role === 'host') {
    // A host's own moves go ahead and are passed on.
    if (kind === 'seek' || kind === 'play' || kind === 'pause') setTimeout(tell, 60)
    return false
  }
  if (room.status === 'in' && allowed('control') && can('commands')) {
    // Allowed to control the room's music: the move is the room's, carried
    // out by the admin's device and followed here.
    if (kind === 'pause' || kind === 'play') return command(kind)
    if (kind === 'seek' && detail && Number.isFinite(detail.seconds)) return command('seek', { pos: detail.seconds })
    if (kind === 'playAt' && detail && detail.byHand) {
      const step = detail.index - currentIndex.value
      if (step === 1 || step === -1) return command(step === 1 ? 'next' : 'prev')
    }
  }
  switch (kind) {
    case 'pause':
      room.following = false
      return false
    case 'play':
      catchUp()
      return true
    case 'enqueue': {
      const first = detail && detail.tracks && detail.tracks[0]
      if (first && allowed('queue') && can('commands')) {
        const track = roomTrack(first)
        if (track) command('queue', { track })
      } else if (first) suggest(first)
      return true
    }
    case 'playAt':
      // The player moving on by itself at a song's end: the queue is the
      // host's, so the song after is the one the host plays next, already
      // loaded, with no silence between. (A phone in a pocket that goes
      // silent is put to sleep by Android, and wakes only when opened.)
      if (detail && !detail.byHand) return false
      toast(t('rooms.hostChooses'), { icon: 'ph:users-three', key: 'room-host-chooses' })
      return true
    case 'radio':
      // Out of songs here: the host's next word says what comes.
      if (detail && !detail.auto) toast(t('rooms.hostChooses'), { icon: 'ph:users-three', key: 'room-host-chooses' })
      return true
    case 'setPlaylist':
    case 'seek':
      toast(t('rooms.hostChooses'), { icon: 'ph:users-three', key: 'room-host-chooses' })
      return true
  }
  return false
}

// --- What members may do (a relay from 5.0) ---------------------------------------------

/** Ask the admin's device to do *what* for the room ('play', 'pause',
 *  'next', 'prev', 'seek' with pos, 'queue' with track). */
function command(what, extra = {}) {
  if (!send({ t: 'cmd', do: what, ...extra })) return false
  if (what === 'queue') toast(t('rooms.queuedForRoom'), { icon: 'ph:queue', tone: 'success', key: 'room-queued' })
  return true
}

// The admin's device carries out what a member allowed to asked for, and
// says the room's new state as for its own moves.
function runCommand(msg) {
  switch (msg.do) {
    case 'play':
      asRoom(() => player.play())
      break
    case 'pause':
      asRoom(() => player.pause())
      break
    case 'next':
      asRoom(() => player.next())
      break
    case 'prev':
      asRoom(() => player.prev())
      break
    case 'seek':
      if (Number.isFinite(msg.pos)) asRoom(() => player.seek(msg.pos))
      break
    case 'queue': {
      const track = heardTrack(msg.track)
      if (track) asRoom(() => player.enqueueNext(songOf(track)))
      break
    }
    default:
      return
  }
  line('did', { name: String(msg.name || ''), did: msg.do })
  setTimeout(tell, 60)
}

/** The admin sets what members may do: { control, queue, chat, media,
 *  invite } as 'everyone' | 'co' | 'admin'. */
export function setPerms(perms) {
  if (room.role !== 'host' || !can('roles')) return false
  return send({ t: 'perms', perms })
}

/** The admin makes *id* a co-admin (role 'co') or a member again. */
export function setRole(id, role) {
  if (room.role !== 'host' || !can('roles')) return false
  return send({ t: 'role', id, role })
}

function heardIdle(msg) {
  if (msg.stage === 'remind') {
    room.idle = { stage: 'remind', ends: localTime(Number(msg.ends) || 0, Number(msg.now) || 0) }
    line('idleRemind')
  } else if (msg.stage === 'ended') {
    room.idle = { stage: 'ended', ends: 0 }
    room.now = null
    lastState = null
    lastHeard = null
    if (room.role === 'guest') asRoom(() => player.pause())
    line('idleEnded')
  }
}

export function suggest(item) {
  if (room.role !== 'guest' || room.status !== 'in') return false
  const track = item && item.title !== undefined && item.id !== undefined
    ? item
    : roomTrack(item && item.url ? item : songToTrack(item))
  if (!track || (!track.id && !track.title)) return false
  return send({ t: 'suggest', track })
}

export function react(emoji) {
  // The relay passes on one in a moment and says nothing of the rest: said
  // here instead of a press that does nothing.
  const stamp = Date.now()
  if (stamp - lastReact < REACT_GAP) {
    toast(t('rooms.slowerPlease'), { icon: 'ph:hourglass-medium', key: 'room-slow' })
    return false
  }
  lastReact = stamp
  return send({ t: 'react', e: emoji })
}

// --- Talking ------------------------------------------------------------------------
// Passed on by the relay to whoever is in the room at that moment, and kept
// by nobody: here, only while in the room.

export const MAX_SAY = 300
// What a long chat keeps on this device while in the room, drawn only as it is
// scrolled to (RoomChat.vue). Past this the oldest go, and the chat says so.
const CHAT_KEEP = 1000
const BUBBLE_MS = 5000
const MENTION_BUBBLE_MS = 8000
// Typing: said again this often while it goes on, stopped after this long
// without a key, and shown for this long after the last word of it.
const TYPING_AGAIN = 3000
const TYPING_IDLE = 4000
const TYPING_SHOWN = 6500
let chatInView = false
let panelShown = false
// The relay's time (ms) of the newest message heard: coming back after the
// line dropped, what was said after it is given (history).
let lastSaidAt = 0
// Messages waiting their turn: the relay takes a few at once, then one at a
// time, and says how long to wait (too-fast) rather than lose one. Kept
// across a dropped line and sent once back in the room.
const outbox = []
let unechoed = [] // sent, not yet heard back from the relay
let held = 0 // refused ones put back at the front, in their order
let drainTimer = 0
const SAY_GAP = 850
const REACT_GAP = 750
const RENEW_GAP = 5000
const HOST_BACK_WAIT = 45_000
let lastReact = 0
let lastRenew = 0
// When the relay first said it does not know the room, coming back.
let refusedSince = 0
// Coming back after a restart: the relay's time to ask from (when this device
// came in), and of the newest message it had seen (drawn again quietly); then,
// for the missed messages that follow the welcome, up to when they are quiet.
let askFrom = 0
let seenUntil = 0
let quietUntil = 0
// What the missed messages were asked from: one older than that this device
// never had is an edit of something said before it came, and not shown.
let askedSince = 0
// A name changed while the line was down, said again once back.
let renamedAway = false
// Every code this room has had while this device was in it: a notification
// from before the admin made a new one still answers this room.
const codesHad = new Set()
// Each message's own mark (`ref`): the relay gives it back with the message,
// and answers a message sent again with that it has it already. 'c' for the
// chat; a notification's reply has its own (android ReplyQueue: 'r').
let sayKey = 0

/** Whether *said* (heard from the relay) is *sent* (from here): by its mark
 *  when the relay gave it back, else by what it says. */
function sameSaid(sent, said) {
  if (sent.ref && said.ref) return sent.ref === said.ref
  if (sent.sticker) return said.sticker === sent.sticker && (said.re || '') === (sent.re || '')
  return !said.sticker && String(said.text || '') === String(sent.text || '') && (said.re || '') === (sent.re || '')
}

/** The message a refusal is about, taken from those on their way: by its
 *  mark, or (a relay that gives none) the oldest. */
function takeUnechoed(ref) {
  const i = typeof ref === 'string' && ref ? unechoed.findIndex((u) => u.ref === ref) : -1
  return i >= 0 ? unechoed.splice(i, 1)[0] : unechoed.shift()
}

function sendSaid(msg) {
  if (outbox.length || drainTimer) {
    outbox.push(msg)
    room.holding = outbox.length
    return true
  }
  if (!send(msg)) return false
  unechoed.push(msg)
  return true
}

function drain() {
  drainTimer = 0
  held = 0
  if (!outbox.length || room.status !== 'in') return
  const msg = outbox.shift()
  if (!send(msg)) {
    outbox.unshift(msg)
    return
  }
  unechoed.push(msg)
  room.holding = outbox.length
  if (outbox.length) drainTimer = setTimeout(drain, SAY_GAP)
}
let bubbleKey = 0
let lineKey = 0
// Each thing in the chat, in order for good (RoomChat.vue draws them in chunks).
let chatSeq = 0

function keepChat() {
  if (room.chat.length <= CHAT_KEEP) return
  room.chat.splice(0, room.chat.length - CHAT_KEEP)
  room.chatCut = true
}

// Where a message is, newest first: what changes is nearly always recent, and
// a long chat is long.
function saidAt(id) {
  for (let i = room.chat.length - 1; i >= 0; i -= 1) {
    const m = room.chat[i]
    if (m.kind === 'said' && m.id === id) return i
  }
  return -1
}

function saidWith(id) {
  const i = saidAt(id)
  return i < 0 ? null : room.chat[i]
}

// People coming (or going) one after another are one line: "Ana and 3
// others joined".
const MERGE_GAP = 60_000

function line(what, data = {}) {
  const now = Date.now()
  const many = what === 'join' || what === 'leave'
  const last = room.chat[room.chat.length - 1]
  if (many && last && last.kind === 'line' && last.what === what && now - last.local < MERGE_GAP) {
    last.names = [...last.names, data.name]
    last.local = now
    return
  }
  room.chat.push({ id: `l${++lineKey}`, seq: ++chatSeq, kind: 'line', what, local: now, ...data, ...(many ? { names: [data.name] } : {}) })
  keepChat()
}

function openChat() {
  openRoom('', 'chat')
}

// *quiet*: one of the missed messages, coming back (one sound for all);
// *seen*: one this device had seen before it restarted (no sound, no count).
function heardSaid(msg, quiet = false, seen = false) {
  const me = room.you || {}
  const mine = !!(me.id && msg.from === me.id)
  const mentioned = !mine && ((Array.isArray(msg.mentions) && msg.mentions.includes(me.id)) || names(msg.text, me.name))
  if (Number.isFinite(msg.at) && msg.at > lastSaidAt) {
    lastSaidAt = msg.at
    rememberSoon()
  }
  if (mine && !msg.media) {
    const i = unechoed.findIndex((u) => sameSaid(u, msg))
    if (i >= 0) replyWent(unechoed.splice(i, 1)[0].ref)
    const j = outbox.findIndex((u) => sameSaid(u, msg))
    if (quiet && j >= 0) replyWent(outbox.splice(j, 1)[0].ref) // came back in the missed ones: in already
    replyWent(msg.ref)
    room.holding = outbox.length
  }
  // The same message twice (a line replaced in the middle of it): once.
  if (!quiet && msg.id && saidAt(String(msg.id)) >= 0) return { mine, mentioned: false }
  dropTyping(msg.from)
  room.chat.push({
    id: String(msg.id || `s${Date.now()}`),
    seq: ++chatSeq,
    kind: 'said',
    from: msg.from,
    name: String(msg.name || ''),
    text: String(msg.text || ''),
    // One missed while away is shown at the time it was said, not as new.
    local: quiet && msg.at > 0 ? Math.min(Date.now(), localTime(Number(msg.at), 0) || Date.now()) : Date.now(),
    mine,
    mentioned,
    marks: {},
    re: typeof msg.re === 'string' ? msg.re : '',
    sticker: typeof msg.sticker === 'string' && !msg.unsent ? msg.sticker : '',
    media: msg.unsent ? null : mediaOf(msg.media),
    edited: !!msg.edited,
    unsent: !!msg.unsent,
  })
  keepChat()
  if (mine) {
    if (!quiet) play('sent')
    return { mine, mentioned }
  }
  if (!reading() && !msg.unsent && !seen) {
    room.unread += 1
    if (mentioned) room.mentions += 1
    room.chat[room.chat.length - 1].counted = true
  }
  if (!quiet) {
    play(mentioned ? 'mention' : 'message')
    tellAbout(msg, mentioned)
  }
  return { mine, mentioned }
}

// Back after the line dropped: what was said meanwhile, in order, and what
// changed since of what was seen. One sound and one word for all of it.
// After a restart, what this device had seen comes too, drawn again quietly.
function heardHistory(msg) {
  const items = Array.isArray(msg.items) ? msg.items.slice(-CHAT_KEEP) : []
  let last = null
  let named = false
  for (const item of items) {
    if (!item || typeof item !== 'object' || typeof item.id !== 'string') continue
    const seen = saidWith(item.id)
    if (seen) {
      // Taken back or changed while away: as if heard then (a count it had
      // goes with it).
      if (item.unsent) {
        if (!seen.unsent) heardUnsend(item)
      } else if (item.edited && typeof item.text === 'string') heardEdit(item)
      continue
    }
    // Changed, but said before what was asked for: before this device came,
    // or older than it keeps. Nothing to show.
    const at = Number(item.at) || 0
    if (askedSince && at <= askedSince) continue
    const before = at > 0 && at <= quietUntil
    const heard = heardSaid(item, true, before)
    if (!heard.mine && !item.unsent && !before) {
      last = item
      named = named || heard.mentioned
    }
  }
  quietUntil = 0
  if (last) {
    play(named ? 'mention' : 'message')
    tellAbout(last, named)
  }
}

// Somebody said something, and this person may not have seen it: a
// notification when they are not looking at Dannify, a bubble over the app
// when the room's window is shut, and for a mention a word even with the
// window open on another tab.
// A message's words, or what it carries when it has none.
function wordsOf(msg) {
  if (msg.text) return msg.text
  if (msg.sticker) return stickerLabel(msg.sticker, t)
  if (msg.media && msg.media.kind === 'image') return t('rooms.picture')
  if (msg.media) return `${t('rooms.file')}: ${String(msg.media.name || '').slice(0, 60)}`
  return ''
}

function tellAbout(msg, mentioned) {
  const seeing = looking()
  if (chatInView && seeing) return
  const opts = {
    title: mentioned ? t('rooms.mentionedYou', { name: msg.name }) : msg.name,
    text: wordsOf(msg),
    tag: mentioned ? 'room-mention' : 'room-chat',
    icon: mentioned ? 'ph:at' : 'ph:chat-circle-dots',
    onClick: openChat,
    actionLabel: t('rooms.openChat'),
    summaryTitle: t('rooms.title'),
    summary: mentioned ? null : (count) => t('rooms.manyNew', { count }),
    source: t('rooms.title'),
    hidden: { title: t(mentioned ? 'notices.hiddenMention' : 'notices.hiddenMessage') },
    steady: mentioned,
    // A phone shows the room as a conversation (MessageNotice.kt): who said
    // it, which message (a reply typed there answers it), and each one.
    conversation: {
      id: String(msg.id || ''),
      from: String(msg.name || ''),
      fromId: String(msg.from || ''),
      room: t('rooms.title'),
      // The room by the first code it had here: a new code does not start
      // another conversation on the phone, and a reply to either reaches it.
      roomId: codesHad.values().next().value || room.code,
      at: Number(msg.at) || Date.now(),
      me: (room.you && room.you.name) || '',
      // A computer's notification has a box to answer in, under this word.
      replyWord: t('rooms.reply'),
    },
  }
  if (!seeing) {
    notify(opts)
    return
  }
  if (!panelShown) {
    bubble(msg, mentioned)
    return
  }
  if (mentioned) notify(opts)
}

function bubble(msg, mentioned) {
  const key = ++bubbleKey
  room.bubbles.push({ key, name: msg.name, text: wordsOf(msg), mentioned })
  if (room.bubbles.length > 3) room.bubbles.splice(0, room.bubbles.length - 3)
  setTimeout(() => {
    const i = room.bubbles.findIndex((b) => b.key === key)
    if (i >= 0) room.bubbles.splice(i, 1)
  }, mentioned ? MENTION_BUBBLE_MS : BUBBLE_MS)
}

function heardEdit(msg) {
  const said = saidWith(msg.id)
  if (said && typeof msg.text === 'string') {
    said.text = msg.text
    said.edited = true
  }
}

function heardUnsend(msg) {
  const i = saidAt(msg.id)
  if (i < 0) return
  const was = room.chat[i]
  // Taken back before it was read: no longer waiting to be read.
  if (was.counted) {
    room.unread = Math.max(0, room.unread - 1)
    if (was.mentioned) room.mentions = Math.max(0, room.mentions - 1)
  }
  room.chat.splice(i, 1, { ...was, text: '', sticker: '', media: null, unsent: true, counted: false })
}

/** Change a message this device sent, while the window allows. */
export function editMessage(id, text) {
  const clean = cleanSay(text, MAX_SAY)
  if (!clean || !can('edit')) return false
  return send({ t: 'edit', id, text: clean })
}

/** Take back a message this device sent, while the window allows. */
export function unsendMessage(id) {
  if (!can('edit')) return false
  return send({ t: 'unsend', id })
}

// --- Pictures and files (a relay from 5.0) -----------------------------------------------

const MEDIA_ID = /^[A-Za-z0-9_-]{24}$/
const MEDIA_WINDOW = 3 // parts on their way at once
let uploading = null
let uploadKey = 0
// What each one on its way or failed is made of, to send again: in memory only.
const uploadParts = new Map()
let staleStarts = 0 // taken back before the relay answered: its answer is on its way
let abandoned = '' // cut off with the line: the relay is told once back

/** What a message says it carries, checked, with where to fetch it. */
function mediaOf(m) {
  if (!m || typeof m !== 'object' || !MEDIA_ID.test(m.id) || (m.kind !== 'image' && m.kind !== 'file') || !base) return null
  return {
    id: m.id,
    kind: m.kind,
    name: String(m.name || '').slice(0, 120),
    mime: String(m.mime || '').slice(0, 100),
    size: Number(m.size) || 0,
    w: Number(m.w) || 0,
    h: Number(m.h) || 0,
    preview: typeof m.preview === 'string' && m.preview.startsWith('data:image/') ? m.preview : '',
    alt: String(m.alt || '').slice(0, 200),
    url: `${base}/m/${m.id}`,
  }
}

/** Whether pictures and files can go to this room from here now. */
export function canSendMedia() {
  return room.status === 'in' && room.canChat && can('media') && allowed('media') && (room.chatOn || room.role === 'host')
}

/**
 * Send a picture (made smaller here first) or a file to the room; *re* is
 * the message it answers, *caption* its words and *alt* what it shows for
 * those who cannot see it (a relay from before captions: neither). Resolves
 * true once it is there. One that fails for a reason that may pass stays
 * listed with that reason, to try again (retryUpload) or put away.
 */
export async function sendMedia(file, re = '', { caption = '', alt = '' } = {}) {
  if (!file) return false
  if (!canSendMedia()) {
    toast(t('rooms.notAllowed'), { icon: 'ph:lock-simple', key: 'room-media' })
    return false
  }
  if (uploading) {
    toast(t('rooms.mediaBusy'), { icon: 'ph:hourglass-medium', key: 'room-media' })
    return false
  }
  // Taken now, before the picture is made smaller: a second one dropped
  // meanwhile waits its turn instead of crossing this one.
  uploading = { go() {}, ok() {}, fail() {}, placeholder: true }
  const most = limits.value || {}
  const image = String(file.type || '').startsWith('image/')
  let blob = file
  let mime = file.type || 'application/octet-stream'
  let w = 0
  let h = 0
  let preview = ''
  let renamed = ''
  if (image) {
    const shrunk = await shrinkImage(file, most.image_max || 1_500_000)
    if (!shrunk) {
      uploading = null
      toast(t('rooms.mediaTooBig', { most: sizeLabel(most.image_max || 1_500_000, currentLocale.value) }), { icon: 'ph:image', key: 'room-media' })
      return false
    }
    ;({ blob, mime, w, h, preview } = shrunk)
    // Made smaller, it may be another kind: named for what it is now.
    const ext = { 'image/webp': '.webp', 'image/jpeg': '.jpg', 'image/png': '.png', 'image/gif': '.gif' }[mime]
    if (ext && file.name && !file.name.toLowerCase().endsWith(ext)) renamed = file.name.replace(/\.[^.]*$/, '') + ext
  } else if (file.size > (most.file_max || 8_000_000)) {
    uploading = null
    toast(t('rooms.mediaTooBig', { most: sizeLabel(most.file_max || 8_000_000, currentLocale.value) }), { icon: 'ph:file', key: 'room-media' })
    return false
  }
  const entry = {
    local: `u${++uploadKey}`,
    kind: image ? 'image' : 'file',
    name: renamed || file.name || (image ? 'picture' : 'file'),
    mime,
    size: blob.size,
    w,
    h,
    progress: 0,
    preview: image ? URL.createObjectURL(blob) : '',
    caption: can('captions') ? cleanSay(caption, MAX_SAY) : '',
    alt: can('captions') ? cleanSay(alt, 200) : '',
    failed: '', // why it did not go (a rooms.* word), with what it takes to try again
  }
  room.uploads.push(entry)
  uploadParts.set(entry.local, { blob, preview, re })
  uploading = null
  return runUpload(entry.local)
}

async function runUpload(local) {
  const u = room.uploads.find((x) => x.local === local)
  const made = uploadParts.get(local)
  if (!u || !made) return false
  u.failed = ''
  u.progress = 0
  const { kind, mime, name, size, w, h, caption, alt } = u
  try {
    await upload(made.blob, { kind, mime, name, size, w, h, preview: made.preview, re: made.re, caption, alt }, (p) => (u.progress = p))
    dropUpload(local)
    return true
  } catch (err) {
    const code = (err && err.code) || 'failed'
    // Nothing a second try would change, or asked for: not kept.
    if (code === 'left' || code === 'cancelled' || code === 'too-big' || code === 'not-allowed' || code === 'bad-media') {
      dropUpload(local)
      if (code === 'too-big') toast(t('rooms.mediaTooBig', { most: sizeLabel(err.most || 0, currentLocale.value) }), { key: 'room-media' })
      else if (code === 'not-allowed') toast(t('rooms.notAllowed'), { icon: 'ph:lock-simple', key: 'room-media' })
      else if (code === 'bad-media') toast(t('rooms.mediaFailed'), { icon: 'ph:warning-circle', key: 'room-media' })
      return false
    }
    u.failed = code === 'full' ? 'rooms.mediaFull' : code === 'too-fast' ? 'rooms.mediaBusy' : code === 'lost' ? 'rooms.mediaLost' : 'rooms.mediaFailed'
    return false
  }
}

function dropUpload(local) {
  uploadParts.delete(local)
  const i = room.uploads.findIndex((u) => u.local === local)
  if (i < 0) return
  const { preview } = room.uploads[i]
  room.uploads.splice(i, 1)
  // Shown a moment longer by the message that takes its place.
  if (preview) setTimeout(() => URL.revokeObjectURL(preview), 60_000)
}

/** Take back a picture or a file still on its way from here. */
export function cancelUpload() {
  if (uploading) uploading.fail({ code: 'cancelled' }, true)
}

/** Send one that failed once more. */
export function retryUpload(local) {
  if (uploading) {
    toast(t('rooms.mediaBusy'), { icon: 'ph:hourglass-medium', key: 'room-media' })
    return Promise.resolve(false)
  }
  if (!canSendMedia()) {
    toast(t(room.status === 'in' ? 'rooms.notAllowed' : 'rooms.privateWait'), { icon: 'ph:lock-simple', key: 'room-media' })
    return Promise.resolve(false)
  }
  return runUpload(local)
}

/** Put away one that failed. */
export function dismissUpload(local) {
  dropUpload(local)
}

function upload(blob, about, progress) {
  return new Promise((resolve, reject) => {
    let id = ''
    let parts = []
    let next = 0
    let taken = 0
    let timer = 0
    let over = false
    const done = (err) => {
      clearTimeout(timer)
      over = true
      if (uploading === job) uploading = null
      if (err) reject(err)
      else resolve()
    }
    // A relay that stops answering: given up on, not waited on for ever.
    const quiet = () => {
      clearTimeout(timer)
      timer = setTimeout(() => job.fail({ code: 'lost' }, true), 30_000)
    }
    const pump = () => {
      while (!over && next < parts.length && next - taken < MEDIA_WINDOW) {
        if (!send({ t: 'media-part', id, n: next, data: parts[next] })) return job.fail({ code: 'lost' })
        next += 1
      }
    }
    const job = {
      async go(msg) {
        if (id || typeof msg.id !== 'string') return
        id = msg.id
        quiet()
        try {
          parts = await partsOf(blob, Number(msg.part) || 45_000)
        } catch {
          return job.fail({ code: 'failed' }, true)
        }
        if (over) return // taken back meanwhile
        pump()
      },
      ok(msg) {
        if (msg.id !== id) return
        taken = Math.max(taken, (Number(msg.n) || 0) + 1)
        progress(parts.length ? taken / parts.length : 1)
        quiet()
        if (taken >= parts.length) return done()
        pump()
      },
      fail(msg, ours = false) {
        if (ours && id) send({ t: 'media-cancel', id })
        else if (ours) staleStarts += 1 // taken back: the relay's answer is still to come
        else if (msg.code === 'lost' && id) abandoned = id
        done({ code: msg.code, most: msg.most })
      },
    }
    uploading = job
    const start = { t: 'media-start', kind: about.kind, mime: about.mime, name: about.name, size: about.size }
    if (about.w && about.h) Object.assign(start, { w: about.w, h: about.h })
    if (about.preview) start.preview = about.preview
    if (about.re && can('reply')) start.re = about.re
    if (about.caption) start.caption = about.caption
    if (about.alt) start.alt = about.alt
    if (!send(start)) return done({ code: 'lost' })
    quiet()
  })
}

/** Send a sticker ('pack/name') to the room. */
export function sendSticker(sticker, re = '') {
  if (room.status !== 'in' || !room.canChat || !can('stickers')) return false
  const msg = { t: 'say', sticker }
  if (re && can('reply')) msg.re = re
  const sent = sendSaid(msg)
  // The relay lets typing go with any message: said again at the next key.
  if (sent) typingSent = 0
  return sent
}

/** Say something to the room. False when there is nothing to say, or no
 *  room to say it to. Those named with @ are told it names them; *re* is
 *  the message it answers; *ref* its mark, for a reply that may be sent again. */
export function say(text, re = '', ref = '') {
  // As the relay will pass it on, so what comes back is known for this one.
  const clean = cleanSay(text, MAX_SAY)
  if (!clean || room.status !== 'in' || !room.canChat) return false
  if ((!room.chatOn && room.role !== 'host') || !allowed('chat')) {
    toast(t(room.chatOn || room.role === 'host' ? 'rooms.chatNotAllowed' : 'rooms.chatOffToast'), { icon: 'ph:chat-circle-slash', key: 'room-chat' })
    return false
  }
  const msg = { t: 'say', text: clean }
  if (re && can('reply')) msg.re = re
  // Its mark: given back with it, and a second sending (after a dropped line)
  // is answered as had, never shown twice.
  msg.ref = ref || `c${(++sayKey).toString(36)}${Date.now().toString(36)}`
  const mentions = mentionsIn(clean, room.members, room.you && room.you.id)
  if (mentions.length) msg.mentions = mentions
  const sent = sendSaid(msg)
  if (sent) {
    clearTimeout(typingIdle)
    typingSent = 0
  }
  return sent
}

// --- Who is typing -------------------------------------------------------------------

let typingSent = 0
let typingIdle = 0
let typingSweep = 0

/** What is in the message box now: the others are told this person is
 *  typing (now and then while it goes on), and told it stopped once it
 *  has for a few seconds, or the box is empty. */
export function typing(text) {
  if (!can('typing') || room.status !== 'in' || !room.canChat) return
  if ((!room.chatOn && room.role !== 'host') || !allowed('chat')) return
  clearTimeout(typingIdle)
  if (!String(text || '').trim()) {
    stopTyping()
    return
  }
  const now = Date.now()
  if (now - typingSent > TYPING_AGAIN) {
    typingSent = now
    send({ t: 'typing', on: true })
  }
  typingIdle = setTimeout(stopTyping, TYPING_IDLE)
}

export function stopTyping() {
  clearTimeout(typingIdle)
  if (!typingSent) return
  typingSent = 0
  send({ t: 'typing', on: false })
}

function heardTyping(msg) {
  if (room.you && msg.from === room.you.id) return
  const i = room.typing.findIndex((x) => x.id === msg.from)
  if (!msg.on) {
    if (i >= 0) room.typing.splice(i, 1)
    return
  }
  const who = room.members.find((m) => m.id === msg.from)
  const entry = { id: msg.from, name: (who && who.name) || String(msg.name || ''), until: Date.now() + TYPING_SHOWN }
  if (i >= 0) room.typing.splice(i, 1, entry)
  else room.typing.push(entry)
  if (!typingSweep) {
    typingSweep = setInterval(() => {
      const now = Date.now()
      for (let j = room.typing.length - 1; j >= 0; j -= 1) if (room.typing[j].until <= now) room.typing.splice(j, 1)
      if (!room.typing.length) {
        clearInterval(typingSweep)
        typingSweep = 0
      }
    }, 1000)
  }
}

function dropTyping(id) {
  const i = room.typing.findIndex((x) => x.id === id)
  if (i >= 0) room.typing.splice(i, 1)
}

// --- Marks on a message ------------------------------------------------------------------

export const MARKS = ['❤️', '🔥', '😂', '👍', '😮', '🙌']
const MARK_GAP = 300
let lastMark = 0

/** Put a mark on a message, or take it off again. False where the relay
 *  cannot pass marks on. */
export function mark(id, emoji) {
  if (!can('marks') || room.status !== 'in' || !room.you) return false
  if (!room.chatOn && room.role !== 'host') return false
  const m = saidWith(id)
  if (!m || !MARKS.includes(emoji)) return false
  const now = Date.now()
  if (now - lastMark < MARK_GAP) {
    toast(t('rooms.slowerPlease'), { icon: 'ph:hourglass-medium', key: 'room-slow' })
    return false
  }
  lastMark = now
  const on = !(m.marks[emoji] || []).some((p) => p.id === room.you.id)
  if (!send({ t: 'mark', id, e: emoji, on })) return false
  applyMark(m, emoji, room.you.id, room.you.name, on)
  return true
}

// Whether it changed anything (the same mark heard twice is one).
function applyMark(m, emoji, who, name, on) {
  const had = (m.marks[emoji] || []).some((p) => p.id === who)
  if (had === on) return false
  const list = (m.marks[emoji] || []).filter((p) => p.id !== who)
  if (on) list.push({ id: who, name })
  if (list.length) m.marks = { ...m.marks, [emoji]: list }
  else {
    const rest = { ...m.marks }
    delete rest[emoji]
    m.marks = rest
  }
  return true
}

function heardMark(msg) {
  const m = saidWith(msg.id)
  if (!m || typeof msg.e !== 'string' || !msg.from) return
  const on = msg.on !== false
  const changed = applyMark(m, msg.e, msg.from, String(msg.name || ''), on)
  if (changed && on && m.mine && room.you && msg.from !== room.you.id) play('reaction')
}

/** The chat is on screen at its newest (or no longer): what comes then is
 *  read, as long as the person is looking at Dannify. */
export function seeChat(on) {
  chatInView = !!on
  if (chatInView) room.bubbles.splice(0)
  markRead()
}

function reading() {
  return chatInView && looking()
}

function markRead() {
  if (reading()) {
    room.unread = 0
    room.mentions = 0
    for (const m of room.chat) if (m.counted) m.counted = false
  }
  if (privateInView && looking() && room.privates[privateInView]) room.privates[privateInView].unread = 0
}

// --- Words for one person (a relay that offers 'private') -------------------------------
// Passed by the relay to that person and back to the sender, and to nobody
// else. Kept here in memory while in the room, never on disk. A notification
// of one has no reply on it: a phone's reply goes to the whole room.

const PRIVATE_KEEP = 1000
// How long the other device has to say it has a message before this one says
// it was not delivered. Long enough for a phone in a pocket, woken every 20 s
// (Ongoing.kt). Word that comes later still counts.
const PRIVATE_WAIT = 30_000
// Word back goes at most this often, so a burst from several people cannot
// have this line closed for sending too much.
const GOT_GAP = 500
const GOT_KEEP = 40
let privateKey = 0
let privateInView = ''
let gotWaiting = []
let gotTimer = 0

function conversation(id, name) {
  if (!room.privates[id]) room.privates[id] = { id, name: String(name || ''), messages: [], unread: 0, gone: false, backBy: 0, draft: '', notice: '' }
  return room.privates[id]
}

function keepPrivate(c) {
  if (c.messages.length > PRIVATE_KEEP) c.messages.splice(0, c.messages.length - PRIVATE_KEEP)
}

/** Open a private conversation with someone in the room. False when the
 *  relay would refuse it now (privateRefusal says why). */
export function startPrivate(member) {
  if (!member || privateRefusal(member.id)) return false
  conversation(member.id, member.name)
  room.privateOpen = member.id
  return true
}

/** The private conversation on screen ('' for none): what comes in it is
 *  read, as long as the person is looking at Dannify. */
export function seePrivate(id) {
  privateInView = id || ''
  if (privateInView) room.bubbles.splice(0)
  markRead()
}

function sendPrivate(c, item) {
  item.state = 'sending'
  item.reason = ''
  if (!send({ t: 'private', to: c.id, text: item.text, ref: item.ref })) {
    item.state = 'failed'
    item.reason = 'rooms.privateNotSent'
  }
}

/** Say something to one person. False, with the words left where they are,
 *  when it cannot go now: the conversation's notice says why. */
export function sayPrivately(id, text) {
  const clean = cleanSay(text, MAX_SAY)
  const c = room.privates[id]
  if (!clean || !c) return false
  const why = privateRefusal(id)
  c.notice = why
  if (why) return false
  const ref = `p${(++privateKey).toString(36)}${Date.now().toString(36)}`
  c.messages.push({ id: ref, ref, text: clean, local: Date.now(), mine: true, state: 'sending', reason: '' })
  keepPrivate(c)
  sendPrivate(c, c.messages[c.messages.length - 1])
  return true
}

/** Send once more one that did not go. */
export function sendPrivateAgain(id, ref) {
  const c = room.privates[id]
  const item = c && c.messages.find((x) => x.ref === ref && x.state === 'failed')
  if (!item) return false
  const why = privateRefusal(id)
  c.notice = why
  if (why) return false
  sendPrivate(c, item)
  return true
}

function heardPrivate(msg) {
  const me = room.you && room.you.id
  if (!me || typeof msg.text !== 'string' || !msg.text) return
  if (msg.from === me) {
    // Back from the relay: it went. Word it arrived is the other device's to
    // give, if it is one that does.
    const c = room.privates[msg.to]
    const item = c && msg.ref && c.messages.find((x) => x.ref === msg.ref)
    if (!item) return
    item.id = String(msg.id || item.id)
    if (item.state === 'delivered') return
    item.state = 'sent'
    item.reason = ''
    play('sent')
    waitForWord(c, item)
    return
  }
  // Only ever for this device (the relay's word on it, looked at all the same).
  if (msg.to !== me || !msg.from) return
  const c = conversation(msg.from, msg.name)
  // Sent again because no word reached the sender: told again, shown once.
  const seen = msg.id && c.messages.some((x) => !x.mine && x.id === String(msg.id))
  sayGot(msg)
  if (seen) return
  c.messages.push({ id: String(msg.id || `s${Date.now()}`), ref: '', text: msg.text, local: Date.now(), mine: false, state: 'sent', reason: '' })
  keepPrivate(c)
  if (!(privateInView === c.id && looking())) c.unread += 1
  play('mention')
  tellPrivately(c, msg)
}

// This device has it: the sender is told, by way of the relay.
function sayGot(msg) {
  if (!can('receipts') || !msg.id) return
  gotWaiting.push({ t: 'private-got', to: msg.from, id: String(msg.id) })
  // Past this many, the oldest go: their senders can try again.
  if (gotWaiting.length > GOT_KEEP) gotWaiting.shift()
  if (!gotTimer) sendGot()
}

function sendGot() {
  gotTimer = 0
  const next = gotWaiting.shift()
  if (!next) return
  send(next)
  gotTimer = setTimeout(sendGot, GOT_GAP)
}

function heardGot(msg) {
  const c = room.privates[msg.from]
  const item = c && c.messages.find((x) => x.mine && x.id === String(msg.id))
  if (!item) return
  item.state = 'delivered'
  item.reason = ''
}

// Only a device that says it can give word is waited on: from one that cannot
// (5.0.0) a message stays "sent", which is all that can be known of it.
function waitForWord(c, item) {
  const them = room.members.find((m) => m.id === c.id)
  if (!can('receipts') || !them || !them.receipts) return
  const at = (item.waitingSince = Date.now())
  setTimeout(() => {
    if (item.state !== 'sent' || item.waitingSince !== at || room.privates[c.id] !== c) return
    item.state = 'failed'
    item.reason = 'rooms.privateNotDelivered'
  }, PRIVATE_WAIT)
}

function tellPrivately(c, msg) {
  const seeing = looking()
  if (privateInView === c.id && seeing) return
  const title = t('rooms.privateFrom', { name: msg.name })
  // No "conversation" here: on a phone that is the room's, whose reply goes to
  // the whole room. A plain notification, which opens this conversation.
  const opts = {
    title,
    text: msg.text,
    tag: `${PRIVATE_TAG}${c.id}`,
    icon: 'ph:lock-simple',
    onClick: () => openPrivate(c.id),
    actionLabel: t('rooms.open'),
    summaryTitle: title,
    summary: (count) => t('rooms.manyNew', { count }),
    source: t('rooms.title'),
    hidden: { title: t('notices.hiddenMessage') },
    once: msg.id ? String(msg.id) : '',
    steady: true,
  }
  if (!seeing) {
    notify(opts)
    return
  }
  if (!panelShown) {
    const key = ++bubbleKey
    room.bubbles.push({ key, name: msg.name, text: msg.text, mentioned: true, private: c.id })
    if (room.bubbles.length > 3) room.bubbles.splice(0, room.bubbles.length - 3)
    setTimeout(() => {
      const i = room.bubbles.findIndex((b) => b.key === key)
      if (i >= 0) room.bubbles.splice(i, 1)
    }, MENTION_BUBBLE_MS)
    return
  }
  notify(opts)
}

function privateRefused(msg) {
  const c = room.privates[msg.to] || Object.values(room.privates).find((x) => x.messages.some((m) => m.ref === msg.ref))
  const item = c && c.messages.find((x) => x.ref === msg.ref)
  if (msg.code === 'too-fast') {
    // Quicker than the room takes: sent in its turn, and said why it waits.
    toast(t('rooms.tooFastHold'), { icon: 'ph:hourglass-medium', key: 'room-slow' })
    if (item) {
      setTimeout(() => {
        if (item.state === 'sending' && room.privates[c.id] === c) sendPrivate(c, item)
      }, Math.max(200, (Number(msg.wait) || 0.8) * 1000))
    }
    return
  }
  if (!c) return
  if (item) {
    item.state = 'failed'
    item.reason =
      {
        'private-gone': 'rooms.privateGone',
        'private-away': 'rooms.privateAway',
        'private-old': 'rooms.privateOld',
        'chat-off': 'rooms.privateChatOff',
      }[msg.code] || 'rooms.privateNotSent'
  }
  if (msg.code === 'private-gone') c.gone = true
}

// The line went with these on their way: whether they got there cannot be
// known, and nothing is kept for those who come back, so it is said, and
// sending again is the person's to choose (never twice by itself).
function privateLineLost() {
  for (const c of Object.values(room.privates)) {
    for (const item of c.messages) {
      if (item.state === 'sending') {
        item.state = 'failed'
        item.reason = 'rooms.privateNotSent'
      }
    }
  }
}

/** The room's window is open (or no longer): no bubbles over it. */
export function seePanel(on) {
  panelShown = !!on
  room.panelOpen = panelShown
  if (panelShown) room.bubbles.splice(0)
}

/** Another name, for the room and for next time. */
export function rename(name) {
  const clean = cleanName(name)
  keepName(clean)
  if (creds) {
    creds.name = clean
    remember()
  }
  // With the line down it is said once back (the relay still has the old one).
  if (!(room.status === 'in' && send({ t: 'rename', name: clean })) && creds) renamedAway = true
}

/** The host turns the room's chat on or off. */
export function setChat(on) {
  send({ t: 'chat', on: !!on })
}

// --- Coming and going ------------------------------------------------------------

export async function start(name) {
  leaving = false
  creds = { name: cleanName(name), role: 'host' }
  intent = { t: 'create', v: V, caps: CAPS, name: creds.name }
  room.error = ''
  room.errorParams = null
  await connect()
}

export async function join(code, name) {
  leaving = false
  const clean = String(code || '').toUpperCase().replace(/[^A-Z0-9]/g, '')
  creds = { name: cleanName(name), role: 'guest', code: clean }
  intent = { t: 'join', v: V, caps: CAPS, name: creds.name, code: clean }
  room.error = ''
  room.errorParams = null
  await connect()
}

/** Back into a room after a restart (state.resumeRoom). */
export async function rejoin(saved) {
  if (room.status !== 'idle') return
  leaving = false
  creds = { ...saved }
  delete creds.at
  delete creds.since
  lastSaidAt = Number(saved.since) > 0 ? Number(saved.since) : 0
  // The chat was in memory only, and went with the restart: what the relay
  // still holds of it since this device came in is asked for, and what was
  // seen of that drawn again without a sound or a count.
  const came = Number(saved.joinedAt) || 0
  if (came > 0 && came <= lastSaidAt) {
    askFrom = came
    seenUntil = lastSaidAt
  }
  // Its earlier codes, which notifications from before the restart name.
  for (const c of Array.isArray(saved.codes) ? saved.codes : []) if (typeof c === 'string') codesHad.add(c)
  intent = comeBack()
  room.status = 'lost'
  room.lostAt = Date.now()
  await connect()
}

/** Leave: the room goes on without this device (a host hands it on). */
export function leave() {
  send({ t: 'leave' })
  finish('')
}

/** A host ends the room for everyone. */
export function end() {
  send({ t: 'end' })
  finish('')
}

function finish(word, { quiet = false, params = null } = {}) {
  leaving = true
  clearTimeout(retryTimer)
  clearTimeout(drainTimer)
  drainTimer = 0
  outbox.length = 0
  repliesHaveNoRoom()
  if (uploading) uploading.fail({ code: 'left' })
  for (const u of [...room.uploads]) dropUpload(u.local)
  staleStarts = 0
  abandoned = ''
  refusedSince = 0
  privateInView = ''
  gotWaiting = []
  clearTimeout(gotTimer)
  gotTimer = 0
  clearTimeout(privatesTimer)
  privatesTimer = 0
  removed.clear()
  unechoed = []
  lastSaidAt = 0
  askFrom = 0
  seenUntil = 0
  quietUntil = 0
  askedSince = 0
  renamedAway = false
  codesHad.clear()
  clearTimeout(pongTimer)
  pongTimer = 0
  clearInterval(pingTimer)
  clearInterval(followTimer)
  clearInterval(beatTimer)
  clearTimeout(typingIdle)
  clearInterval(typingSweep)
  typingSweep = 0
  typingSent = 0
  if (stopWatching) stopWatching()
  stopWatching = null
  setRoomHook(null)
  nudgeRate(1)
  restoreRate()
  restoreOrder()
  queueRev = -1
  known = null
  knownHost = null
  const socket = ws
  ws = null
  if (socket) {
    try {
      socket.close()
    } catch {
      // already closed
    }
  }
  creds = null
  intent = null
  lastState = null
  lastHeard = null
  loadingFor = ''
  remember()
  Object.assign(room, {
    status: 'idle',
    role: '',
    code: '',
    you: null,
    host: '',
    members: [],
    ask: false,
    knocks: [],
    suggestions: [],
    sync: 'synced',
    following: true,
    reactions: [],
    chat: [],
    chatCut: false,
    chatOn: true,
    canChat: false,
    unread: 0,
    mentions: 0,
    typing: [],
    bubbles: [],
    uploads: [],
    draft: '',
    chatAtEnd: true,
    holding: 0,
    privates: {},
    privateOpen: '',
    now: null,
    features: [],
    codeEnds: 0,
    grace: 0,
    lostAt: 0,
    error: word && quiet ? word : '',
    errorParams: word && quiet ? params : null,
  })
  if (word && !quiet) toast(t(word), { icon: 'ph:users-three' })
}

function restoreRate() {
  if (ownRate != null) {
    const back = ownRate
    ownRate = null
    asRoom(() => player.setPlaybackRate(back))
  }
}

function cleanName(name) {
  return relayName(name) || t('rooms.listener')
}

// The phone's side (android/.../PlaybackService and MessageNotice): a page
// put away is woken now and then while in a room, to keep its line to the
// relay; and a reply typed in a notification of a message is said here.
if (typeof window !== 'undefined' && window.addEventListener) {
  window.addEventListener('dannify:room-wake', wakeUp)
  // Back on screen (a phone's app in front again, a window shown): a line
  // that dropped while out of sight is tried again now, not after a backoff.
  window.addEventListener('dannify:app-resumed', wakeUp)
  // The network came back or changed: a line from before may be dead unseen.
  window.addEventListener('online', wakeUp)
  // Looking at Dannify again with the chat on screen: what came is read now.
  window.addEventListener('focus', markRead)
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState !== 'visible') return
      wakeUp()
      markRead()
    })
  }
}

// An answer typed into a phone's notification, kept there by its id until it
// is told what became of it (android/.../ReplyQueue.kt). It belongs to the room
// that notification was about: left since, it goes nowhere else, and the phone
// is told so. True when it was sent, or waits to be.
export function takeReply(detail) {
  const re = typeof detail.re === 'string' ? detail.re : ''
  const id = typeof detail.id === 'string' ? detail.id : ''
  // Already taken (handed over again when the room came back): once is enough.
  if (id && repliesTaken.has(id)) return true
  const code = room.code || (creds && creds.code) || ''
  // This room under a code it had before the admin made a new one: still it.
  if (detail.room && detail.room !== code && !codesHad.has(detail.room)) return false
  const lineDown = room.status === 'lost' || (room.status === 'in' && !(ws && ws.readyState === 1))
  if (lineDown && creds) {
    // The line dropped while put away: sent once back in (the room's
    // welcome sends what waits), and back now if it can be.
    const clean = cleanSay(detail.text, MAX_SAY)
    if (clean) {
      const msg = re && can('reply') ? { t: 'say', text: clean, re } : { t: 'say', text: clean }
      if (id) {
        msg.ref = id
        repliesTaken.add(id)
      }
      outbox.push(msg)
    }
    wakeUp()
    return !!clean
  }
  const sent = say(detail.text, re, id)
  if (sent && id) repliesTaken.add(id)
  return sent
}

/** An answer handed over by a notification (state.js hears it, engine or no
 *  engine). One that cannot go: a phone's own notification says so; a
 *  computer's answer comes back with its words, so they are not lost. */
export function heardReply(detail) {
  if (!detail || typeof detail.text !== 'string') return
  if (takeReply(detail)) return
  phone()
    .then((m) => (m.desktop.isAndroid ? m.replyNotSent(detail.id) : notifyAway({ title: t('rooms.replyNotSent'), text: detail.text, tag: 'room-chat' })))
    .catch(() => {})
}

// Which of the phone's replies this page has taken, however often it is told.
const repliesTaken = new Set()
let phoneSide = null

function phone() {
  phoneSide = phoneSide || import('/src/desktop/bridge')
  return phoneSide
}

// The chat's own marks ('c…', say) are no phone's reply: the phone is not asked.
const OWN_REF = /^c[0-9a-z]+$/

function replyWent(id) {
  if (id && !OWN_REF.test(id)) phone().then((m) => m.replySent(id)).catch(() => {})
}

function replyOver(id) {
  if (id !== undefined && !OWN_REF.test(String(id))) phone().then((m) => m.replyNotSent(id)).catch(() => {})
}

function saidAlready(id) {
  if (!id) return
  unechoed = unechoed.filter((u) => u.ref !== id)
  const i = outbox.findIndex((u) => u.ref === id)
  if (i >= 0) outbox.splice(i, 1)
  room.holding = outbox.length
  replyWent(id)
}

// In the room: whatever the phone still keeps goes now (a process killed with
// a reply on its way, or one typed with no page to take it).
function askForReplies() {
  phone()
    .then((m) => m.repliesWaiting())
    .then((list) => list.forEach(heardReply))
    .catch(() => {})
}

// No room to send to any more: the phone says so of each.
function repliesHaveNoRoom() {
  repliesTaken.clear()
  phone()
    .then((m) => m.repliesWaiting().then((list) => list.forEach((r) => m.replyNotSent(r.id))))
    .catch(() => {})
}

// A phone keeps a room going while put away (android/... "android_room": a
// notification of Android's own, and the page kept awake): told while this
// device is in a room, and when it is not any more.
let roomShown = ''
watch(
  () => (room.status === 'in' || room.status === 'lost' ? `${room.code}|${room.members.filter((m) => !m.away).length}` : ''),
  (key) => {
    if (key === roomShown) return
    roomShown = key
    import('/src/desktop/bridge')
      .then(({ desktop }) => {
        if (!desktop.isAndroid) return
        const count = room.members.filter((m) => !m.away).length
        desktop.setRoom(key ? { title: t('rooms.title'), text: t('rooms.keepingPlace', { count }) } : null)
      })
      .catch(() => {})
  }
)
