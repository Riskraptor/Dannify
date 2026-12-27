import router from '/src/router'
import { useUi } from '/src/model/ui'
import { desktop } from '/src/desktop/bridge'
import { openContextMenu } from '/src/model/contextMenu'
import { copyText, readText } from '/src/model/clipboard'
import { useOnboarding } from '/src/model/onboarding'
import { t } from '/src/i18n'
import { ensureFullWindow } from '/src/desktop/fullWindow'
import { usePlayer } from '/src/model/player'
import { likeCurrent, saveCurrent } from '/src/model/tracks'
import { toggleNowPlaying } from '/src/model/nowPlaying'

// App-wide keyboard shortcuts and right-click behaviour. Playback keys
// (Space, arrows, M/N/P/S/R) live in model/player.js.

function isTyping(el) {
  if (!el) return false
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable
}

// Interface size. This used to be Ctrl with plus, minus and zero, exactly as
// a browser does it, and Ctrl with the scroll wheel on top of that. That is
// the single most website-like thing an app can do: nobody expects a desktop
// program to reflow because they scrolled with a finger on Ctrl. The keys and
// the wheel are gone. It is a setting now, under Appearance.
export const ZOOM_KEY = 'dn.zoom'
// Kept deliberately short. The window can be as narrow as 760 physical
// pixels, and zooming divides that: at 150 per cent the interface saw 507
// pixels of room, dropped into the narrow layout meant for a phone browser,
// and started overlapping itself. The shell widens the window minimum to
// match whatever is picked here, so none of these can collapse the layout.
export const ZOOM_STEPS = [0.9, 1, 1.1, 1.25]

export function currentZoom() {
  let v = 1
  try {
    v = parseFloat(localStorage.getItem(ZOOM_KEY) || '1')
  } catch {
    // Storage that throws (a private window): the default size.
  }
  return ZOOM_STEPS.includes(v) ? v : 1
}

export function setZoom(v) {
  try {
    localStorage.setItem(ZOOM_KEY, String(v))
  } catch {
    // ignore
  }
  desktop.setZoom(v)
}

// Keys that act on the song in the player, with nothing held down: L likes
// it, and a digit goes that many tenths of the way through it (5 is the
// middle), the way every video player has taught people to expect. Returns
// whether the key was one of them and did something.
function onSongKey(e, key) {
  // Not while something sits on top of the app (a question, the lyrics
  // editor): its keys are its own.
  if (e.target && e.target.closest && e.target.closest('[aria-modal="true"]')) return false
  const player = usePlayer()
  if (player.noAutoAdvance.value || !player.currentTrack.value) return false
  if (key === 'l' && !e.shiftKey) return likeCurrent()
  if (!e.shiftKey && key.length === 1 && key >= '0' && key <= '9' && player.duration.value > 0) {
    player.seekRatio(Number(key) / 10)
    return true
  }
  return false
}

function onKeyDown(e) {
  if (e.defaultPrevented) return
  const ui = useUi()
  const ctrl = e.ctrlKey || e.metaKey
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key
  const typing = isTyping(e.target)

  // The first-run welcome covers the app; nothing should act on it unseen.
  if (useOnboarding().show.value && key !== 'F11') return

  // --- Global, even while typing ---
  if (ctrl && !e.altKey && (key === 'k' || (key === 'f' && !e.shiftKey))) {
    e.preventDefault()
    ui.focusSearch()
    return
  }
  if (ctrl && key === ',') {
    e.preventDefault()
    router.push({ name: 'Settings' })
    return
  }
  if (ctrl && e.shiftKey && !e.altKey && key === 'p') {
    e.preventDefault()
    ensureFullWindow().then(() => {
      ui.paletteOpen.value = !ui.paletteOpen.value
    })
    return
  }
  if (e.altKey && !ctrl && key === 'ArrowLeft') {
    e.preventDefault()
    router.back()
    return
  }
  if (e.altKey && !ctrl && key === 'ArrowRight') {
    e.preventDefault()
    router.forward()
    return
  }
  if (key === 'F11' && desktop.isDesktop) {
    e.preventDefault()
    desktop.toggleFullscreen()
    return
  }
  if (desktop.isDesktop && (key === 'F5' || (ctrl && key === 'r'))) {
    // Refresh the current view's data: never reload the whole app.
    e.preventDefault()
    window.dispatchEvent(new CustomEvent('dannify:refresh'))
    return
  }

  // --- App shortcuts. Modifier combos (and F-keys) work while typing too;
  // an input that wants a key for itself calls preventDefault first. ---
  if (ctrl && !e.shiftKey && key === 'b') {
    e.preventDefault()
    ui.toggleSidebar()
  } else if (ctrl && !e.shiftKey && key === 'l') {
    e.preventDefault()
    ui.showPane('lyrics', router.currentRoute.value.name === 'NowPlaying')
  } else if (ctrl && !e.shiftKey && key === 'q') {
    e.preventDefault()
    ui.showPane('queue', router.currentRoute.value.name === 'NowPlaying')
  } else if (ctrl && !e.shiftKey && key === 'e') {
    e.preventDefault()
    toggleNowPlaying()
  } else if (ctrl && e.shiftKey && key === 'm' && desktop.isDesktop) {
    e.preventDefault()
    desktop.setMini(!desktop.state.mini)
  } else if ((ctrl && key === '/') || key === 'F1') {
    e.preventDefault()
    ensureFullWindow().then(() => {
      ui.shortcutsOpen.value = true
    })
  } else if (ctrl && !e.shiftKey && !e.altKey && key === 'd') {
    // Save the song that is playing.
    e.preventDefault()
    saveCurrent()
  } else if (!typing && !ctrl && !e.altKey && onSongKey(e, key)) {
    e.preventDefault()
  } else if (key === 'Escape' && !typing) {
    if (desktop.state.fullscreen) {
      e.preventDefault()
      desktop.toggleFullscreen()
    } else if (router.currentRoute.value.name === 'NowPlaying') {
      e.preventDefault()
      router.back()
    // A phone has neither the side panel nor the sidebar's drawer on screen,
    // though either can still be "open" from a wider window: closing what
    // cannot be seen took a press of Android's back, and the app stayed.
    } else if (ui.panel.value && ui.panelFloating.value && !ui.isCompact.value) {
      e.preventDefault()
      ui.closePanel()
    } else if (ui.drawerOpen.value && !ui.isCompact.value) {
      e.preventDefault()
      ui.drawerOpen.value = false
    }
  }
}

