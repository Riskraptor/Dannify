<template>
  <MiniMode v-if="win.mini" />
  <!-- Keyed: drawn afresh after a pause whose refusals left pages half
       loaded (installGate's onLower, below). -->
  <div
    v-else
    :key="shellKey"
    class="shell"
    :class="{
      'is-rail': ui.sidebarCollapsed.value,
      'is-compact': ui.isCompact.value,
      'is-maximized': win.maximized || win.fullscreen,
      'is-full-view': isFullView,
      'is-typing': ui.keyboardOpen.value,
    }"
    :style="ui.isCompact.value ? dockSize : null"
  >
    <!-- A phone has its own top bar, a bottom bar and a mini player; a
         computer, the title bar, the sidebar and the player bar. -->
    <TitleBar v-if="!ui.isCompact.value" class="shell-title" />
    <Sidebar v-if="!ui.isCompact.value" class="shell-side" />

    <div class="shell-center">
      <PhoneBar v-if="ui.isCompact.value && !isFullView" class="shell-phonebar" />
      <PhoneDrawer v-if="ui.isCompact.value" />
      <main
        ref="scroller"
        v-overlay-scroll
        class="shell-main"
        :class="{ 'is-immersive': isNowPlaying }"
        tabindex="-1"
      >
        <!-- Not on Now Playing: that screen is the music and nothing else. -->
        <HealthBanner :away="isFullView" />
        <router-view v-slot="{ Component, route: r }">
          <!-- Views cross-fade instead of snapping in. `out-in` keeps the
               scroll container from having two children at once, which would
               fight scroll restoration. The times are given outright: left to
               itself the transition waits for every animation on the page it
               is leaving, and a page with one that never ends (Your year in
               music's moving background) held the next one back for its
               full length, eighteen seconds of an empty window. -->
          <transition
            name="view"
            :mode="traveling ? 'default' : 'out-in'"
            :css="!traveling"
            :duration="traveling ? 0 : ui.isCompact.value && ui.lastMove.value !== 'tab' ? { enter: 400, leave: 100 } : { enter: 260, leave: 100 }"
          >
            <keep-alive :include="cachedViews" :max="12">
              <component :is="Component" :key="viewKey(r)" />
            </keep-alive>
          </transition>
        </router-view>
      </main>
      <SidePanel v-if="showPanel && ui.panelFloating.value" />
      <div
        v-if="ui.isCompact.value && !isFullView"
        class="shell-dock"
        :class="{ 'has-song': hasSong, 'is-folded': folded, 'is-away': elsewhere }"
      >
        <MiniPlayer />
        <!-- Playing on another device: a line under the mini player. -->
        <PlayingElsewhere compact />
        <PhoneNav :folded="folded" @unfold="unfold" />
      </div>
    </div>

    <SidePanel v-if="showPanel && !ui.panelFloating.value" class="shell-panel" />

    <PlayerBar v-if="!ui.isCompact.value" class="shell-player" />
    <SoundPanel v-if="ui.isCompact.value && soundWanted" :open="ui.soundSheet.value" @close="ui.soundSheet.value = false" />
  </div>

  <ContextMenuHost />
  <DialogHost />
  <ToastHost />
  <!-- Each of these is a file of its own, fetched the first time it is
       wanted and kept from then on (see `wanted` below). -->
  <ShortcutsDialog v-if="wanted.shortcuts" />
  <CommandPalette v-if="wanted.palette" />
  <WhatsNewDialog v-if="wanted.whatsNew" />
  <ReportDialog v-if="wanted.report" />
  <LyricsEditor v-if="wanted.editor" :open="submitOpen" @close="submitOpen = false" />
  <LyricsSearch v-if="wanted.search" :open="searchOpen" @close="searchOpen = false" />
  <RoomPanel v-if="wanted.room" :open="roomOpen" :invite="roomInvite" @close="roomOpen = false" />
  <RoomReactions v-if="inRoom" />
  <Onboarding v-if="wanted.onboarding" />
  <InstallGate v-if="desktop.isAndroid" />
  <GetOnPhoneDialog v-if="wanted.phone" />
  <!-- Your Dannify profile's name and picture (model/me.js). -->
  <ProfileEditor v-if="wanted.profile" />
  <!-- Your devices: where music plays, and adding one (components/devices/). -->
  <DevicePicker v-if="wanted.picker" />
  <PairDialog v-if="wanted.pair" />
  <!-- The tour: fetched when it starts, gone when it ends. -->
  <TourHost v-if="tour" :key="tour.name + tour.at" />
  <!-- A special day's greeting: its code is fetched on such a day only. -->
  <OccasionGreeting v-if="greetToday" :occasion="greetToday" />

  <!-- Above everything, in a layer of its own: the one gate (model/gate.js)
       hides and silences every other layer while it is up, this one aside.
       The owner's pause covers even an update that is required: it offers
       the update itself when there is one. The window's edges stay usable. -->
  <Teleport to="body">
    <div class="app-top">
      <ResizeHandles v-if="showResizeHandles" />
      <PausedScreen v-if="ownerPaused" />
      <UpdateRequired v-else-if="mustUpdate" />
      <WelcomeBack v-if="celebration && !gateKind" />
      <RestartScreen v-if="restarting" />
    </div>
  </Teleport>
</template>

<script setup>
import { traveling } from '/src/model/smoothChange'
import { ensureFullWindow } from '/src/desktop/fullWindow'
import { ref, reactive, computed, provide, nextTick, onMounted, onUnmounted, watch, watchEffect, defineAsyncComponent } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import TitleBar from './components/shell/TitleBar.vue'
import HealthBanner from '/src/components/shell/HealthBanner.vue'
import Sidebar from './components/shell/Sidebar.vue'
import PlayerBar from './components/shell/PlayerBar.vue'
import PhoneBar from './components/phone/PhoneBar.vue'
import PhoneDrawer from './components/phone/PhoneDrawer.vue'
import PhoneNav from './components/phone/PhoneNav.vue'
import MiniPlayer from './components/phone/MiniPlayer.vue'
import SidePanel from './components/shell/SidePanel.vue'
import ResizeHandles from './components/shell/ResizeHandles.vue'
import ContextMenuHost from './components/ui/ContextMenuHost.vue'
import DialogHost from './components/ui/DialogHost.vue'
import ToastHost from './components/ui/ToastHost.vue'
import { restarting, welcomeBack } from './model/restart'
import { startOnboarding, useOnboarding } from './model/onboarding'
import { loadCalendar, region, shouldGreet, systemRegion, today } from './model/occasions'
import { startYtmSync } from './model/ytmSync'
import { sendHeldReports, useReporting } from './model/problems'
import { whatsNew, required as mustUpdate } from './model/updates'
import { paused as ownerPaused, refusals, celebration, firstAnswer } from './model/control'
import { installGate } from './model/gate'
import { inRoom, resumeRoom } from './model/room/state'
import { tour } from './model/tour'
import { phoneDialogOpen } from './model/getOnPhone'
import { profileEditorOpen } from './model/me'
import { devices, openPair, pairing, pickerOpen, startDevices } from './model/devices/state'
import PlayingElsewhere from './components/devices/PlayingElsewhere.vue'

// What most sessions never open stays out of the first download: the mini
// player, the dialogs, the lyrics editor and the first-run welcome are each
// fetched the moment they are first wanted.
const MiniMode = defineAsyncComponent(() => import('./components/shell/MiniMode.vue'))
const ShortcutsDialog = defineAsyncComponent(() => import('./components/ui/ShortcutsDialog.vue'))
const CommandPalette = defineAsyncComponent(() => import('./components/ui/CommandPalette.vue'))
const WhatsNewDialog = defineAsyncComponent(() => import('./components/ui/WhatsNewDialog.vue'))
const ReportDialog = defineAsyncComponent(() => import('/src/components/ui/ReportDialog.vue'))
const LyricsEditor = defineAsyncComponent(() => import('./components/lyrics/LyricsEditor.vue'))
const LyricsSearch = defineAsyncComponent(() => import('./components/lyrics/LyricsSearch.vue'))
const Onboarding = defineAsyncComponent(() => import('./components/Onboarding.vue'))
// A phone: its updates allowed before anything else (InstallGate.vue).
const InstallGate = defineAsyncComponent(() => import('./components/shell/InstallGate.vue'))
const GetOnPhoneDialog = defineAsyncComponent(() => import('./components/GetOnPhoneDialog.vue'))
const ProfileEditor = defineAsyncComponent(() => import('./components/profile/ProfileEditor.vue'))
const TourHost = defineAsyncComponent(() => import('./components/tour/TourHost.vue'))
const OccasionGreeting = defineAsyncComponent(() => import('./components/ui/OccasionGreeting.vue'))
// Fetched only when a restart into an update begins.
const RestartScreen = defineAsyncComponent(() => import('./components/shell/RestartScreen.vue'))
// Fetched only when this version may no longer be used.
const UpdateRequired = defineAsyncComponent(() => import('./components/shell/UpdateRequired.vue'))
const PausedScreen = defineAsyncComponent(() => import('./components/shell/PausedScreen.vue'))
// Fetched only when a pause is over.
const WelcomeBack = defineAsyncComponent(() => import('./components/shell/WelcomeBack.vue'))
const RoomPanel = defineAsyncComponent(() => import('./components/room/RoomPanel.vue'))
const DevicePicker = defineAsyncComponent(() => import('./components/devices/DevicePicker.vue'))
const PairDialog = defineAsyncComponent(() => import('./components/devices/PairDialog.vue'))
const RoomReactions = defineAsyncComponent(() => import('./components/room/RoomReactions.vue'))
// A phone's sound panel, a sheet from Now Playing or your menu.
const SoundPanel = defineAsyncComponent(() => import('./components/shell/SoundPanel.vue'))
import { useUi } from './model/ui'
import { usePlayer } from './model/player'
import { desktop, pageShown } from './desktop/bridge'
import API from './model/api'

const route = useRoute()
const router = useRouter()
const ui = useUi()
const player = usePlayer()
const win = desktop.state

// The main pane is THE scroll container for views (the window never
// scrolls). Views and virtualized lists inject it.
const scroller = ref(null)
provide('viewScroller', scroller)

const isNowPlaying = computed(() => route.name === 'NowPlaying')
// Screens that are the whole window's business: Now Playing, and Your year
// in music, a story told across the window with nothing beside it.
const isFullView = computed(() => isNowPlaying.value || route.name === 'Recap')
// The panel only earns its space once something is loaded in the player.
// Settings gets the whole width too: squeezed between the sidebar and the
// lyrics it read like a web page.
const showPanel = computed(
  () =>
    !!ui.panel.value &&
    !isFullView.value &&
    route.name !== 'Settings' &&
    (!!player.currentTrack.value || player.playlist.value.length > 0)
)
const showResizeHandles = computed(
  () =>
    desktop.isDesktop &&
    !win.nativeFrame &&
    !win.maximized &&
    !win.fullscreen &&
    !win.mini
)

// --- The one gate ---------------------------------------------------------------
// Paused by the owner, or a version that must be updated first: one screen in
// front of everything (model/gate.js), and everything as it was after.
const gateKind = computed(() => (ownerPaused.value ? 'pause' : mustUpdate.value ? 'update' : ''))
const shellKey = ref(0)
// The last session's song, cued where it stopped, waits for the gate: asked
// for during a pause, it was refused, and the player took it for a song that
// would not play.
let restoreLater = false
function restorePlayer() {
  player.restoreSession()
  welcomeBack()
}
installGate(gateKind, {
  onLower() {
    // Pages refused while it was up are drawn again, scrolled where they were.
    if (refusals.value) {
      refusals.value = 0
      const at = scroller.value ? scroller.value.scrollTop : 0
      shellKey.value += 1
      nextTick(() => restoreScroll(at))
    }
    if (restoreLater) {
      restoreLater = false
      restorePlayer()
    }
  },
})

// Views that keep their state (results, scroll, filters) between visits.
const cachedViews = [
  'Home',
  'Search',
  'Library',
  'Artists',
  'Artist',
  'ExploreArtist',
  'ExploreCollection',
  'Liked',
  'Stats',
  'History',
  'Albums',
  'Album',
]

function viewKey(r) {
  // One instance per artist/album; a single Search instance whose query
  // changes in place (search-as-you-type).
  return r.name === 'Search' ? 'search' : r.fullPath.split('?')[0]
}

// --- Scroll restoration: Back/Forward return to where you were -------------
const positions = new Map()
let popNavigation = false
function onPopState() {
  popNavigation = true
}
function restoreScroll(y) {
  const el = scroller.value
  if (!el) return
  if (!y) {
    el.scrollTop = 0
    return
  }
  const started = performance.now()
  const attempt = () => {
    el.scrollTop = y
    // Content may still be loading: keep trying briefly.
    if (Math.abs(el.scrollTop - y) > 2 && performance.now() - started < 1500) {
      requestAnimationFrame(attempt)
    }
  }
  attempt()
}
const removeBefore = router.beforeEach((to, from) => {
  if (scroller.value && from.name) positions.set(from.fullPath, scroller.value.scrollTop)
})
// The first page usually came already: this window waits for its words, the
// router does not. Noted here, the bar shows where the app really opened.
if (router.currentRoute.value.name) ui.noteRoute(router.currentRoute.value, router)
const removeAfter = router.afterEach((to, from, failure) => {
  if (!failure) unfold()
  ui.noteRoute(to, router, failure)
  // How it came, for the way a phone's page slides in (index.css).
  if (!failure) document.documentElement.dataset.nav = ui.lastMove.value
  // The page says its own name as it comes in; until then, none.
  if (to.fullPath !== from.fullPath) {
    ui.pageTitle.value = ''
    ui.pageTone.value = ''
    ui.titleUnder.value = null
    ui.pagePicture.value = false
  }
  // A place switched to on a phone's bottom bar comes back as it was left.
  // (Both read: a step back by the history leaves the other set otherwise.)
  const restore = ui.takeRestore()
  const pop = popNavigation || restore
  popNavigation = false
  // Search typing replaces the route in place: that is not leaving a page.
  if (to.name !== from.name || to.name !== 'Search') ui.leavePage()
  // Live search replaces the route in place: keep the scroll untouched.
  if (to.name === 'Search' && from.name === 'Search' && !pop) return
  nextTick(() => restoreScroll(pop ? positions.get(to.fullPath) || 0 : 0))
})

// --- Phones --------------------------------------------------------------------
// What is playing changes the height of what sits over the page's foot: the
// bottom bar alone, or the mini player on it too. Pages leave that much room.
// Playing on another device: its song is the mini player's, with a line
// under it that says where (and a band under the player bar on a computer).
const elsewhere = computed(() => !!(devices.target || devices.moving))
const hasSong = computed(() => !!player.currentTrack.value || elsewhere.value)
// A phone on its side keeps the mini player and the places on one row: two
// would take half of a screen that is only 360 px tall.
const sidewaysQuery = typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(orientation: landscape) and (max-height: 500px)') : null
const sideways = ref(!!(sidewaysQuery && sidewaysQuery.matches))
if (sidewaysQuery) sidewaysQuery.addEventListener('change', (e) => (sideways.value = e.matches))
const dockSize = computed(() => {
  const away = elsewhere.value ? 28 : 0
  if (sideways.value) return { '--dock-h': `calc(${(hasSong.value ? 66 : 54) + away}px + var(--inset-bottom, 0px))` }
  // The glass bar (64) on its margin (12), and the mini player (64) over it
  // with room between (10); a line for another device under that (28).
  return {
    '--dock-h': hasSong.value
      ? `calc(${elsewhere.value ? 186 : 158}px + var(--inset-bottom, 0px))`
      : 'calc(84px + var(--inset-bottom, 0px))',
  }
})
// Scrolled down with a song playing, the bar folds: the place you are in, the
// mini player and search on one row, and more of the page shows. Back up a
// little (or at the top, or on another page) it opens out again.
const folded = ref(false)
let foldY = 0
let foldTravel = 0
function foldWith(y) {
  const d = y - foldY
  foldY = y
  if (!hasSong.value || sideways.value || y < 24) {
    folded.value = false
    foldTravel = 0
    return
  }
  if (Math.sign(d) !== Math.sign(foldTravel)) foldTravel = 0
  foldTravel += d
  if (foldTravel > 48) folded.value = true
  else if (foldTravel < -32) folded.value = false
}
function unfold() {
  folded.value = false
  foldTravel = 0
}
watch(
  [() => ui.isCompact.value, elsewhere],
  ([compact, on]) => document.documentElement.style.setProperty('--player-band', on && !compact ? '26px' : '0px'),
  { immediate: true }
)
// Said on the page's root too: what is put on top of everything (toasts, a
// selection's bar) lives outside the shell, and keeps clear of the dock.
watch(
  [() => ui.isCompact.value, dockSize],
  ([compact, size]) => {
    const root = document.documentElement.style
    if (compact) root.setProperty('--dock-h', size['--dock-h'])
    else root.removeProperty('--dock-h')
  },
  { immediate: true }
)
const soundWanted = ref(false)
watch(
  () => ui.soundSheet.value,
  (on) => on && (soundWanted.value = true)
)
// The phone's top bar fills in once the page goes under it.
let scrollRaf = 0
function onMainScroll() {
  if (scrollRaf) return
  scrollRaf = requestAnimationFrame(() => {
    scrollRaf = 0
    ui.mainScroll.value = scroller.value ? scroller.value.scrollTop : 0
    if (ui.isCompact.value) foldWith(ui.mainScroll.value)
  })
}
// Wide again (a tablet turned, a window made bigger): the library is in the
// sidebar, and its phone page is not needed.
watch(
  () => ui.isCompact.value,
  (compact) => {
    if (!compact && route.name === 'YourLibrary') router.replace({ name: 'Home' })
  }
)

// --- Lyrics contribution modal (opened from several places) ---------------
const submitOpen = ref(false)
// The lyrics search, likewise.
const searchOpen = ref(false)
// Listening together (components/room/RoomPanel.vue).
const roomOpen = ref(false)
// A room's code from an invite link, for its door.
const roomInvite = ref('')

// Special days (model/occasions.js): the calendar is read, the computer
// asked where it is, and today's day greeted once, if still to be.
const greetToday = ref(null)
loadCalendar().then(() => {
  if (today.value && shouldGreet(today.value)) greetToday.value = today.value
})
API.region()
  .then((res) => {
    systemRegion.value = (res.data && res.data.system) || ''
  })
  .catch(() => {})
// The splash is drawn before the window: it is told where we are.
watch(region, (code) => code && desktop.setRegion(code))
// YouTube Music's history, into Your stats (model/ytmSync.js).
startYtmSync()

// Once wanted, kept: each dialog's closing animation needs it still there.
const reporting = useReporting()
const onboarding = useOnboarding()
const wanted = reactive({
  shortcuts: false,
  palette: false,
  whatsNew: false,
  report: false,
  editor: false,
  search: false,
  room: false,
  onboarding: false,
  phone: false,
  picker: false,
  pair: false,
  profile: false,
})
watchEffect(() => {
  if (ui.shortcutsOpen.value) wanted.shortcuts = true
  if (ui.paletteOpen.value) wanted.palette = true
  if (whatsNew.value) wanted.whatsNew = true
  if (reporting.dialogOpen.value) wanted.report = true
  if (submitOpen.value) wanted.editor = true
  if (searchOpen.value) wanted.search = true
  if (roomOpen.value) wanted.room = true
  if (onboarding.show.value) wanted.onboarding = true
  if (phoneDialogOpen.value) wanted.phone = true
  if (pickerOpen.value) wanted.picker = true
  if (pairing.value) wanted.pair = true
  if (profileEditorOpen.value) wanted.profile = true
})
async function openSubmit() {
  // Never inside the mini player: the editor needs the room.
  await ensureFullWindow()
  submitOpen.value = true
}
// Back to the song's words (a song's lyrics just published, say).
function showLyrics() {
  if (ui.isCompact.value) {
    ui.lyricsAsked.value = true
    if (route.name !== 'NowPlaying') router.push({ name: 'NowPlaying' })
  } else if (route.name === 'NowPlaying') ui.showPane('lyrics', true)
  else ui.openPanel('lyrics')
}
async function openRoomPanel(e) {
  const code = e && e.detail && typeof e.detail.code === 'string' ? e.detail.code : ''
  if (code) roomInvite.value = code
  await ensureFullWindow()
  roomOpen.value = true
}
// A pair link was opened (dannify://pair/…, or the website's): its code,
// ready to join.
function openPairLink(e) {
  const code = e && e.detail && typeof e.detail.code === 'string' ? e.detail.code : ''
  openPair('join', code)
}
async function openSearch() {
  await ensureFullWindow()
  searchOpen.value = true
}

onMounted(() => {
  if (scroller.value) scroller.value.addEventListener('scroll', onMainScroll, { passive: true })
  // Drawn: a phone's mark makes way for the app (two frames on, so what
  // was drawn is what the mark gives way to).
  requestAnimationFrame(() => requestAnimationFrame(pageShown))
  startOnboarding()
  window.addEventListener('popstate', onPopState)
  window.addEventListener('dannify:open-lyrics-submit', openSubmit)
  window.addEventListener('dannify:open-lyrics-search', openSearch)
  window.addEventListener('dannify:open-room', openRoomPanel)
  window.addEventListener('dannify:open-pair', openPairLink)
  // Your devices: listening for the household, and ready to be played on.
  startDevices()
  // Back into a room this device was in a moment ago (a restart).
  setTimeout(resumeRoom, 2500)
  window.addEventListener('dannify:show-lyrics', showLyrics)
  // Bring back the track that was playing when the app was last closed,
  // cued to where it stopped and paused. Done after mount so the player bar
  // is already on screen when it fills in. After a restart into an update,
  // the music it interrupted plays on. Once the server has said whether
  // Dannify is paused (a moment; never more than half a second), and after
  // the pause if it is.
  firstAnswer(500).then(() => {
    if (gateKind.value) restoreLater = true
    else restorePlayer()
  })
  // Problem reports that could not go before (offline) go now, quietly.
  setTimeout(sendHeldReports, 20000)
  // Your Soundtrack, when it has something to show: a card on Home, or a
  // toast if Home is not where they are (model/storyNudge.js).
  setTimeout(
    () =>
      import('./model/storyNudge').then((m) =>
        m.nudgeStories(new Date(), { onHome: router.currentRoute.value.name === 'Home' })
      ),
    15000
  )
})
onUnmounted(() => {
  window.removeEventListener('popstate', onPopState)
  window.removeEventListener('dannify:open-lyrics-submit', openSubmit)
  window.removeEventListener('dannify:open-lyrics-search', openSearch)
  window.removeEventListener('dannify:open-room', openRoomPanel)
  window.removeEventListener('dannify:open-pair', openPairLink)
  window.removeEventListener('dannify:show-lyrics', showLyrics)
  removeBefore()
  removeAfter()
})
</script>

<style>
.shell {
  --side-w: var(--sidebar-w);
  display: grid;
  height: 100%;
  grid-template-rows: var(--titlebar-h) minmax(0, 1fr) calc(var(--player-h) + var(--player-band, 0px));
  grid-template-columns: var(--side-w) minmax(0, 1fr) auto;
  grid-template-areas:
    'title title title'
    'side center panel'
    'player player player';
  column-gap: var(--gap);
  padding: 0 var(--gap);
}
.shell.is-rail {
  --side-w: var(--rail-w);
}
/* A tablet in the Android app: the page runs under the system's bars, and the
   title bar and the player bar keep clear of them. (Zero everywhere else.) */
.shell:not(.is-compact) {
  padding: var(--inset-top, 0px) calc(var(--gap) + var(--inset-right, 0px)) var(--inset-bottom, 0px)
    calc(var(--gap) + var(--inset-left, 0px));
}
.shell-title {
  grid-area: title;
  margin: 0 calc(var(--gap) * -1);
}
.shell-side {
  grid-area: side;
}
.shell-center {
  grid-area: center;
  position: relative;
  display: flex;
  min-width: 0;
  min-height: 0;
}
.shell-main {
  position: relative;
  flex: 1;
  min-width: 0;
  overflow-x: hidden;
  overflow-y: auto;
  border-radius: var(--radius-panel);
  background: rgb(var(--c-panel));
  outline: none;
  scroll-padding-top: 48px;
  /* Views restore their own scroll position; Chromium's anchoring would
     fight that (and jitter virtualized lists as rows are recycled). */
  overflow-anchor: none;
}
.shell-main.is-immersive {
  overflow: hidden;
  background: #0c0c0e;
}
.shell-panel {
  grid-area: panel;
}
.shell-player {
  grid-area: player;
  margin: 0 calc(var(--gap) * -1);
}

/* --- Phones --------------------------------------------------------------------
   The page runs edge to edge, under a top bar and over a bottom bar that both
   float on it: the top bar fills in once the page goes under it, and the
   bottom one (the mini player, then the places) fades the page out under
   itself. The system's own bars are drawn over too (--inset-*, from the
   Android app; zero elsewhere). */
.shell.is-compact {
  grid-template-rows: minmax(0, 1fr);
  grid-template-columns: minmax(0, 1fr);
  grid-template-areas: 'center';
  column-gap: 0;
  padding: 0 var(--inset-right, 0px) 0 var(--inset-left, 0px);
  background: rgb(var(--c-panel));
  /* Where a page's sticky header stops: under the floating top bar. A
     sticky top is measured inside the page's padding, which already leaves
     the bar's room: 0. The track list's header, made to stop under a
     collection's own 56 px bar (which a phone does not show), comes up by
     that much. */
  --sticky-top: 0px;
  --sticky-shift: -56px;
}
.shell.is-compact .shell-main {
  border-radius: 0;
  padding-top: calc(56px + var(--inset-top, 0px));
  padding-bottom: calc(var(--dock-h) + 8px);
  scroll-padding-top: calc(64px + var(--inset-top, 0px));
  scroll-padding-bottom: var(--dock-h);
}
.shell.is-compact.is-full-view .shell-main {
  padding: 0;
}
.shell.is-compact.is-typing .shell-main {
  padding-bottom: 8px;
}
.shell-phonebar {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  z-index: 30;
}
/* The dock: glass that floats over the page's foot, nothing behind it but the
   page. The places' bar and search sit on its margin; the mini player rides
   over them, and folds into their row when the page is scrolled down. */
.shell-dock {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 30;
  height: var(--dock-h);
  pointer-events: none;
  --away: 0px;
  /* Quick away, long soft landing: the fold, the slide, the places' bar. */
  --dock-ease: cubic-bezier(0.2, 0, 0, 1);
  transition:
    transform 0.2s ease,
    opacity 0.2s ease;
}
.shell-dock.is-away {
  --away: 28px;
}
.shell-dock > * {
  pointer-events: auto;
}
.shell-dock .pnav {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: calc(12px + var(--inset-bottom, 0px));
}
/* Laid where it folds to, and lifted above the places by a slide the GPU
   does on its own: moving its bottom and its height laid the page out again
   on every frame of the fold, and it stuttered. */
.shell-dock .mini {
  position: absolute;
  left: 0;
  right: 0;
  bottom: calc(12px + var(--inset-bottom, 0px));
  transform: translate3d(0, calc(-1 * (64px + 10px + var(--away))), 0);
  transition:
    left 0.4s var(--dock-ease),
    right 0.4s var(--dock-ease),
    transform 0.4s var(--dock-ease),
    background-color 0.6s ease;
}
.shell-dock .dve-root {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: calc(12px + 64px + 6px + var(--inset-bottom, 0px));
  transition: opacity 0.2s ease;
}
/* Folded: [the place you are in] [the song] [search], one row. */
.shell-dock.is-folded .mini {
  left: calc(64px + 8px);
  right: calc(64px + 8px);
  transform: none;
}
.shell-dock.is-folded .dve-root {
  opacity: 0;
  pointer-events: none;
}
/* A phone on its side: the mini player and the places on one row. */
@media (orientation: landscape) and (max-height: 500px) {
  .shell-dock .pnav,
  .shell-dock .mini,
  .shell-dock .dve-root {
    position: relative;
    left: auto;
    right: auto;
    bottom: auto;
    transform: none;
  }
  .shell-dock {
    height: auto;
    padding-bottom: var(--inset-bottom, 0px);
    pointer-events: auto;
  }
  .shell-dock,
  .shell-dock.has-song {
    display: flex;
    align-items: center;
    gap: 4px;
    padding-top: 4px;
    background: rgb(var(--c-panel));
  }
  .shell-dock .mini {
    flex: 1;
    min-width: 0;
    margin-bottom: 0;
  }
  .shell-dock:not(.has-song) .pnav {
    flex: 1;
    width: 100%;
  }
}
/* Typing: the keyboard has the bottom of the screen; the bars step aside. */
.shell.is-typing .shell-dock {
  transform: translateY(100%);
  opacity: 0;
  pointer-events: none;
}

/* The one gate (model/gate.js): while it is up, every layer of the window but
   its own, and a question it asks, is out of sight (and inert). Opacity as
   well as visibility: a layer that says visible inside cannot show through. */
html[data-gate] body > :not(.app-top):not(.dlg-layer) {
  visibility: hidden !important;
  opacity: 0 !important;
}

html.is-col-resizing,
html.is-col-resizing * {
  cursor: ew-resize !important;
  user-select: none !important;
}
</style>
