import { reactive, computed } from 'vue'
import { findCode, linkIn } from './code'

// A listening room, as the rest of the app sees it: whether one is joined,
// who is in it, how in step this device is. Small on purpose: the engine
// that talks to the relay (./engine.js) is fetched only when a room is
// opened, joined or come back to.

// What members may do unless the admin says otherwise, as the relay has it:
// 'everyone', 'co' (co-admins and the admin) or 'admin'.
export const DEFAULT_PERMS = { control: 'co', queue: 'everyone', chat: 'everyone', media: 'everyone', invite: 'everyone' }

export const room = reactive({
  // 'idle' | 'waking' | 'connecting' | 'waiting' | 'in' | 'lost'
  status: 'idle',
  role: '', // 'host' | 'guest'
  code: '',
  you: null, // { id, name }
  host: '',
  members: [], // { id, name, host, away }
  ask: false,
  knocks: [], // { id, name }  (host)
  suggestions: [], // { id, from: { name }, track }  (host)
  // 'synced' | 'catching' | 'loading' | 'paused' | 'waiting' | 'missing'
  sync: 'synced',
  following: true,
  reactions: [], // { key, e, name }
  // What people in the room say, and who came and went: kept on this device
  // while it is in the room, and nowhere else (the relay keeps nothing).
  // Gone on leaving.
  //   { id, seq, kind: 'said', from, name, text, local, mine, mentioned, marks: { emoji: [ids] } }
  //   { id, seq, kind: 'line', what: 'join' | 'leave' | 'rename' | 'host' | 'code' | 'chatOff' | 'chatOn', name, to, local }
  chat: [],
  chatCut: false, // a long chat has let its oldest go
  canChat: false, // the relay passes messages on (one from before the chat does not)
  chatOn: true, // the host can turn it off
  unread: 0, // said while the chat was not in view
  mentions: 0, // of those, the ones that name you
  typing: [], // { id, name, until }: typing now, as the others' devices say
  bubbles: [], // the newest said, shown over the app for a few seconds
  draft: '', // what is being written to the room: kept while the line is down or the tab changes
  chatAtEnd: true, // the chat shows its newest (what comes while reading older ones is unread)
  holding: 0, // messages waiting their turn because they came quicker than the room takes
  // Words for one person (a relay that offers 'private'), by who with:
  //   { id, name, messages: [{ id, ref, text, local, mine, state: 'sending' | 'sent' | 'delivered' | 'failed', reason }],
  //     unread, gone, backBy (the relay restarted: when to stop expecting them back), draft, notice }
  // Kept on this device while in the room, in memory only, never written to
  // disk: gone when the room ends for this device.
  privates: {},
  privateOpen: '', // whose private conversation the chat tab shows
  // What the room plays and what comes next, as the host says it.
  now: null, // { track, queue, playing }
  // What the relay can do ('typing', 'marks', 'mentions', 'renew',
  // 'expiry'): nothing, for one from before them.
  features: [],
  codeEnds: 0, // when the code stops letting new people in (this device's clock), 0 unknown
  grace: 0, // seconds a dropped connection keeps its place
  lostAt: 0, // when the connection went (Date.now())
  error: '', // a rooms.* word key
  errorParams: null,
  // The tab the room's window opens on next ('chat' from a message).
  openTab: '',
  // When a message's notification was pressed: the chat's box, ready to type
  // in (RoomChat.vue).
  composeAsked: 0,
  // Whether the room's window is open (a restart comes back to it).
  panelOpen: false,
  // Pictures and files on their way from here: { local, kind, name, size,
  // progress (0-1), preview (a local picture) }.
  uploads: [],
  // What members may do, as the admin set it (a relay from 5.0, 'roles').
  perms: { ...DEFAULT_PERMS },
  // Music paused too long: { stage: 'remind' | 'ended', ends } (this
  // device's clock), or null.
  idle: null,
})

export const inRoom = computed(() => room.status === 'in' || room.status === 'lost' || room.status === 'waiting')
export const hostName = computed(() => (room.members.find((m) => m.host) || {}).name || '')
export const listening = computed(() => room.members.filter((m) => !m.away).length)
// For a badge on whatever opens the room: messages not yet seen.
export const privateUnread = computed(() => Object.values(room.privates).reduce((sum, c) => sum + c.unread, 0))
export const unreadBadge = computed(() => (inRoom.value ? room.unread + privateUnread.value : 0))

/** Whether the relay this room is on can do *feature*. */
export function can(feature) {
  return room.features.includes(feature)
}

/** 'admin', 'co' or 'member': what *id* is in the room. */
export function roleOf(id) {
  const m = room.members.find((x) => x.id === id)
  if (!m) return ''
  return m.role || (m.host ? 'admin' : 'member')
}

/** Whether this device may *what* ('control', 'queue', 'chat', 'media',
 *  'invite') in the room as its admin set it. A relay from before roles:
 *  only the host controls, and guests suggest. */
