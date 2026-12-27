import { computed, reactive, readonly, watch } from 'vue'

// ---------------------------------------------------------------------------
// Bridge to the native shell: the desktop window (Backend/desktop.py →
// pywebview js_api) or the Android app (android/app/.../WebBridge.kt), which
// answers the same calls under the same names.
//
// The same frontend is also served to plain browsers on the LAN, so every
// call here degrades to a no-op when we're not inside either.
// ---------------------------------------------------------------------------

const SHELL_KEY = 'dannify-shell'

// Which shell this page is in: 'desktop', 'android', or '' for a browser.
function detectShell() {
  try {
    const params = new URLSearchParams(window.location.search)
    const named = params.get('shell')
    if (named === 'desktop' || named === 'android') {
      sessionStorage.setItem(SHELL_KEY, named)
      // Drop the markers from the address so the router never sees them,
      // and so the session key never sits in the visible URL. The server
      // has already traded it for a cookie by now.
      params.delete('shell')
      params.delete('k')
      const qs = params.toString()
      window.history.replaceState(
        window.history.state,
        '',
        window.location.pathname + (qs ? `?${qs}` : '') + window.location.hash
      )
      return named
    }
    const kept = sessionStorage.getItem(SHELL_KEY)
    if (kept === 'desktop' || kept === 'android') return kept
  } catch {
    // storage blocked: fall through
  }
  // No window at all (a test, a worker): no app around it either.
  if (typeof window === 'undefined') return ''
  if (window.DannifyAndroid) return 'android'
  return window.pywebview ? 'desktop' : ''
}

const shell = detectShell()
export const isDesktop = shell === 'desktop'
// The Android app: a phone's screen, its own media controls, no window to
// move or tray to sit in.
export const isAndroid = shell === 'android'
// Either app, as against a browser on the network: signing in, the first
// run's welcome and the clipboard need one.
export const isApp = isDesktop || isAndroid

const PLATFORMS = ['windows', 'macos', 'linux', 'android']

/**
 * Which system this is: 'windows', 'macos' or 'linux'. The shell says for
 * certain (the `platform` in win_state); until it has, and in a plain
 * browser on the LAN, the browser's own report is the best guess. The newer report
 * (userAgentData) is asked first, the old ones after it.
 */
export function detectPlatform(nav = typeof navigator !== 'undefined' ? navigator : null) {
  if (isAndroid) return 'android'
  if (!nav) return 'windows'
  const reports = [nav.userAgentData && nav.userAgentData.platform, nav.platform, nav.userAgent]
  for (const report of reports) {
    const r = String(report || '').toLowerCase()
    if (!r) continue
    if (/mac|darwin|iphone|ipad/.test(r)) return 'macos'
    if (/win/.test(r)) return 'windows'
    if (/linux|x11|cros|bsd/.test(r)) return 'linux'
  }
  return 'windows'
}

if (isDesktop) document.documentElement.classList.add('is-desktop')
if (isAndroid) document.documentElement.classList.add('is-android')

// A television (Android TV, Google TV, Fire TV): a remote's arrows and OK,
// no touch, seen from across the room. Asked of the app before the first
// frame, so that frame is already laid out for it. ?tv=1 shows the same in a
// browser, to look at it.
function detectTv() {
  try {
    if (new URLSearchParams(window.location.search).get('tv') === '1') sessionStorage.setItem('dannify-tv', '1')
    if (sessionStorage.getItem('dannify-tv') === '1') return true
  } catch {
    // storage blocked: the app's answer decides
  }
  if (!isAndroid || !window.DannifyAndroid) return false
  try {
    return window.DannifyAndroid.call('android_is_tv', '[]') === 'true'
  } catch {
    return false
  }
}
export const isTv = detectTv()
if (isTv) document.documentElement.classList.add('is-tv')

