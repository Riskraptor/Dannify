import { ref, watch } from 'vue'
import { useDialogs } from '/src/model/dialog'
import { closeContextMenu } from '/src/model/contextMenu'
import { useToasts } from '/src/model/toast'
import { usePlayer } from '/src/model/player'
import { audio } from '/src/model/player/decks'
import { desktop } from '/src/desktop/bridge'
import { celebration } from '/src/model/control'

// The one gate: when Dannify cannot be used for now (paused by its owner, or
// a version that has to be updated first), a single screen stands in front
// of the whole window and nothing else shows or answers, whatever it was:
// the first-run setup, the tour, a dialog, a side panel, the room, the
// lyrics editor, a toast, a menu, the mini player, a shortcut, a media key.
// Everything stays as it was underneath, only out of sight and out of reach,
// and comes back as it was when the gate lifts.
//
// Structural rather than a patchwork: every screen of the app sits in
// <body>, the app in #app and each overlay in a layer of its own. While the
// gate is up, every one of them but the gate's own layer (.app-top, App.vue)
// is made inert and hidden (App.vue: html[data-gate]), and any layer that
// opens meanwhile too. Keys stop at the window before anything else hears
// them. Music stops and stays stopped. A question asked before is set aside
// and asked again after; the gate's own questions (installing a fix) are
// the only ones shown.

// What stays usable: the gate's layer, and a question it asks.
const OPEN = '.app-top, .dlg-layer'

/** 'pause', 'update', or '' when the window is open. */
export const gateUp = ref('')
/** Whether music was playing when the gate went up (the welcome offers it). */
export const wasPlaying = ref(false)

let shut = new Set()
let observer = null
let heldDialogs = []
let toastMark = 0
let wasMini = false
let heldAt = 0
let heldBack = null
// Android's back while the gate is up: nothing to step back through (the
// pages under it are not to be moved), so the app steps aside, as on Home.
const gateBack = () => false

function close(el) {
  if (!el || el.nodeType !== 1 || el.matches(OPEN) || el.hasAttribute('inert')) return
  if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE' || el.tagName === 'LINK') return
  el.setAttribute('inert', '')
  el.setAttribute('aria-hidden', 'true')
  shut.add(el)
}

function raise(kind) {
  const root = document.documentElement
  root.dataset.gate = kind
  for (const el of Array.from(document.body.children)) close(el)
  observer = new MutationObserver((records) => {
    for (const record of records) for (const node of record.addedNodes) close(node)
  })
  observer.observe(document.body, { childList: true })

  // A question asked before the gate waits for after it, with whatever was
  // typed into it.
  const { queue } = useDialogs()
  heldDialogs = queue.value.slice()
  const typed = document.querySelector('.dlg-layer .dlg-input')
  if (heldDialogs.length && typed && heldDialogs[0].kind === 'prompt') {
    heldDialogs[0] = { ...heldDialogs[0], value: typed.value }
  }
  queue.value = []
  closeContextMenu()
  // Toasts said while it is up (requests refused, things that could not
  // load) are not news once it lifts.
  toastMark = Math.max(0, ...useToasts().toasts.value.map((item) => item.id))
  // The mini player is too small to say anything in: the window comes back
  // to its size, and goes back to the mini player after.
  if (desktop.isDesktop && desktop.state.mini) {
    wasMini = true
    desktop.setMini(false)
  }
  const player = usePlayer()
  wasPlaying.value = !!player.isPlaying.value
  heldAt = Number(player.currentTime.value) || 0
  if (player.isPlaying.value) player.pause()
  if (typeof navigator !== 'undefined' && navigator.mediaSession) {
    try {
      navigator.mediaSession.playbackState = 'paused'
    } catch {
      // the system's controls just keep their last state
    }
  }
  const focused = document.activeElement
  if (focused && focused !== document.body && !focused.closest(OPEN)) focused.blur()
  if (typeof window.__dannifyBack === 'function' && window.__dannifyBack !== gateBack) {
    heldBack = window.__dannifyBack
    window.__dannifyBack = gateBack
  }
}

function lower() {
  delete document.documentElement.dataset.gate
  if (observer) observer.disconnect()
  observer = null
  for (const el of shut) {
    el.removeAttribute('inert')
    el.removeAttribute('aria-hidden')
  }
  shut = new Set()
  if (window.__dannifyBack === gateBack) window.__dannifyBack = heldBack
  heldBack = null
  const { queue } = useDialogs()
  if (heldDialogs.length) queue.value = [...heldDialogs, ...queue.value]
  heldDialogs = []
  const { toasts, dismissToast } = useToasts()
  for (const item of toasts.value.filter((item) => item.id > toastMark)) dismissToast(item.id)
  if (wasMini) {
    wasMini = false
    backToMini()
  }
  revive()
}

