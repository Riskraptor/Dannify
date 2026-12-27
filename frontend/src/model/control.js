import { ref, watch } from 'vue'
import { createClient, onOwnerRefusal } from '/src/model/http'
import { toast } from '/src/model/toast'
import { t, currentLocale } from '/src/i18n'

// The owner's hand on Dannify (Backend/dannify/control.py), from the signed
// live file: a pause that stops everything, one set for later, parts
// switched off, and the owner's welcome when a pause is over.
//
// The server is what enforces it: it refuses every request a pause or a
// switch covers, whatever the window does. This is the window knowing at
// once and saying so: the pause's own screen (components/shell/
// PausedScreen.vue, behind the one gate in model/gate.js), a calm line when
// someone reaches for a part that is switched off, and a welcome back
// (components/shell/WelcomeBack.vue).
//
// How soon the window knows: it asks the app's own server (/api/live, a few
// bytes and no network beyond this device) every few seconds while it is on
// screen and every twenty while it is not (music can be playing from the
// tray, and a pause stops it); the moment it is back on the screen, has the
// focus again or wakes from sleep (a phone out of a pocket); the moment the
// server tells it over the live channel; and the moment any
// request is refused for a pause. A pause's end and a pause set for later
// are counted here as well, so the screen lifts and falls on time by itself.

// { id, text: { en, ... }, until?, from?, days?, clock? } while paused; 'lease'
// as the id when this copy has been offline too long.
export const paused = ref(null)
// A pause set for later: { id, text, from, until? }.
export const upcoming = ref(null)
// { downloads: { text }, ... }
export const switchedOff = ref({})
// The owner's words for after a pause: { id, text }, said only while not paused.
export const ownerWelcome = ref(null)
// A welcome to show now (WelcomeBack.vue): { key, text } with the owner's
// words, or text null for Dannify's own.
export const celebration = ref(null)
// When the app's server last answered (ms), and when it last heard from the
// owner's files itself (ms, 0 for never).
export const answeredAt = ref(0)
export const heardAt = ref(0)
// Requests refused for the pause: the pages that asked them are drawn again
// when it is over (App.vue).
export const refusals = ref(0)
// The owner's limits (control.py DEFAULT_LIMITS, set from the control site):
// how long a chat message can be edited or unsent, when paused music in a
// room is reminded and ended, how big a picture or a file sent to a room may be.
export const DEFAULT_LIMITS = Object.freeze({
  edit_window: 60,
  idle_remind: 600,
  idle_end: 1800,
  image_max: 1_500_000,
  file_max: 8_000_000,
})
export const limits = ref({ ...DEFAULT_LIMITS })

const SHOWN_EVERY = 5000
const HIDDEN_EVERY = 20000
// While the live channel to the server is open, the server says the moment
// what this shows from its live settings changed (a 'live' nudge:
// routes/updates.py _nudge_window), and that is asked for at once: the ask
// on the clock is only a safety net then, and comes this much less often.
// Paused, it keeps its quick pace (the paused screen says how long ago the
// owner's files were checked).
const CALM_SHOWN_EVERY = 30000
const CALM_HIDDEN_EVERY = 60000
let channelOpen = false
// A look at the owner's files themselves (refresh=1): at most this often.
const REFRESH_GAP = 15000
// Asleep this long (timers stopped) means it was put away.
const SLEPT = 9000
// A late refusal this soon after a pause ended is a request sent before it
// did: asked again, not believed.
const AFTERGLOW = 15000
const MARK_KEY = 'dannify-paused'
const SEEN_KEY = 'dannify-welcomed'
const SOON_KEY = 'dannify-pause-soon'
// A pause set for later is said once, this long before it starts.
const SOON_AHEAD = 12 * 3600 * 1000

let skew = 0
/** This moment by the server's clock (ms): the owner's times are its times. */
export function serverNow() {
  return Date.now() + skew
}

function read(key, fallback) {
  try {
    const raw = localStorage.getItem(key)
    return raw == null ? fallback : JSON.parse(raw)
  } catch {
    return fallback
  }
}