const state = reactive({
  ready: false, // js_api reachable
  maximized: false,
  minimized: false,
  fullscreen: false,
  focused: true,
  mini: false,
  onTop: false,
  // True when Windows draws its own title bar (user preference, or the
  // custom frame couldn't be installed): we then hide our caption buttons.
  nativeFrame: false,
  nativeFramePref: false, // saved preference (applies on next launch)
  closeToTray: false,
  globalHotkeys: false,
  hotkeysTaken: [],
  autostart: { available: false, on: false },
  // Windows takes the mouse over the maximize button so it can offer the
  // snap layouts, which means the button never gets :hover. It tells us
  // instead; see bindMaxButton below.
  maxHover: false,
  platform: detectPlatform(),
})

// What the shell reports, minus a platform it has no business naming.
function applyState(patch) {
  if (!patch || typeof patch !== 'object') return
  const next = { ...patch }
  if ('platform' in next && !PLATFORMS.includes(next.platform)) delete next.platform
  Object.assign(state, next)
}

// Python pushes window-state changes through this global (evaluate_js).
window.__dannifyWindowState = applyState

// Styles that differ by system (the caption buttons, the title bar) key off
// this rather than asking the browser again.
watch(
  () => state.platform,
  (p) => {
    if (typeof document !== 'undefined') document.documentElement.dataset.platform = p
  },
  { immediate: true }
)

window.__dannifyMaxHover = (on) => {
  state.maxHover = !!on
}

let readyPromise = null
function apiReady() {
  const api = window.pywebview && window.pywebview.api
  return !!(api && typeof api.win_state === 'function')
}

export function whenReady() {
  if (isAndroid) return Promise.resolve(true)
  if (!isDesktop) return Promise.resolve(false)
  if (state.ready) return Promise.resolve(true)
  if (!readyPromise) {
    readyPromise = new Promise((resolve) => {
      const done = () => {
        if (state.ready) return
        state.ready = true
        resolve(true)
      }
      if (apiReady()) return done()
      window.addEventListener('pywebviewready', done, { once: true })
      // Belt and braces: poll in case the event fired before we listened.
      const poll = setInterval(() => {
        if (apiReady()) {
          clearInterval(poll)
          done()
        }
      }, 100)
      setTimeout(() => clearInterval(poll), 30000)
    })
  }
  return readyPromise
}

// Stop talking to the native shell while the page is going away: the window
// may already be destroyed on the other side.
let shuttingDown = false
if (isDesktop) {
  window.addEventListener('beforeunload', () => (shuttingDown = true))
  window.addEventListener('pagehide', () => (shuttingDown = true))
}

// The Android app's calls that take a while (a screen of their own, an
// install): answered later, through window.__dannifyAndroidReply.
const ANDROID_LATER = new Set([
  'account_sign_in',
  'account_clear_session',
  'app_install_update',
  'android_notify_ask',
  'android_install_allow',
  'android_mic_ask',
  'android_listen_tile',
])
const androidWaiting = new Map()
let androidCalls = 0
if (isAndroid) {
  window.__dannifyAndroidReply = (id, value) => {
    const resolve = androidWaiting.get(id)
    androidWaiting.delete(id)
    if (resolve) resolve(value)
  }
}

function callAndroid(name, args) {
  const host = window.DannifyAndroid
  if (!host) return Promise.resolve(undefined)
  const argsJson = JSON.stringify(args)
  if (ANDROID_LATER.has(name)) {
    const id = `c${++androidCalls}`
    return new Promise((resolve) => {
      androidWaiting.set(id, resolve)
      host.callAsync(id, name, argsJson)
    })
  }
  try {
    const answer = host.call(name, argsJson)
    return Promise.resolve(answer == null || answer === 'null' ? undefined : JSON.parse(answer))
  } catch (err) {
    console.warn(`[android] ${name} failed`, err)
    return Promise.resolve(undefined)
  }
}