// The mini player again, as it was, once the welcome back has been seen: it
// needs the room the full window has.
function backToMini() {
  let done = false
  let stop = () => {}
  const go = () => {
    if (done) return
    done = true
    stop()
    if (!gateUp.value && !desktop.state.mini) desktop.setMini(true)
  }
  stop = watch(celebration, (shown) => shown || go())
  // Nothing to welcome (said already): straight back.
  setTimeout(() => celebration.value || go(), 2500)
  setTimeout(go, 20000)
}

// The song that was on when the gate went up, ready again where it stopped.
// Its sound was refused while the pause lasted, and a refused stream or file
// does not come back by itself: the play button did nothing after a pause.
function revive() {
  const player = usePlayer()
  const index = player.currentIndex.value
  const el = audio
  if (index < 0 || !el || player.isPlaying.value) return
  // MEDIA_ERR_*, or NETWORK_NO_SOURCE: nothing left to play from.
  if (!el.error && el.networkState !== 3) return
  const at = heldAt
  player.playAt(index, { autoplay: false })
  const fresh = audio
  if (!fresh || !(at > 0)) return
  const seek = () => {
    fresh.removeEventListener('loadedmetadata', seek)
    if (player.currentIndex.value === index) player.seek(at)
  }
  fresh.addEventListener('loadedmetadata', seek)
}

// --- Keys ------------------------------------------------------------------
// Nothing in the app hears a key while the gate is up: not the shortcuts, not
// Space for play, not the lyrics editor, the tour or a media key. The gate's
// buttons still take Tab, Enter and Space the way any button does (the
// browser's own handling, which this leaves alone), and arrows move between
// them, for a remote. Escape answers the gate's question with "no".

// The window's own buttons are left out (tabindex -1), as on the title bar:
// an arrow and Enter must never close the window.
const FOCUSABLE = 'button:not([disabled]):not([tabindex="-1"]), a[href]:not([tabindex="-1"]), [tabindex]:not([tabindex="-1"])'

function within() {
  return Array.from(document.querySelectorAll(`.app-top ${FOCUSABLE}, .dlg-layer ${FOCUSABLE}`)).filter(
    (el) => el.offsetParent !== null || el.getClientRects().length
  )
}

function step(by) {
  const list = within()
  if (!list.length) return
  const at = list.indexOf(document.activeElement)
  list[(at + by + list.length) % list.length].focus({ preventScroll: true })
}

function onKey(e) {
  if (!gateUp.value) return
  const target = e.target
  const inside = !!(target && target.closest && target.closest(OPEN))
  e.stopImmediatePropagation()
  if (e.type !== 'keydown') return
  const dialog = document.querySelector('.dlg-layer')
  if (e.key === 'Escape' && dialog) {
    e.preventDefault()
    useDialogs().settleDialog(false)
    return
  }
  if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
    e.preventDefault()
    step(1)
    return
  }
  if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
    e.preventDefault()
    step(-1)
    return
  }
  if (!inside) {
    // Focus outside the gate (on the page itself): Tab and Enter bring it in.
    e.preventDefault()
    if (e.key === 'Tab' || e.key === 'Enter') step(e.shiftKey ? -1 : 1)
  }
}

function onMenu(e) {
  if (!gateUp.value) return
  // The window's own bar keeps its menu (Windows' system menu).
  if (e.target && e.target.closest && e.target.closest('[data-window-bar]')) return
  e.preventDefault()
  e.stopImmediatePropagation()
}

let installed = false

/**
 * Put the gate in front of everything whenever *kind* ('pause', 'update' or
 * '') says so. *onLower* is called each time it lifts.
 */
export function installGate(kind, { onLower } = {}) {
  if (installed || typeof window === 'undefined') return
  installed = true
  window.addEventListener('keydown', onKey, true)
  window.addEventListener('keyup', onKey, true)
  window.addEventListener('keypress', onKey, true)
  window.addEventListener('contextmenu', onMenu, true)
  const player = usePlayer()
  // However it is asked to play (a headset, the lock screen, the system's
  // own controls, a room), it stops again at once.
  watch(
    () => player.isPlaying.value,
    (on) => {
      if (on && gateUp.value) player.pause()
    },
    { flush: 'sync' }
  )
  watch(
    kind,
    (now, before) => {
      const next = now || ''
      gateUp.value = next
      if (next && !before) raise(next)
      else if (next) document.documentElement.dataset.gate = next
      else if (before) {
        lower()
        if (onLower) onLower()
      }
    },
    { immediate: true, flush: 'sync' }
  )
}
