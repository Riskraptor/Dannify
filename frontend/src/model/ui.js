import { ref, computed, watch } from 'vue'
import { pagePicture, pageTitle, pageTone, titleUnder } from '/src/model/pageTitle'
import { createBackStack } from '/src/model/backStack'

// Global shell/UI state. Module-scoped so it survives navigation and is
// shared by the title bar, sidebar, player bar and side panel. Anything the
// user would expect a desktop app to remember is persisted to localStorage.

function load(key, fallback) {
  try {
    const raw = localStorage.getItem(key)
    return raw === null ? fallback : JSON.parse(raw)
  } catch {
    return fallback
  }
}

function persist(key, source) {
  watch(
    source,
    (value) => {
      try {
        localStorage.setItem(key, JSON.stringify(value))
      } catch {
        // storage full / blocked: not fatal
      }
    },
    { deep: true }
  )
}

// --- Viewport (drives the responsive shell) ---------------------------------
const viewport = ref({ w: window.innerWidth, h: window.innerHeight })
let resizeRaf = 0
window.addEventListener('resize', () => {
  cancelAnimationFrame(resizeRaf)
  resizeRaf = requestAnimationFrame(() => {
    viewport.value = { w: window.innerWidth, h: window.innerHeight }
    noteKeyboard()
  })
})

// A screen that is only touched: a phone or a tablet, in the Android app or a
// browser. A Chromebook or a tablet with a mouse is not.
const touchQuery = typeof window.matchMedia === 'function' ? window.matchMedia('(hover: none) and (pointer: coarse)') : null
const isTouch = ref(!!(touchQuery && touchQuery.matches))
if (touchQuery && touchQuery.addEventListener) touchQuery.addEventListener('change', (e) => (isTouch.value = e.matches))

// Phones: the bottom bar, the mini player, pages edge to edge. Under 700 wide,
// or a touch screen under 500 tall (a phone on its side is wide, but it is
// still a phone) or under 900 wide (a tablet held upright: the desktop's
// rail there was a column of unnamed icons a finger had to guess at).
// The height is the window's without a keyboard: a tablet on its side is a good
// deal under 500 tall with one up, and turning into the phone's layout took away
// the field being typed in, then the keyboard, and then turned back.
const steadyHeight = ref(window.innerHeight)
const isCompact = computed(
  () => viewport.value.w < 700 || (isTouch.value && (steadyHeight.value < 500 || viewport.value.w < 900))
)
// Narrow windows fall back to the icon rail automatically.
const forceRail = computed(() => !isCompact.value && viewport.value.w < 1000)
watch(
  [isTouch, isCompact],
  ([touch, compact]) => {
    const c = document.documentElement.classList
    c.toggle('is-touch', touch)
    c.toggle('is-compact', compact)
  },
  { immediate: true }
)

// The on-screen keyboard is up: on a phone, the bottom bar and the player
// make way for it rather than riding up on top of it. Seen as a field being
// typed in while the window is a good deal shorter than it was without one.
const keyboardOpen = ref(false)
let fullHeight = { w: window.innerWidth, h: window.innerHeight }
function typing() {
  const el = document.activeElement
  return !!el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable)
}
function noteKeyboard() {
  const { w, h } = viewport.value
  if (w !== fullHeight.w || !typing()) fullHeight = { w, h: Math.max(h, w === fullHeight.w ? fullHeight.h : 0) }
  keyboardOpen.value = isTouch.value && typing() && h < fullHeight.h * 0.8
  steadyHeight.value = keyboardOpen.value ? fullHeight.h : h
}
window.addEventListener('focusin', () => setTimeout(noteKeyboard, 300))
window.addEventListener('focusout', () => setTimeout(noteKeyboard, 50))
watch(keyboardOpen, (on) => document.documentElement.classList.toggle('is-typing', on))