async function call(name, ...args) {
  if (isAndroid) return callAndroid(name, args)
  if (!isDesktop || shuttingDown) return undefined
  await whenReady()
  const fn = window.pywebview && window.pywebview.api && window.pywebview.api[name]
  if (typeof fn !== 'function') return undefined
  try {
    return await fn(...args)
  } catch (err) {
    console.warn(`[desktop] ${name} failed`, err)
    return undefined
  }
}

if (isDesktop || isAndroid) {
  whenReady().then(async () => {
    applyState(await call('win_state'))
  })
  window.addEventListener('focus', () => (state.focused = true))
  window.addEventListener('blur', () => (state.focused = false))
}

// --- Window commands ------------------------------------------------------
const minimize = () => call('win_minimize')
const toggleMaximize = () => call('win_toggle_maximize')
const close = () => call('win_close')
const toggleFullscreen = () => call('win_toggle_fullscreen')
const setMini = (on) => call('win_set_mini', !!on)
// Height of the compact player, in CSS pixels: it unfolds when the
// lyrics or the queue are shown inside it.
const setMiniSize = (height) => call('win_set_mini_size', Number(height) || 0)
const setOnTop = (on) => call('win_set_on_top', !!on)
// The interface's size. A computer's window zooms itself; anywhere else (a
// phone, a browser) the page is zoomed, by the size chosen times, on a phone,
// the size of type chosen in its settings (held in: a layout made for a
// phone's width cannot take double).
let pageZoom = 1
let fontScale = 1
function zoomPage() {
  const z = Math.round(pageZoom * Math.min(Math.max(fontScale, 1), 1.2) * 100) / 100
  const root = document.documentElement
  root.style.zoom = z === 1 ? '' : String(z)
  root.style.setProperty('--zoom', String(z))
  return z
}
const setZoom = (factor) => {
  if (isDesktop) return call('win_set_zoom', Number(factor) || 1)
  pageZoom = Number(factor) || 1
  zoomPage()
  window.dispatchEvent(new Event('resize'))
  return Promise.resolve()
}

// The Android app: the system's bars the page draws under (their sizes, for
// the page to keep its controls clear of them), and the phone's type size.
function showScreen(s) {
  if (!s || typeof s !== 'object') return
  fontScale = Number(s.fontScale) || 1
  const z = zoomPage()
  const root = document.documentElement.style
  for (const side of ['top', 'right', 'bottom', 'left']) {
    // In the page's own px, which a zoom makes larger than the screen's.
    const px = parseFloat(s[side]) || 0
    root.setProperty(`--inset-${side}`, `${Math.round((px / z) * 10) / 10}px`)
  }
}
if (isAndroid) {
  window.__dannifyScreen = showScreen
  callAndroid('android_screen', []).then(showScreen)
}
/** Phones (Android 12 on): the wallpaper's Material You colours, or nothing. */
const wallpaperColours = () => (isAndroid ? callAndroid('android_wallpaper_colours', []) : Promise.resolve(undefined))
const setNativeFrame = (on) => call('win_set_native_frame', !!on)
const showSystemMenu = () => call('win_system_menu')
const setMaxButton = (rect) => call('win_set_max_button', rect || null)
const setTray = (options) => call('tray_set', options)
const setGlobalHotkeys = (on) => call('app_set_global_hotkeys', !!on)
const setAutostart = (on) => call('app_set_autostart', !!on)
const openSoundSettings = () => call('shell_open_sound_settings')
const setTrayLabels = (labels) => call('tray_labels', labels)
const quit = () => call('app_quit')
const restart = () => call('app_restart')
const installUpdate = (path) => call('app_install_update', String(path || ''))
// Hand the shell a downloaded installer to apply when the app next closes.
// Only a copy that cannot update in place uses this; an installed one gets
// its updates ready beside itself and the launcher swaps them in.
const stageUpdate = (path) => call('app_stage_update', String(path || ''))
const clearStagedUpdate = () => call('app_clear_staged_update')