export function allowed(what) {
  if (!room.you) return false
  if (room.role === 'host') return true
  if (!can('roles')) return what === 'chat' || what === 'invite'
  const level = room.perms[what] || 'everyone'
  return level === 'everyone' || (level === 'co' && roleOf(room.you.id) === 'co')
}

/** Why a private message to *id* cannot go now, as a rooms.* word; '' when it
 *  can. What the relay would refuse is not offered as if it would not be. */
export function privateRefusal(id) {
  if (!can('private') || !room.canChat) return 'rooms.privateNotHere'
  if (room.status !== 'in') return 'rooms.privateWait'
  if (!room.chatOn && room.role !== 'host') return 'rooms.privateChatOff'
  if (!allowed('chat')) return 'rooms.chatNotAllowed'
  const m = room.members.find((x) => x.id === id)
  // On their way back after the relay restarted: as if away, not gone.
  if (!m && room.privates[id] && room.privates[id].backBy > Date.now()) return 'rooms.privateAway'
  if (!m || (room.you && room.you.id === id)) return 'rooms.privateGone'
  if (!m.private) return 'rooms.privateOld'
  if (m.away) return 'rooms.privateAway'
  return ''
}

export function engine() {
  return import('./engine.js')
}

/** Open the room's page or window (App.vue hosts it); with a room's code,
 *  that room's door (an invite link); with a tab, on it ('chat'). Only
 *  words are taken: a button's `@click="openRoom"` hands it the click, and
 *  that click was once taken for the code ("[object PointerEvent]" in the
 *  boxes, which then joined room OBJECT). */
export function openRoom(code = '', tab = '') {
  const given = typeof code === 'string' ? findCode(code) : null
  if (typeof tab === 'string' && tab) room.openTab = tab
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('dannify:open-room', { detail: { code: given ? given.code : '' } }))
  }
}

/** The room's window, on the private conversation with *id* (from a
 *  notification or a bubble): the room's chat when that one is over. */
export function openPrivate(id) {
  room.privateOpen = room.privates[id] ? id : ''
  openRoom('', 'chat')
}

// A private message's notification: letters, figures and - only, all a phone
// keeps of a tag (android/.../MessageNotice.kt kindOf).
export const PRIVATE_TAG = 'room-private-'

// A room's notification pressed (the desktop app's: dannify:notification-click;
// the Android app's, through desktop/integration.js: dannify:notification-open):
// the room, on its chat for a message, on the conversation for a private one.
function notificationPressed(e) {
  const tag = String((e && e.detail && e.detail.tag) || '')
  if (tag.startsWith(PRIVATE_TAG)) openPrivate(tag.slice(PRIVATE_TAG.length))
  else if (tag === 'room-chat' || tag === 'room-mention') {
    room.composeAsked = Date.now()
    openRoom('', 'chat')
  } else if (tag === 'room-knock' || tag === 'room') openRoom()
}
if (typeof window !== 'undefined') {
  window.addEventListener('dannify:notification-click', notificationPressed)
  window.addEventListener('dannify:notification-open', notificationPressed)
  // A reply typed into a phone's notification: heard whether or not a room has
  // brought the engine in yet (one that cannot go says so).
  window.addEventListener('dannify:room-reply', (e) => {
    engine().then((m) => m.heardReply(e && e.detail)).catch(() => {})
  })
}

/** A room's code in an invite: a link (dannify://join/ABCDEF, or the
 *  website's /join page), the code alone (spaced or not), or a message with
 *  the code in it. */
export function codeFrom(text) {
  const found = findCode(text)
  return found ? found.code : ''
}

/** The room's code in an invite link, anywhere in *text*; '' without one. */
export function inviteIn(text) {
  const link = linkIn(text)
  return link ? link.code : ''
}

/** The address an invite carries: the website's door to a room, which opens
 *  the app where it is installed and offers it where it is not. With when
 *  the code stops letting new people in, so an old invite can say so. */
export function inviteLink(code, ends = 0) {
  const e = ends > 0 ? `?e=${Math.floor(ends / 1000)}` : ''
  // The website's room page (from 5.0): a preview where it is shared, the
  // app where it is installed (Android opens it straight away), downloads
  // where it is not. Older apps read the code out of it.
  return `https://dannify.kavangi.co.ke/r/${code}${e}`
}

/** A song from a menu, sent to the host (a guest's "Suggest to the room"). */
export function suggestToRoom(song) {
  return engine().then((m) => m.suggest(song))
}

/** At start: back into the room this device was in a moment ago (the app
 *  restarted, or Android let it go while in the background). The engine
 *  stamps the saved room once a minute while in it. */
export function resumeRoom() {
  let saved = null
  try {
    saved = JSON.parse(localStorage.getItem('dn.room') || 'null')
  } catch {
    saved = null
  }
  if (saved && saved.code && Date.now() - (saved.at || 0) < 15 * 60 * 1000) {
    engine().then((m) => m.rejoin(saved))
    return
  }
  // No room to go back to: replies a phone kept for one cannot go now.
  import('/src/desktop/bridge')
    .then((m) => m.repliesWaiting().then((list) => list.forEach((r) => m.replyNotSent(r.id))))
    .catch(() => {})
}