// --- Phones: the bottom bar's places ------------------------------------------
// Each keeps its own pages (model/backStack.js), as Spotify's do: switching
// goes to where a place was left, with the scroll where it was; a second tap
// on the place you are in takes you to its first page; a third, to the top of
// that. Back steps through the place you are in, then Home, then out.
export const TAB_ROOTS = {
  home: { name: 'Home' },
  search: { name: 'Search' },
  library: { name: 'YourLibrary' },
  you: { name: 'Stats' },
}
const tab = ref('home')
let routerRef = null
const places = createBackStack((id) => (routerRef ? routerRef.resolve(TAB_ROOTS[id]).fullPath : '/'))
// The next page shown comes back to where it was scrolled to (a place
// switched to, a step back), the way the browser's Back does.
let restoreNext = false
// Our own move (back, a place switched to) is on its way: the stacks moved.
let ownMove = false
let ownKind = ''
let lastPosition = null
// How the page shown last came: 'forward' (opened from another), 'back',
// 'tab' (a place switched to) or 'replace'. A phone's pages slide by it.
const lastMove = ref('forward')
function noteRoute(to, router, failure) {
  routerRef = router || routerRef
  if (failure) {
    ownMove = false
    return
  }
  // How the page came, from the router's own record in the history.
  const state = window.history.state || {}
  const position = typeof state.position === 'number' ? state.position : null
  let how = 'push'
  if (ownMove) how = 'own'
  else if (position !== null && lastPosition !== null) {
    how = position < lastPosition ? 'pop' : position === lastPosition ? 'replace' : 'push'
  }
  lastMove.value =
    how === 'own' ? ownKind || 'back' : how === 'pop' ? 'back' : how === 'replace' ? 'replace' : 'forward'
  ownMove = false
  ownKind = ''
  lastPosition = position
  places.arrive({ name: to.name, fullPath: to.fullPath }, how)
  tab.value = places.tab
}
/** Back on a phone: false at Home's first page (the app steps aside). */
function goBack(router) {
  const step = places.back()
  if (!step) return false
  tab.value = places.tab
  ownMove = true
  ownKind = 'back'
  restoreNext = true
  const state = window.history.state
  if (state && state.back === step.path) router.back()
  else router.replace(step.path)
  return true
}
/** The bottom bar: another place as it was left, or this one's first page. */
function switchTab(id, router) {
  // The first tap can come before any page was noted: its way there is asked of
  // this router, or it would be '/' and the bar would light with nothing moving.
  routerRef = router
  const step = places.switchTo(id)
  tab.value = places.tab
  ownMove = true
  ownKind = 'tab'
  if (step.restore) restoreNext = true
  router.push(step.path)
}
const atStart = () => places.atStart()
const tabDepth = () => places.depth()
function takeRestore() {
  const was = restoreNext
  restoreNext = false
  return was
}

// How far the page is scrolled (phones: the top bar fills in once content
// goes under it, and names the page once its own title has gone by), and the
// page's name for it, said by the page.
const mainScroll = ref(0)

// --- Sidebar ------------------------------------------------------------------
const sidebarCollapsedPref = ref(load('dn.sidebarCollapsed', false))
persist('dn.sidebarCollapsed', sidebarCollapsedPref)
const sidebarCollapsed = computed(
  () => forceRail.value || sidebarCollapsedPref.value
)
const drawerOpen = ref(false)

function toggleSidebar() {
  if (isCompact.value) {
    drawerOpen.value = !drawerOpen.value
    return
  }
  if (forceRail.value) return
  sidebarCollapsedPref.value = !sidebarCollapsedPref.value
}

// --- Right side panel (queue / lyrics) --------------------------------------
const panel = ref(load('dn.panel', null)) // 'queue' | 'lyrics' | 'about' | null
persist('dn.panel', panel)
const panelWidth = ref(load('dn.panelWidth', 340))
persist('dn.panelWidth', panelWidth)
// Dock the panel beside the content when there's room, float it otherwise.
const panelFloating = computed(() => viewport.value.w < 1100)

// A docked panel is put away when the window gets too narrow to dock it,
// and comes back when there is room again. Floating, it used to stay open
// over every page, a third of the window, until it was closed by hand.
// Kept across restarts, so a window opened narrow still gets it back later.
const stowedPanel = ref(load('dn.panelStowed', null))
persist('dn.panelStowed', stowedPanel)
function fitPanelToWindow(floating) {
  if (floating && panel.value) {
    stowedPanel.value = panel.value
    panel.value = null
  } else if (!floating && stowedPanel.value) {
    if (!panel.value) panel.value = stowedPanel.value
    stowedPanel.value = null
  }
}
fitPanelToWindow(panelFloating.value)
watch(panelFloating, fitPanelToWindow)