// --- YouTube Music account --------------------------------------------------
// The sign-in itself happens in a real Google window opened by the shell;
// this only starts it and waits for the result.
const accountSignIn = () => call('account_sign_in')
// PayPal's checkout in a window of the app's own; resolves when it closes,
// with {opened, paid}. undefined where there is no such window.
const checkout = (url, title) => call('app_checkout', url, title)
const accountClearSession = () => call('account_clear_session')

// --- Shell integration ------------------------------------------------------
const revealInFolder = (file) => call('shell_reveal', String(file || ''))
const openLibraryFolder = () => call('shell_open_library')
const openExternal = (url) => {
  if (!isApp) {
    window.open(url, '_blank', 'noopener')
    return Promise.resolve()
  }
  return call('shell_open_external', String(url || ''))
}
const setTheme = (theme) => call('app_set_theme', theme)
// The country whose special days are kept: the splash, drawn before the
// window is, reads it.
const setRegion = (code) => call('app_set_region', String(code || ''))
const setSplashWords = (words) => call('app_set_splash_words', words)
const readClipboard = () => call('clipboard_read')
// A link shared to the Android app before the page could open it.
const takeSharedLink = () => call('android_take_link')
// A place in the app asked for from outside it: the notification (Now
// Playing), a shortcut, the widget's play ('play').
const takeRoute = () => call('android_take_route')
// Songs being saved, for the Android app's notification: {active, percent,
// text}, or null once they are all done.
const setDownloads = (state) => call('android_downloads', state)
// A phone: a listening room kept going while put away ({title, text} while
// in one, null when out), and an update's download kept going the same way.
const setRoom = (state) => call('android_room', state)
const setUpdateProgress = (state) => call('android_update_progress', state)
// A phone: a picture or a file from a room kept in its own Pictures or
// Downloads; true when it was.
const saveRoomFile = (url, name, mime) => call('android_save_file', String(url || ''), String(name || ''), String(mime || ''))
const setTaskbarProgress = (value, mode = 'normal') =>
  call('taskbar_progress', Number(value) || 0, mode)
const setPlaybackState = (payload) => call('taskbar_playback', payload)

// --- Native drag / resize ---------------------------------------------------
// We never move the window from JS. Once the pointer has travelled a couple
// of pixels we hand the gesture to Windows' own move/size loop, which gives
// Aero Snap, drag-to-restore and native resize cursors for free.
const INTERACTIVE =
  'button, a, input, textarea, select, label, [role="button"], [role="slider"], [data-no-drag]'
const THRESHOLD = 3

function trackGesture(e, onStart) {
  const sx = e.screenX
  const sy = e.screenY
  function move(ev) {
    if ((ev.buttons & 1) === 0) return stop()
    if (Math.abs(ev.screenX - sx) >= THRESHOLD || Math.abs(ev.screenY - sy) >= THRESHOLD) {
      stop()
      onStart()
    }
  }
  function stop() {
    window.removeEventListener('mousemove', move, true)
    window.removeEventListener('mouseup', stop, true)
  }
  window.addEventListener('mousemove', move, true)
  window.addEventListener('mouseup', stop, true)
}

/** Make `el` behave like a native title bar. Returns a cleanup function. */
export function bindWindowDrag(el, { systemMenu = true } = {}) {
  if (!isDesktop || !el) return () => {}
  function onDown(e) {
    if (e.button !== 0 || e.target.closest(INTERACTIVE)) return
    if (state.fullscreen) return
    if (e.detail === 2) {
      toggleMaximize()
      return
    }
    trackGesture(e, () => call('win_start_drag'))
  }
  // Right-click on empty title-bar space → the real Windows system menu.
  function onMenu(e) {
    // Only Windows has a system menu to show; elsewhere the click is ignored.
    if (!systemMenu || state.nativeFrame || state.platform !== 'windows' || e.target.closest(INTERACTIVE)) return
    e.preventDefault()
    e.stopPropagation()
    showSystemMenu()
  }
  el.addEventListener('mousedown', onDown)
  el.addEventListener('contextmenu', onMenu)
  return () => {
    el.removeEventListener('mousedown', onDown)
    el.removeEventListener('contextmenu', onMenu)
  }
}