function write(key, value) {
  try {
    if (value == null) localStorage.removeItem(key)
    else localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // Blocked storage: said again some time, which is harmless.
  }
}

function seconds(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

/** Whether a pause from the server is still on by the clock: its end may have
 *  come since the answer left. */
function stillOn(pause) {
  if (!pause || typeof pause !== 'object') return false
  const until = seconds(pause.until)
  return until == null || serverNow() < until * 1000
}

// --- The pause starting and ending -------------------------------------------

let endedAt = 0
let endedId = ''

function setPaused(next) {
  const was = paused.value
  paused.value = next
  if (next && !was) began(next)
  else if (was && !next) ended(was)
  armClock()
}

function began(pause) {
  const mark = read(MARK_KEY, null)
  // Kept while it lasts: "paused since", and a welcome after a restart that
  // happened during it.
  if (!mark || mark.id !== pause.id) write(MARK_KEY, { id: pause.id, since: Date.now(), until: seconds(pause.until) })
  // Music playing from the tray stops: the system says why.
  tellAway({ title: t('ownerPause.noticeTitle'), text: ownerWords(pause.text) || t('ownerPause.noticeText'), tag: 'owner-pause' })
}

// Asked for when needed: the app's notifications come with the whole bridge.
function tellAway(opts) {
  import('/src/model/notify').then((m) => m.notifyAway(opts)).catch(() => {})
}

function pauseKey(pause, mark) {
  const id = (pause && pause.id) || (mark && mark.id) || 'paused'
  const when = seconds(pause && pause.until) || seconds(pause && pause.from) || (mark && (mark.until || mark.since)) || ''
  return `pause:${id}:${when}`
}

function ended(was) {
  const mark = read(MARK_KEY, null)
  write(MARK_KEY, null)
  endedAt = Date.now()
  endedId = was.id
  tellAway({ title: t('welcomeBack.title'), text: t('welcomeBack.line'), tag: 'owner-pause' })
  // The owner's own words, if they sent any with the end: asked for first,
  // but not waited on for long.
  const key = pauseKey(was, mark)
  Promise.race([askLive(), new Promise((resolve) => setTimeout(resolve, 1500))]).finally(() => celebrate(key))
}

/** When this pause began (ms), as far as this window knows. */
export function pausedSince() {
  const p = paused.value
  if (!p) return 0
  const from = seconds(p.from)
  if (from) return from * 1000 - skew
  const mark = read(MARK_KEY, null)
  return mark && mark.id === p.id ? Number(mark.since) || 0 : 0
}

/**
 * Show the welcome back, once: once per owner's welcome id, else once per
 * pause that ended. Whether one is to be shown.
 */
export function celebrate(key = '') {
  // Not while paused, nor before a pause set for later: the owner's words
  // are for after it.
  if (paused.value || (!key && upcoming.value)) return false
  const seen = read(SEEN_KEY, [])
  const list = Array.isArray(seen) ? seen : []
  const note = ownerWelcome.value
  const noteKey = note && note.id ? `welcome:${note.id}` : ''
  const remember = () =>
    write(SEEN_KEY, [...list, noteKey, key].filter(Boolean).filter((k, i, all) => all.indexOf(k) === i).slice(-30))
  // One welcome at a time: the one up already stands for this end too, and
  // takes the owner's words if they came after it.
  if (celebration.value) {
    if (noteKey && !list.includes(noteKey) && !celebration.value.text) {
      celebration.value = { ...celebration.value, key: noteKey, text: note.text || null }
    }
    remember()
    return false
  }
  let show = null
  if (noteKey && !list.includes(noteKey)) show = { key: noteKey, text: note.text || null }
  else if (key && !list.includes(key)) show = { key, text: null }
  if (!show) return false
  remember()
  celebration.value = show
  return true
}

export function dismissCelebration() {
  celebration.value = null
}

// --- The clock: an end, and a start set for later, on time ---------------------

let clock = 0
function armClock() {
  if (typeof setTimeout !== 'function') return
  clearTimeout(clock)
  const p = paused.value
  const soon = upcoming.value
  let at = 0
  if (p && seconds(p.until)) at = p.until * 1000
  else if (!p && soon && seconds(soon.from)) at = soon.from * 1000
  if (!at) return
  // Never trusted to the minute: timers drift and sleep, so it looks again.
  clock = setTimeout(tick, Math.min(60000, Math.max(250, at - serverNow() + 50)))
}

/** The pause's end or a later pause's start, when its time has come. */
export function tick() {
  const p = paused.value
  if (p && !stillOn(p)) {
    setPaused(null)
    return
  }
  const soon = upcoming.value
  if (!p && soon && seconds(soon.from) && serverNow() >= soon.from * 1000) {
    upcoming.value = null
    const pause = { id: soon.id, text: soon.text || {}, from: soon.from }
    if (seconds(soon.until)) pause.until = soon.until
    setPaused(stillOn(pause) ? pause : null)
    askLive()
    return
  }
  armClock()
}

// --- What the server says ---------------------------------------------------

export function applyControl(data) {
  const d = data && typeof data === 'object' ? data : {}
  const now = seconds(d.now)
  if (now) skew = now * 1000 - Date.now()
  const heard = seconds(d.heard)
  if (heard) heardAt.value = heard * 1000 - skew
  switchedOff.value = (d.off && typeof d.off === 'object' && d.off) || {}
  if (d.limits && typeof d.limits === 'object') {
    const next = { ...DEFAULT_LIMITS }
    for (const name of Object.keys(next)) {
      const value = d.limits[name]
      if (typeof value === 'number' && Number.isFinite(value) && value > 0) next[name] = value
    }
    limits.value = next
  }
  upcoming.value = d.upcoming && seconds(d.upcoming.from) ? d.upcoming : null
  ownerWelcome.value = d.welcome && d.welcome.id ? d.welcome : null
  setPaused(stillOn(d.pause) ? d.pause : null)
  if (!paused.value) {
    // The owner's welcome, or a pause that ended while Dannify was closed.
    const mark = read(MARK_KEY, null)
    if (mark) {
      write(MARK_KEY, null)
      celebrate(pauseKey(null, mark))
    } else if (ownerWelcome.value) {
      celebrate()
    }
    saySoon(upcoming.value)
  }
}

function saySoon(soon) {
  if (!soon || serverNow() < soon.from * 1000 - SOON_AHEAD) return
  const key = `${soon.id}:${soon.from}`
  if (read(SOON_KEY, '') === key) return
  write(SOON_KEY, key)
  const time = clockTime(soon.from)
  const line = seconds(soon.until)
    ? t('ownerPause.soonUntil', { time, end: clockTime(soon.until) })
    : t('ownerPause.soon', { time })
  const extra = ownerWords(soon.text)
  toast(extra ? `${line} ${extra}` : line, { icon: 'ph:clock-countdown', key: 'pause-soon', timeout: 12000 })
}

export function isOff(feature) {
  return !!switchedOff.value[feature]
}

/** The owner's words, in this language when they wrote it in it. */
export function ownerWords(texts) {
  if (!texts || typeof texts !== 'object') return ''
  const lang = String(currentLocale.value || 'en').split('-')[0]
  return texts[lang] || texts.en || Object.values(texts)[0] || ''
}

// --- Saying a time ---------------------------------------------------------------

// Dannify's language, in this device's own way of it where they agree: en
// on a device set to en-GB says 18:30, not 6:30 PM.
function lang() {
  const app = String(currentLocale.value || 'en')
  try {
    const device = (navigator.languages && navigator.languages[0]) || navigator.language || ''
    if (device && device.toLowerCase().split('-')[0] === app.toLowerCase().split('-')[0]) return device
  } catch {
    // no navigator: Dannify's own
  }
  return app
}

function sameDay(a, b) {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
}

/** A time the owner gave (seconds), as this device says it: "18:30" today,
 *  else with its day. */
export function clockTime(at, { withDay = true } = {}) {
  const when = new Date(at * 1000 - skew)
  try {
    const time = new Intl.DateTimeFormat(lang(), { hour: 'numeric', minute: '2-digit' }).format(when)
    if (!withDay || sameDay(when, new Date())) return time
    return `${dayName(at)} ${time}`
  } catch {
    return when.toTimeString().slice(0, 5)
  }
}

/** The day of a time the owner gave: its weekday within the week, else its date. */
export function dayName(at) {
  const when = new Date(at * 1000 - skew)
  const days = (when - Date.now()) / 86400000
  try {
    return new Intl.DateTimeFormat(lang(), days < 6.5 ? { weekday: 'long' } : { month: 'short', day: 'numeric' }).format(when)
  } catch {
    return when.toDateString()
  }
}

/** "Back at 18:30", or "Back Tuesday at 18:30". */
export function backAt(until) {
  const when = new Date(until * 1000 - skew)
  const time = clockTime(until, { withDay: false })
  return sameDay(when, new Date()) ? t('ownerPause.backAt', { time }) : t('ownerPause.backOn', { day: dayName(until), time })
}

/** How long is left, said short, in the person's language: "1 hr 12 min",
 *  "4 min 5 sec", "35 sec". */
export function timeLeft(totalSeconds) {
  const s = Math.max(0, Math.round(totalSeconds))
  const h = Math.floor(s / 3600)
  const m = Math.floor(s / 60) % 60
  const sec = s % 60
  const unit = (value, name) => {
    try {
      return new Intl.NumberFormat(lang(), { style: 'unit', unit: name, unitDisplay: 'short' }).format(value)
    } catch {
      return `${value} ${name[0]}`
    }
  }
  if (h >= 24) {
    const d = Math.floor(h / 24)
    return [unit(d, 'day'), h % 24 ? unit(h % 24, 'hour') : ''].filter(Boolean).join(' ')
  }
  if (h) return [unit(h, 'hour'), m ? unit(m, 'minute') : ''].filter(Boolean).join(' ')
  if (m) return `${unit(m, 'minute')} ${unit(sec, 'second')}`
  return unit(sec, 'second')
}

// --- Asking the server -----------------------------------------------------

const http = createClient()
const listeners = new Set()

/** Every answer from /api/live, for what else reads it (model/updates.js). */
export function onLive(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function visible() {
  return typeof document === 'undefined' || document.visibilityState !== 'hidden'
}

let asking = null
let askingSince = 0
let refreshedAt = 0
let answeredOnce
const answered = new Promise((resolve) => (answeredOnce = resolve))

/** Resolves once the server has first answered (or not), or after *wait* ms. */
export function firstAnswer(wait = 500) {
  return Promise.race([answered, new Promise((resolve) => setTimeout(resolve, wait))])
}

/**
 * Ask the app's server what the owner says now; with *refresh*, have it look
 * at the owner's files themselves first. The answer, or null.
 */
export function askLive({ refresh = false } = {}) {
  // One ask at a time; one that has hung (it should time out first) is let go.
  if (asking && !refresh && Date.now() - askingSince < 15000) return asking
  askingSince = Date.now()
  const params = {}
  if (refresh) {
    params.refresh = 1
    refreshedAt = Date.now()
  }
  if (!visible()) params.away = 1
  const request = http
    .get('/api/live', { params, timeout: refresh ? 40000 : 10000 })
    .then((res) => {
      const data = res && res.data && typeof res.data === 'object' ? res.data : {}
      answeredAt.value = Date.now()
      applyControl(data)
      for (const listener of listeners) {
        try {
          listener(data)
        } catch {
          // one reader's trouble is its own
        }
      }
      return data
    })
    .catch(() => null)
    .finally(() => answeredOnce())
  if (!refresh) {
    asking = request
    request.finally(() => {
      if (asking === request) asking = null
    })
  }
  return request
}

/** "Check again": a fresh look at the owner's files. Whether it was answered. */
export const checking = ref(false)
export async function checkNow() {
  checking.value = true
  try {
    return (await askLive({ refresh: true })) !== null
  } finally {
    checking.value = false
  }
}

// Back on the screen, the focus back, awake again: asked at once, then the
// owner's files looked at too (at most every few seconds).
function wake() {
  askLive().then(() => {
    if (Date.now() - refreshedAt > REFRESH_GAP) askLive({ refresh: true })
  })
  armClock()
  schedule()
}

let timer = 0
function schedule() {
  clearTimeout(timer)
  const calm = channelOpen && !paused.value
  timer = setTimeout(
    () => askLive().finally(schedule),
    calm ? (visible() ? CALM_SHOWN_EVERY : CALM_HIDDEN_EVERY) : visible() ? SHOWN_EVERY : HIDDEN_EVERY
  )
}

let watching = false
/** Start keeping up with the owner (once; at load in a browser). */
export function watchLive() {
  if (watching || typeof window === 'undefined' || typeof document === 'undefined') return
  watching = true
  askLive()
  schedule()
  document.addEventListener('visibilitychange', () => (visible() ? wake() : schedule()))
  window.addEventListener('focus', wake)
  window.addEventListener('pageshow', wake)
  window.addEventListener('online', wake)
  // The Android app back in front (MainActivity.onResume).
  window.addEventListener('dannify:app-resumed', wake)
  // Told by the server over the live channel (model/download.js passes it on).
  window.addEventListener('dannify:control', (e) => e && e.detail && applyControl(e.detail))
  window.addEventListener('dannify:live', () => askLive())
  // Paused or not any more: the pace changes now, not after the wait set.
  watch(() => !!paused.value, () => schedule())
  // The live channel opened or closed (model/api.js): open, asked at once for
  // whatever changed while it was down, then calmly; closed, quickly again.
  window.addEventListener('dannify:live-channel', (e) => {
    const open = !!(e && e.detail && e.detail.open)
    if (open === channelOpen) return
    channelOpen = open
    if (open) askLive()
    schedule()
  })
  // Timers stop while a computer sleeps and a phone is put away: a beat that
  // came late, on a window that is on screen, means it was. (Out of sight,
  // timers are slowed on purpose, and the asks go on at their own pace.)
  let beat = Date.now()
  setInterval(() => {
    const now = Date.now()
    if (now - beat > SLEPT && visible()) wake()
    beat = now
  }, 2000)
}

// --- Parts switched off -----------------------------------------------------

const told = new Map()
/** Say that `feature` is switched off (at most every few seconds). */
export function sayOff(feature, texts) {
  const now = Date.now()
  if (now - (told.get(feature) || 0) < 8000) return
  told.set(feature, now)
  const line = t('control.offToast', { what: t(`control.feature.${feature}`) })
  const extra = ownerWords(texts || (switchedOff.value[feature] || {}).text)
  toast(extra ? `${line} ${extra}` : line, { icon: 'ph:info', key: `off-${feature}`, timeout: 7000 })
}

/**
 * True, and said, when `feature` is switched off: for a button to stop
 * before it starts what the server would refuse.
 */
export function stopIfOff(feature) {
  if (!isOff(feature)) return false
  sayOff(feature)
  return true
}

onOwnerRefusal((data) => {
  if (data.detail === 'paused') {
    refusals.value += 1
    if (paused.value) return
    const pause = data.pause || { id: 'paused', text: {} }
    // Sent before the pause ended and answered after: asked again instead.
    if (Date.now() - endedAt < AFTERGLOW && pause.id === endedId) {
      askLive()
      return
    }
    setPaused(pause)
    return
  }
  const feature = String(data.feature || '')
  if (!feature) return
  switchedOff.value = { ...switchedOff.value, [feature]: { text: data.text || {} } }
  sayOff(feature, data.text)
})

export function useControl() {
  return { paused, upcoming, switchedOff, isOff, stopIfOff, ownerWords, checkNow, checking }
}

watchLive()