export const PANEL_MIN = 300
export const PANEL_MAX = 560

function setPanel(name) {
  panel.value = panel.value === name ? null : name
  stowedPanel.value = null
}

// What the full Now Playing view shows beside the artwork. The lyrics and
// queue buttons of the play bar, and Ctrl+L and Ctrl+Q, switch it while that
// view is open: they toggled the side panel, which it hides, so they seemed
// to do nothing at all.
const npTab = ref('lyrics')
function showPane(name, onNowPlaying) {
  if (onNowPlaying && (name === 'lyrics' || name === 'queue')) npTab.value = name
  else setPanel(name)
}
// A wish to see the lyrics of the song playing, from somewhere that is not
// a lyrics view (a song's lyrics just published): Now Playing on a phone
// takes it up (PhoneNowPlaying.vue), whenever it is there to.
const lyricsAsked = ref(false)
function openPanel(name) {
  panel.value = name
  stowedPanel.value = null
}
function closePanel() {
  panel.value = null
  stowedPanel.value = null
}
// Going to another page closes a floating panel: it was opened to glance at
// the queue or the words, over the page that was there.
function leavePage() {
  if (panelFloating.value && panel.value) panel.value = null
}
function setPanelWidth(px) {
  panelWidth.value = Math.round(Math.max(PANEL_MIN, Math.min(PANEL_MAX, px)))
}

// Open lyrics automatically the first time something plays in a session.
// Off unless asked for: the words come up when their button is pressed, not
// by themselves (a song's words can be wrong, or not there at all, and an
// empty panel was the first thing a new listener saw beside the music).
const autoOpenLyrics = ref(load('dn.autoOpenLyrics', false))
persist('dn.autoOpenLyrics', autoOpenLyrics)

// Whether the lyric sync-nudge bar is open (header control ↔ lyrics panel).
const lyricsSyncOpen = ref(false)

// Title-bar search box: views can ask for focus (Ctrl+K, "Search" nav).
const searchFocusTick = ref(0)
// A phone's search field is on the Search page: asked for elsewhere, that
// page is opened and its field takes the focus as it arrives.
const searchWantsFocus = ref(false)
function focusSearch() {
  // On a phone the field is behind the drawer: put it away first.
  drawerOpen.value = false
  if (isCompact.value) {
    import('/src/router').then(({ default: router }) => {
      // Already there, the field is on screen and takes the tick below. Kept
      // waiting, this wish came true by itself the next time Search was opened,
      // keyboard and all.
      if (router.currentRoute.value.name === 'Search') return
      searchWantsFocus.value = true
      router.push({ name: 'Search' })
    })
  }
  searchFocusTick.value++
}

// A phone's sound panel: a sheet of its own, from Now Playing or your menu.
const soundSheet = ref(false)

// Keyboard-shortcut cheat sheet (Ctrl+/).
const shortcutsOpen = ref(false)

// The command palette (Ctrl+Shift+P).
const paletteOpen = ref(false)

export function useUi() {
  return {
    viewport,
    isTouch,
    isCompact,
    keyboardOpen,
    tab,
    noteRoute,
    goBack,
    switchTab,
    atStart,
    tabDepth,
    takeRestore,
    mainScroll,
    lastMove,
    pageTitle,
    pageTone,
    titleUnder,
    pagePicture,
    forceRail,
    sidebarCollapsed,
    sidebarCollapsedPref,
    drawerOpen,
    toggleSidebar,
    panel,
    panelWidth,
    panelFloating,
    setPanel,
    showPane,
    npTab,
    openPanel,
    lyricsAsked,
    closePanel,
    leavePage,
    setPanelWidth,
    autoOpenLyrics,
    lyricsSyncOpen,
    searchFocusTick,
    searchWantsFocus,
    focusSearch,
    soundSheet,
    shortcutsOpen,
    paletteOpen,
  }
}