/**
 * Tell Windows where the maximize button is, so hovering it opens the snap
 * layout flyout like every other Windows 11 window.
 *
 * The button is ours, drawn in the page, so the shell would otherwise have
 * no idea it exists. Reporting its rectangle is the whole handshake: from
 * then on Windows treats that patch as part of the frame, and the hover and
 * the click come back to us through the bridge.
 */
export function bindMaxButton(el) {
  if (!isDesktop || !el) return () => {}
  let last = ''
  let frame = 0

  const report = () => {
    frame = 0
    const box = el.getBoundingClientRect()
    if (!box.width || !box.height || state.fullscreen || state.mini || state.nativeFrame) {
      if (last !== 'none') {
        last = 'none'
        setMaxButton(null)
      }
      return
    }
    // Device pixels: devicePixelRatio already carries both the monitor's
    // scaling and whatever zoom the user picked.
    const dpr = window.devicePixelRatio || 1
    const rect = {
      left: Math.round(box.left * dpr),
      top: Math.round(box.top * dpr),
      right: Math.round(box.right * dpr),
      bottom: Math.round(box.bottom * dpr),
    }
    const key = `${rect.left},${rect.top},${rect.right},${rect.bottom}`
    if (key === last) return
    last = key
    setMaxButton(rect)
  }

  const schedule = () => {
    if (!frame) frame = requestAnimationFrame(report)
  }

  const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(schedule) : null
  if (observer) observer.observe(el)
  window.addEventListener('resize', schedule)
  const stopWatch = watch(
    () => [state.maximized, state.fullscreen, state.mini, state.nativeFrame],
    schedule
  )
  schedule()

  return () => {
    if (frame) cancelAnimationFrame(frame)
    if (observer) observer.disconnect()
    window.removeEventListener('resize', schedule)
    stopWatch()
    setMaxButton(null)
  }
}

/** Begin a native resize from one of the invisible edge handles. */
export function beginResize(e, edge) {
  if (!isDesktop || e.button !== 0) return
  e.preventDefault()
  trackGesture(e, () => call('win_start_resize', edge))
}

/** The system this runs on, as a ref: 'windows', 'macos' or 'linux'. */
export const platform = computed(() => state.platform)

/**
 * A touch felt in the hand, in the phone's own way (its haptics setting is
 * respected; no permission is asked): 'long-press', 'confirm', 'reject',
 * 'threshold', 'gesture-end', 'tick', 'tap', 'toggle-on', 'toggle-off'.
 * Nothing anywhere else.
 */
export function haptic(kind) {
  if (isAndroid) callAndroid('android_haptic', [kind])
}

/** Phones: whether the page has a step back of its own to take (a sheet,
 *  Now Playing, a page opened from another). When it has none, Android's own
 *  back gesture goes home and shows itself doing so. */
let backKnown = null
export function setCanGoBack(can) {
  if (!isAndroid || backKnown === !!can) return
  backKnown = !!can
  callAndroid('android_can_go_back', [backKnown])
}

/** Phones: a picture (a data: URL) to the share sheet. */
export function shareImage(name, dataUrl) {
  return isAndroid ? callAndroid('android_share_image', [name, dataUrl]) : Promise.resolve(false)
}

/** Phones: a line of text to the share sheet. False where there is none. */
export function shareText(body) {
  return isAndroid ? callAndroid('android_share_text', [String(body || '')]) : Promise.resolve(false)
}

/** Phones: the screen kept on while words are sung along to. */
export function keepScreenOn(on) {
  if (isAndroid) callAndroid('android_keep_screen_on', [!!on])
}

/** Phones: what is under the system's bars on a screen that is not the
 *  theme's colour ('dark' or 'light'), or '' for the theme's. */
export function barsOver(under) {
  if (isAndroid) callAndroid('android_bars_over', [under || ''])
}