// Right-click: our own menus everywhere. Text fields get a native-style
// Cut/Copy/Paste menu; nothing ever shows the browser's page menu.
function onContextMenu(e) {
  if (e.defaultPrevented) return
  const field = e.target.closest && e.target.closest('input, textarea, [contenteditable="true"]')
  if (field) {
    if (!desktop.isDesktop) return // browsers already offer a proper text menu
    openTextFieldMenu(e, field)
    return
  }
  const selection = window.getSelection ? String(window.getSelection() || '') : ''
  if (selection.trim()) {
    openContextMenu(e, [
      { label: t('actions.copy'), icon: 'ph:copy', shortcut: 'Ctrl+C', action: () => copyText(selection) },
    ])
    return
  }
  e.preventDefault()
}

function openTextFieldMenu(e, field) {
  const isInput = field.tagName === 'INPUT' || field.tagName === 'TEXTAREA'
  const start = isInput ? field.selectionStart : null
  const end = isInput ? field.selectionEnd : null
  const hasSelection = isInput ? start !== end : String(window.getSelection() || '').length > 0
  const readOnly = field.readOnly || field.disabled
  const restore = () => {
    field.focus({ preventScroll: true })
    if (isInput && start !== null) field.setSelectionRange(start, end)
  }
  const exec = (cmd) => () => {
    restore()
    document.execCommand(cmd)
  }
  openContextMenu(e, [
    { label: t('actions.undo'), icon: 'ph:arrow-counter-clockwise', shortcut: 'Ctrl+Z', disabled: readOnly, action: exec('undo') },
    { divider: true },
    { label: t('actions.cut'), icon: 'ph:scissors', shortcut: 'Ctrl+X', disabled: !hasSelection || readOnly, action: exec('cut') },
    { label: t('actions.copy'), icon: 'ph:copy', shortcut: 'Ctrl+C', disabled: !hasSelection, action: exec('copy') },
    {
      label: t('actions.paste'),
      icon: 'ph:clipboard-text',
      shortcut: 'Ctrl+V',
      disabled: readOnly,
      action: async () => {
        const text = await readText()
        restore()
        if (text) document.execCommand('insertText', false, text)
      },
    },
    { divider: true },
    {
      label: t('actions.selectAll'),
      icon: 'ph:selection-all',
      shortcut: 'Ctrl+A',
      action: () => {
        field.focus({ preventScroll: true })
        if (isInput) field.select()
        else document.execCommand('selectAll')
      },
    },
  ])
}

// What a browser does with the mouse and a page, and an app does not: a
// middle click that turns into the autoscroll compass, a Ctrl-, Shift- or
// middle-click on a link that opens a second window, a link or a picture
// dragged off as a ghost, Ctrl+A that selects every word on the screen.
function guardLikeAnApp() {
  window.addEventListener('mousedown', (e) => {
    if (e.button === 1) e.preventDefault()
  })
  window.addEventListener(
    'click',
    (e) => {
      // Only the second window is stopped: the click still reaches what is
      // under it, so Ctrl and Shift still pick rows in a list.
      if (e.defaultPrevented || !(e.ctrlKey || e.shiftKey || e.metaKey)) return
      if (e.target.closest && e.target.closest('a[href]')) e.preventDefault()
    },
    true
  )
  window.addEventListener('auxclick', (e) => {
    const link = e.button === 1 && e.target.closest && e.target.closest('a[href]')
    if (link) e.preventDefault()
  })
  window.addEventListener('dragstart', (e) => {
    const el = e.target
    if (el && el.closest && el.closest('a, img') && !el.closest('[draggable="true"]')) e.preventDefault()
  })
  window.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || !(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 'a') return
    if (!isTyping(e.target) && !(e.target.closest && e.target.closest('[contenteditable="true"]'))) e.preventDefault()
  })
}

let installed = false
export function installShortcuts() {
  if (installed) return
  installed = true
  window.addEventListener('keydown', onKeyDown)
  window.addEventListener('contextmenu', onContextMenu)
  // Files dropped from Explorer would otherwise navigate the webview away.
  window.addEventListener('dragover', (e) => e.preventDefault())
  window.addEventListener('drop', (e) => e.preventDefault())
  if (desktop.isApp) guardLikeAnApp()
  // The size chosen, on a computer's window and on a phone's page alike.
  const z = currentZoom()
  if (z !== 1) desktop.whenReady().then(() => desktop.setZoom(z))
}
