import { ref } from 'vue'
import * as bridge from '/src/desktop/bridge'
import { toast } from '/src/model/toast'

// Telling someone something while they may be looking elsewhere: a
// notification of the system's own (the Android app's, the desktop app's,
// through desktop/bridge.js), or the browser's when it was allowed, and the
// app's own toast when neither can be. While Dannify is on screen and in
// front, the toast: the system's tray is for when they are not looking.
//
// Bursts are one: a second notification with the same tag within BURST is
// held, and when the burst is over the newest is shown (with `summary(n)`,
// when given, for "3 new messages"). A room that keeps talking is told less
// and less often (GAPS), unless each one matters (`steady`: a mention).
//
// The same thing is told once: a message heard again as the line comes back,
// or an update found ready twice (`once`, or a conversation's message id).
//
// What is seen from outside Dannify may be on a shared screen, so whoever
// wants can keep the words in Dannify (previewsOn): a notification with
// `hidden` then says that instead.

const BURST = 4000
const GAPS = [BURST, 15000, 30000]
// Quiet for this long, and the room is back to telling at once.
const QUIET = 2 * 60 * 1000
const recent = new Map() // tag -> { at, held, timer, last, told }
const told = new Set()
const TOLD_KEEP = 200

const PREVIEWS_KEY = 'dn.notifyPreviews'
function readPreviews() {
  try {
    return localStorage.getItem(PREVIEWS_KEY) !== '0'
  } catch {
    return true
  }
}

/** Whether a notification may say what was written, and who wrote it. */
export const previewsOn = ref(readPreviews())

export function setPreviews(on) {
  previewsOn.value = !!on
  try {
    localStorage.setItem(PREVIEWS_KEY, on ? '1' : '0')
  } catch {
    // kept for this time only
  }
}

/**
 * Where a notification clicked opens, for those not about a room (those are
 * model/room/state.js's): an update, the update's own screen, and no more
 * than that; a device, the devices'. Null for any other.
 */
export function pageFor(tag) {
  const kind = String(tag || '')
  if (kind.startsWith('update')) return { name: 'Settings', query: { pane: 'about' } }
  if (kind.startsWith('devices')) return { name: 'Settings', query: { pane: 'devices' } }
  return null
}

function alreadyTold(key) {
  if (!key) return false
  if (told.has(key)) return true
  told.add(key)
  if (told.size > TOLD_KEEP) told.delete(told.values().next().value)
  return false
}

/** Whether the owner's pause is up (model/gate.js: html[data-gate]): then
 *  nothing is told, and nothing sounds. */
export function gated() {
  try {
    return typeof document !== 'undefined' && !!document.documentElement && document.documentElement.hasAttribute('data-gate')
  } catch {
    return false
  }
}

/** Whether the person is looking at Dannify now. */
export function looking() {
  if (typeof document === 'undefined') return false
  if (document.visibilityState === 'hidden') return false
  try {
    return document.hasFocus()
  } catch {
    return true
  }
}

function webNotify({ title, text, tag, onClick }) {
  try {
    if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return false
    const n = new Notification(title, { body: text, tag, silent: true })
    n.onclick = () => {
      try {
        window.focus()
      } catch {
        // not ours to bring forward
      }
      n.close()
      if (onClick) onClick()
    }
    return true
  } catch {
    return false
  }
}

// What is said outside Dannify: the words kept in when asked (a phone's
// conversation carries them, so it is not one then), and where it comes from,
// which a phone's conversation says itself.
function outward({ title, text, hidden, source, conversation }) {
  if (hidden && !previewsOn.value) return { title: hidden.title, text: hidden.text || '', conversation: null }
  const own = conversation && bridge.isAndroid
  return { title: source && !own ? `${title} \u00b7 ${source}` : title, text, conversation }
}