/** Phones: the home screen player's shortcuts ({id, title, cover, round}). */
export function sendWidgetPicks(list) {
  if (isAndroid) callAndroid('android_widget_picks', [list])
}

/** Phones: the page has drawn itself, and the app's mark can make way. */
export function pageShown() {
  if (isAndroid) callAndroid('android_page_ready', [])
}

/** Phones: the notification that says a new version is ready, the one
 *  Dannify posts of its own (android/…/UpdateNotice.kt). */
export const updateNotice = {
  /** Its words, in the interface's language: {channel, title, text}. */
  words(words) {
    if (isAndroid) callAndroid('android_update_words', [words])
  },
  /** A version is out: notified once, and only with the app out of sight. */
  found(version) {
    if (isAndroid && version) callAndroid('android_update_found', [version])
  },
  /** 'on', 'ask', or '' off a phone. */
  state() {
    return isAndroid ? callAndroid('android_notify_state', []).then((s) => s || '') : Promise.resolve('')
  },
  /** Android's own question; true once allowed. */
  ask() {
    return isAndroid ? callAndroid('android_notify_ask', []).then((yes) => yes === true) : Promise.resolve(false)
  },
  /** Android's page for Dannify's notifications. */
  openSettings() {
    if (isAndroid) callAndroid('android_notify_settings', [])
  },
}

/**
 * A message for whoever uses Dannify, as the system shows one: a notification
 * on a phone (its own "Messages" channel; tapped, it opens Dannify where *tag*
 * says, 'room' for the listening room), the computer's own on a desktop.
 * Resolves true when it was shown; false in a browser, or with notifications
 * off.
 */
export async function appNotify({ title = '', text = '', tag = '', id, from, fromId, room, roomId, at, me } = {}) {
  const message = { title: String(title || ''), text: String(text || ''), tag: String(tag || '') }
  if (!message.title && !message.text) return false
  // A room's message on a phone: a conversation, with a reply that answers
  // it (android/.../MessageNotice.kt). Ignored elsewhere.
  if (isAndroid && id) Object.assign(message, { id: String(id), from: String(from || ''), fromId: String(fromId || ''), room: String(room || ''), roomId: String(roomId || ''), at: Number(at) || 0, me: String(me || '') })
  if (isAndroid) return (await callAndroid('android_notify_message', [message])) === true
  if (isDesktop) return (await call('app_notify', message)) === true
  return false
}

/** Phones: an answer typed into a room's notification, kept by the id it was
 *  handed over with (ReplyQueue.kt), could not go, and the notification, which
 *  showed it as sent, says so (MessageNotice.kt). */
export function replyNotSent(id = '') {
  if (isAndroid) callAndroid('android_room_reply_failed', [String(id)])
}

/** Phones: the room has this answer, and it need be kept no longer. */
export function replySent(id) {
  if (isAndroid) callAndroid('android_room_reply_sent', [String(id)])
}

/** Phones: the answers still kept, oldest first: [{ id, text, re, room, at }]. */
export function repliesWaiting() {
  return isAndroid ? callAndroid('android_room_replies', []).then((list) => (Array.isArray(list) ? list : [])) : Promise.resolve([])
}

/** Phones: whether Dannify may install its updates, which Android asks once
 *  (android/…/Installer.kt). Off a phone there is nothing to allow. */
export const installPermission = {
  /** 'on', 'ask', 'none' (no page to allow it on), or '' off a phone. */
  state() {
    return isAndroid ? callAndroid('android_install_state', []).then((s) => (s && s.permission) || '') : Promise.resolve('')
  },
  /** Why the last install did not happen: 'cancelled', 'blocked', 'storage',
   *  'incompatible', 'permission', 'failed', or ''. */
  lastError() {
    return isAndroid ? callAndroid('android_install_state', []).then((s) => (s && s.error) || '') : Promise.resolve('')
  },
  /** Android's own page for it; true once allowed, when the person is back. */
  allow() {
    return isAndroid ? callAndroid('android_install_allow', []).then((yes) => yes === true) : Promise.resolve(false)
  },
}

/** Phones: the microphone, for Name that song (android/…/Mic.kt). Off a
 *  phone the window's own getUserMedia asks, and these say ''. */
export const microphone = {
  /** 'granted', 'ask' (never asked), 'denied' (said no, can be asked again),
   *  'blocked' (said no for good: only Android's settings can change it),
   *  'none' (no microphone), or '' (off a phone, or an app without it). */
  state() {
    return isAndroid ? callAndroid('android_mic_state', []).then((s) => (typeof s === 'string' ? s : '')) : Promise.resolve('')
  },
  /** Android's own question; what it is afterwards (as state()). */
  ask() {
    return isAndroid ? callAndroid('android_mic_ask', []).then((s) => (typeof s === 'string' ? s : '')) : Promise.resolve('')
  },
  /** Android's page for Dannify's permissions. */
  settings() {
    if (isAndroid) callAndroid('android_mic_settings', [])
  },
  /** The screen says it is listening (or no longer): only then does the app
   *  let the page have the microphone. */
  listening(on) {
    if (isAndroid) callAndroid('android_mic_listening', [!!on])
  },
}

/** Phones: Name that song a tap away, from Quick Settings or the home screen
 *  (android/…/ListenWidget.kt). Each is Android's own question to the
 *  person; off a phone there is nothing to offer. */
export const listenShortcuts = {
  /** { tile, widget }: which this phone can be asked for. */
  offers() {
    return isAndroid
      ? callAndroid('android_listen_offers', []).then((o) => (o && typeof o === 'object' ? o : {}))
      : Promise.resolve({})
  },
  /** 'added', 'already', 'no' or 'failed'. */
  addTile() {
    return isAndroid
      ? callAndroid('android_listen_tile', []).then((s) => (typeof s === 'string' ? s : 'failed'))
      : Promise.resolve('failed')
  },
  addWidget() {
    if (isAndroid) callAndroid('android_listen_widget', [])
  },
}

/** Phones: the phone's own media volume (android/…/PhoneVolume.kt), in its
 *  own steps: { level, max, fixed }. While watched, every change (the volume
 *  buttons too) arrives as the window event `dannify:volume`. */
export const phoneVolume = {
  state() {
    return isAndroid ? callAndroid('android_volume_state', []).then((s) => (s && typeof s === 'object' ? s : null)) : Promise.resolve(null)
  },
  set(level) {
    if (isAndroid) callAndroid('android_volume_set', [Math.round(level)])
  },
  watch(on) {
    if (isAndroid) callAndroid('android_volume_watch', [!!on])
  },
}

/** Phones: the owner paused Dannify, or switched a part off or on again, as
 *  the page heard it: the notification and the widgets look again. */
export function ownerChanged() {
  if (isAndroid) callAndroid('android_owner_changed', [])
}

export function usePlatform() {
  return platform
}

export const desktop = {
  isTv,
  isDesktop,
  isAndroid,
  wallpaperColours,
  isApp,
  platform,
  state: readonly(state),
  whenReady,
  minimize,
  toggleMaximize,
  close,
  toggleFullscreen,
  setMini,
  setMiniSize,
  setOnTop,
  setZoom,
  setNativeFrame,
  showSystemMenu,
  setMaxButton,
  setTray,
  setTrayLabels,
  setGlobalHotkeys,
  setAutostart,
  openSoundSettings,
  quit,
  restart,
  installUpdate,
  stageUpdate,
  clearStagedUpdate,
  accountSignIn,
  checkout,
  accountClearSession,
  revealInFolder,
  openLibraryFolder,
  openExternal,
  setTheme,
  setRegion,
  setSplashWords,
  readClipboard,
  takeSharedLink,
  takeRoute,
  setDownloads,
  setRoom,
  setUpdateProgress,
  saveRoomFile,
  setTaskbarProgress,
  setPlaybackState,
}

export function useDesktop() {
  return desktop
}