async function deliver(opts) {
  const { title, text, tag, onClick, icon } = opts
  // The pause came up while a burst was held.
  if (gated()) return 'gated'
  if (!looking()) {
    const out = outward(opts)
    try {
      const shown = typeof bridge.appNotify === 'function' && (await bridge.appNotify({ title: out.title, text: out.text, tag, ...(out.conversation || {}) }))
      if (shown === true) return 'app'
    } catch {
      // the app could not: the next way
    }
    if (webNotify({ title: out.title, text: out.text, tag, onClick })) return 'web'
  }
  toast(text ? `${title}: ${text}` : title, {
    icon: icon || 'ph:chat-circle-dots',
    key: tag,
    ...(onClick && opts.actionLabel ? { action: { label: opts.actionLabel, run: onClick } } : {}),
  })
  return 'toast'
}

/**
 * Tell the person: { title, text, tag, onClick, actionLabel, icon, summary,
 * summaryTitle, source, hidden: { title, text }, once, steady }.
 * *source* is where it comes from, said after the title outside Dannify;
 * *hidden* is what is said instead when the words are kept in; *once* a name
 * for it, so it is not told twice.
 * Resolves with how it was told ('app', 'web', 'toast'), 'held' when it is
 * part of a burst and will be told with the rest, or 'told' when it was.
 */
export function notify(opts) {
  if (gated()) return Promise.resolve('gated')
  if (alreadyTold(opts.once || (opts.conversation && opts.conversation.id))) return Promise.resolve('told')
  // A phone's conversation stacks each message itself: none held back.
  if (opts.conversation && bridge.isAndroid && previewsOn.value) return deliver({ ...opts, tag: opts.tag || 'dannify' })
  const tag = opts.tag || 'dannify'
  const now = Date.now()
  const r = recent.get(tag)
  const gap = !r || opts.steady ? BURST : GAPS[Math.min(r.told, GAPS.length - 1)]
  if (r && now - r.at < gap) {
    r.held += 1
    r.last = opts
    if (!r.timer) r.timer = setTimeout(() => flush(tag), gap - (now - r.at))
    return Promise.resolve('held')
  }
  const again = r && !opts.steady && now - r.at < QUIET ? r.told + 1 : 0
  recent.set(tag, { at: now, held: 0, timer: 0, last: null, told: again })
  if (recent.size > 50) recent.delete(recent.keys().next().value)
  return deliver({ ...opts, tag })
}

function flush(tag) {
  const r = recent.get(tag)
  if (!r) return
  r.timer = 0
  if (!r.held || !r.last) return
  const opts = r.last
  const n = r.held
  r.held = 0
  r.last = null
  r.at = Date.now()
  r.told += 1
  deliver({
    ...opts,
    tag,
    title: (opts.summary && opts.summaryTitle) || opts.title,
    text: opts.summary ? opts.summary(n + 1) : opts.text,
  })
}

/**
 * The owner's pause beginning or ending, said while Dannify is out of sight
 * (in the tray, behind other windows): the one thing told while paused,
 * since it is the pause itself. Resolves with how ('app', 'web'), 'looking'
 * when the window shows it already, or 'none'.
 */
export async function notifyAway({ title, text, tag, once }) {
  if (looking()) return 'looking'
  // A phone's media notification says it already, natively (OwnerHold.kt);
  // and its updates have a notification of their own (UpdateNotice.kt).
  if (bridge.isAndroid) return 'phone'
  if (alreadyTold(once)) return 'told'
  try {
    if (typeof bridge.appNotify === 'function' && (await bridge.appNotify({ title, text, tag })) === true) return 'app'
  } catch {
    // the app could not: the browser's own
  }
  return webNotify({ title, text, tag }) ? 'web' : 'none'
}

/** Whether the browser's notifications could be asked for (a browser, not
 *  either app, where they are not yet allowed or refused). */
export function canAskWeb() {
  return !bridge.isApp && typeof Notification !== 'undefined' && Notification.permission === 'default'
}

/** Ask the browser for its notifications (from a press). */
export async function askWeb() {
  try {
    if (typeof Notification === 'undefined') return false
    return (await Notification.requestPermission()) === 'granted'
  } catch {
    return false
  }
}

/** For tests: forget the bursts. */
export function resetNotify() {
  for (const r of recent.values()) clearTimeout(r.timer)
  recent.clear()
  told.clear()
}
