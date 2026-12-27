import { watch } from 'vue'
import router from '/src/router'
import { desktop, ownerChanged, setCanGoBack, updateNotice } from '/src/desktop/bridge'
import { paused as ownerPaused, switchedOff } from '/src/model/control'
import { usePlayer } from '/src/model/player'
import { useDownloadStats } from '/src/model/downloadStats'
import { useProgressTracker } from '/src/model/download'
import { toast } from '/src/model/toast'
import { openLink } from '/src/model/links'
import { pageFor } from '/src/model/notify'
import { useAccount } from '/src/model/account'
import { queueRow, songVideoId } from '/src/model/tracks'
import { t, currentLocale } from '/src/i18n'
import en from '/src/i18n/locales/en.js'

// Every special day with a greeting of its own.
const OCCASION_IDS = Object.keys(en.occasion).filter((id) => id !== 'national' && en.occasion[id]?.title)

// Wires app state into the desktop: taskbar (or dock) progress while
// downloading, the play/pause/next buttons under the Windows taskbar
// thumbnail, the tray, the Linux media panel (MPRIS), and commands coming
// back from all of them. On Android, the same "now playing" drives the
// phone's media notification, lock screen and headsets.

let installed = false

export function installDesktopIntegration() {
  if (installed) return
  installed = true
  const player = usePlayer()
  const stats = useDownloadStats()

  // A notification clicked that is not a room's (those: model/room/state.js).
  window.addEventListener('dannify:notification-click', (e) => {
    const page = pageFor(e && e.detail && e.detail.tag)
    if (page) router.push(page)
  })

  // Commands from the taskbar buttons, the tray, media keys (Python → JS).
  // "seek:<seconds>" comes from a media panel's timeline.
  window.__dannifyMedia = (cmd) => {
    const text = String(cmd || '')
    if (text.startsWith('seek:')) {
      const at = Number(text.slice(5))
      if (Number.isFinite(at) && at >= 0) player.seek(at)
      return
    }
    // A phone's notification and widget: the heart, shuffle and repeat.
    if (text === 'like') {
      const row = playingRow(player)
      if (row && songVideoId(row)) useAccount().toggleLike(row.raw)
      return
    }
    if (text === 'shuffle:on' || text === 'shuffle:off') {
      player.setShuffle(text === 'shuffle:on')
      return
    }
    if (/^repeat:(off|all|one)$/.test(text)) {
      player.setRepeat(text.slice(7))
      return
    }
    player.mediaCommand(text)
  }

  // Downloads finishing cleanly is the expected outcome and the indicator
  // already shows it, so only a failure is worth interrupting for: that is
  // something the user has to decide about. One summary per batch, when the
  // last of it is done.
  //
  // It used to count every failed row in the list. Failed rows stay there
  // until someone clears or retries them (they even come back after a
  // restart), so once one download had failed, every later batch that
  // went perfectly still ended with "Downloads finished. 1 failed" about
  // the same old song, again and again. Now only a song this session saw
  // queued or downloading and then fail is counted, and counted once.
  const { downloadQueue } = useProgressTracker()
  const inFlight = new Set()
  let failedThisBatch = 0
  watch(
    // Status changes only: progress ticks do not need to wake this up.
    () => downloadQueue.value.map((item) => `${item.song.song_id}:${item.web_status}`).join('|'),
    () => {
      const present = new Set()
      let active = 0
      for (const item of downloadQueue.value) {
        const id = item.song.song_id
        present.add(id)
        if (item.isPending()) {
          active += 1
          inFlight.add(id)
        } else if (inFlight.delete(id) && item.isErrored()) {
          failedThisBatch += 1
        }
      }
      // Rows removed from the list are not coming back to finish.
      for (const id of inFlight) if (!present.has(id)) inFlight.delete(id)
      if (active > 0 || failedThisBatch === 0) return
      const failed = failedThisBatch
      failedThisBatch = 0
      // Already looking at them, retry buttons and all.
      if (router.currentRoute.value.name === 'Library') return
      toast(t('downloads.finishedWithErrors', { failed }), {
        tone: 'error',
        action: {
          label: t('actions.view'),
          run: () => router.push({ name: 'Library' }),
        },
      })
    }
  )

  if (desktop.isAndroid) installAndroid()
  if (!desktop.isDesktop && !desktop.isAndroid) return

  // What is playing: the taskbar's buttons and media panels on a desktop,
  // the media notification and lock screen on a phone.
  let lastPlayback = ''
  watch(
    () => ({
      // The one word for playing, paused or waiting for the sound (player/state.js).
      state: player.playState.value,
      playing: player.playState.value !== 'paused',
      hasTrack: !!player.currentTrack.value,
      title: player.currentTrack.value ? player.currentTrack.value.title : '',
      artist: player.currentTrack.value ? player.currentTrack.value.artist : '',
      // A phone's notification and widget show these too.
      liked: likedNow(player),
      shuffle: !!player.shuffle.value,
      repeat: player.repeatMode.value || 'off',
      // A saved song plays on with songs from the internet switched off by
      // the owner: a phone's notification and widget keep its buttons.
      local: !!player.currentTrack.value && player.currentTrack.value.type === 'local',
      // A live station: no heart and no time for it on a phone's
      // notification and home screen player.
      live: !!player.currentTrack.value && player.currentTrack.value.type === 'radio',
      // For media panels (MPRIS): the rest of what they show.
      ...mediaDetails(player),
      // Tooltips for the taskbar thumbnail buttons, in the UI language.
      labels: {
        prev: t('player.previous'),
        play: t('player.play'),
        pause: t('player.pause'),
        next: t('player.next'),
      },
    }),
    (s) => {
      const key = JSON.stringify(s)
      if (key === lastPlayback) return
      lastPlayback = key
      // Where the song is now: read here, not watched, or every frame of
      // playback would send the whole state again.
      desktop.setPlaybackState({ ...s, position: Number(player.currentTime.value) || 0 })
    },
    { immediate: true }
  )

  // A seek inside the app moves the media panel's timeline too.
  watch(
    () => Math.round(player.currentTime.value / 15),
    () => {
      if (!player.currentTrack.value) return
      const s = JSON.parse(lastPlayback || '{}')
      desktop.setPlaybackState({ ...s, position: Number(player.currentTime.value) || 0 })
    }
  )

  // Songs being saved: the taskbar (or dock) button's bar on a desktop. On a
  // phone, a notification that also keeps them going with the app put away,
  // in the interface's own words.
  let lastProgress = ''
  watch(
    () => [stats.value.active, Math.round(stats.value.percent)],
    ([active, percent]) => {
      if (desktop.isAndroid) {
        const key = active ? `n:${active}:${percent}` : 'none'
        if (key === lastProgress) return
        lastProgress = key
        desktop.setDownloads(
          active ? { active, percent, text: t('downloads.tooltipActive', { active, percent }) } : null
        )
        return
      }
      const key = active ? `n:${percent}` : 'none'
      if (key === lastProgress) return
      lastProgress = key
      desktop.setTaskbarProgress(active ? Math.max(2, percent) / 100 : 0, active ? 'normal' : 'none')
    }
  )

  if (!desktop.isDesktop) return

  // Tray menu strings, in the UI language. Re-sent when the language
  // changes so the notification area never falls back to English. The
  // splash, shown at the next start before this page is, gets its words too.
  watch(
    () => currentLocale.value,
    (lang) => {
      desktop.setTrayLabels({
        nowPlaying: t('tray.nowPlaying'),
        play: t('player.play'),
        pause: t('player.pause'),
        prev: t('player.previous'),
        next: t('player.next'),
        show: t('tray.show'),
        quit: t('tray.quit'),
        hidden: t('tray.hidden'),
      })
      desktop.setSplashWords({
        lang,
        starting: t('common.starting'),
        national: t('occasion.national.title'),
        titles: Object.fromEntries(OCCASION_IDS.map((id) => [id, t(`occasion.${id}.title`)])),
      })
    },
    { immediate: true }
  )
}

// The update notification, tapped: the update, where updates are, and
// under way (Android asks to confirm it).
async function openUpdate() {
  router.push({ name: 'Settings', query: { pane: 'about' } })
  const { useUpdates } = await import('/src/model/updates')
  const updates = useUpdates()
  if (!updates.available.value) await updates.check(true)
  if (updates.available.value) updates.downloadAndInstall()
}

// A message's notification, tapped (android/…/MessageNotice.kt): the same
// event as a desktop notification clicked.
function openNotified(tag) {
  window.dispatchEvent(new CustomEvent('dannify:notification-click', { detail: { tag } }))
}

function playingRow(player) {
  const track = player.currentTrack.value
  return track ? queueRow(track, player.currentIndex.value) : null
}

function likedNow(player) {
  const row = playingRow(player)
  const id = row ? songVideoId(row) : ''
  return !!id && useAccount().isLiked(id)
}

function mediaDetails(player) {
  const track = player.currentTrack.value
  if (!track) return { album: '', cover: '', duration: 0, key: '', next: null }
  const song = track._song || {}
  // The song after this one: the phone's notification offers "next" with it.
  // (Places in the queue: the song is the one at that place.)
  const at = player.upcoming.value && player.upcoming.value[0]
  const coming = at != null ? player.playlist.value[at] : null
  return {
    album: track.album || song.album_name || '',
    // A station's own picture, or one drawn for it as a PNG: an SVG is not
    // something the system's players can show.
    cover: track.type === 'radio' ? `${track.cover}&png=1` : track.cover || song.cover_url || '',
    duration: Math.floor(Number(player.duration.value) || Number(track.duration) || 0),
    key: String(track.id || track.src || song.song_id || ''),
    next: coming ? { title: coming.title || '', artist: coming.artist || '' } : null,
  }
}

// The Android app: links shared to it, and its back button.
function installAndroid() {
  // A Spotify or YouTube link shared to Dannify, or opened with it. The app
  // keeps it until it is taken, so a link shared while the page was still
  // loading is opened once it is up, and only once.
  // And a place in the app asked for from outside it: the notification
  // opens Now Playing, a shortcut its page, the widget plays the song.
  const ROUTES = ['/now-playing', '/search', '/liked', '/library', '/downloads', '/stats']
  const LIBRARY_PAGES = ['/liked', '/library', '/downloads']
  const openShared = () =>
    Promise.all([desktop.takeSharedLink(), desktop.takeRoute()]).then(([link, route]) => {
      if (link) openLink(link)
      // The widget's play, but not while the owner has Dannify paused.
      if (route === 'play') {
        if (!ownerPaused.value) usePlayer().play()
      } else if (route === 'update') openUpdate()
      // A message's notification (bridge.js appNotify), tapped: told as the
      // desktop tells it, with its tag ('room': the rooms open the room).
      else if (route && route.startsWith('notify:')) openNotified(route.slice(7))
      // A shortcut on the home screen player (model/widgetPicks.js).
      else if (route && route.startsWith('pick:')) import('/src/model/widgetPicks').then((m) => m.openPick(route.slice(5)))
      // Name that song from the home screen, Quick Settings or the icon's
      // long press (ListenWidget.kt): the sheet, listening at once.
      else if (route === 'listen') import('/src/model/recognize/shown').then((m) => m.openRecognize())
      // The widget's lyrics button: Now Playing, on its lyrics.
      else if (route === 'lyrics') {
        import('/src/model/ui').then((m) => {
          m.useUi().lyricsAsked.value = true
          router.push('/now-playing')
        })
      } else if (ROUTES.includes(route)) {
        // On a phone, under its own place on the bar (Liked is the
        // Library's), not under whichever place was open.
        if (ui && ui.isCompact.value && LIBRARY_PAGES.includes(route) && ui.tab.value !== 'library') ui.switchTab('library', router)
        router.push(route)
      }
    })
  // The words the app shows outside the page (its notifications, the
  // widget while the owner has Dannify paused), in the interface's language,
  // kept by the app for when there is no page to ask.
  // Watched word by word: some arrive a moment after the page (en-more.js),
  // and a word asked for before then is its key.
  watch(
    () =>
      JSON.stringify({
        lang: currentLocale.value,
        channel: t('update.notifyChannel'),
        // The version and the time are the app's to put in, when it knows them.
        title: t('update.notifyTitle', { version: '{version}' }),
        text: t('update.notifyText'),
        updatedChannel: t('android.updated.channel'),
        updatedTitle: t('android.updated.title', { version: '{version}' }),
        updatedText: t('android.updated.text'),
        messagesChannel: t('android.messagesChannel'),
        paused: t('control.pausedTitle'),
        pausedLine: t('control.pausedLine'),
        leaseTitle: t('control.leaseTitle'),
        offTitle: t('android.hold.offTitle'),
        backAt: t('android.hold.backAt', { time: '{time}' }),
      }),
    (words) => updateNotice.words(JSON.parse(words)),
    { immediate: true }
  )
  // The owner paused Dannify or switched a part off, or ended it: the
  // notification and the home screen's player follow at once.
  watch(
    () => [!!ownerPaused.value, Object.keys(switchedOff.value || {}).sort().join(',')].join('|'),
    () => ownerChanged()
  )
  window.__dannifyOpen = openShared
  openShared()
  // Android closed Dannify as it was allowed to install its updates (it
  // does, from Android 11): the update that was being installed carries on.
  import('/src/model/updates').then((m) => m.takeInstallAfterAllow() && openUpdate())
  // The home screen player's shortcuts, kept current.
  import('/src/model/widgetPicks').then((m) => m.installWidgetPicks())
  // Back: whatever is open closes first (anything Escape closes), then the
  // page goes back. On a phone, by place (model/backStack.js): through the
  // place you are in, then Home as it was left, then out. Home is where an
  // app's back ends; there the app steps aside and the music plays on.
  // The interface's state, when it has come (not at once: the tests that load
  // this have no window to build it on).
  let ui = null
  import('/src/model/ui')
    .then((m) => {
      ui = m.useUi()
      soon()
    })
    .catch(() => {})
  window.__dannifyBack = () => {
    // Behind the gate (model/gate.js: paused, or an update required) there is
    // nothing to step back through: the app steps aside, as on Home.
    if (document.documentElement.dataset.gate) return false
    const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
    ;(document.activeElement || document.body).dispatchEvent(escape)
    if (escape.defaultPrevented) return true
    if (ui && ui.isCompact.value) return ui.goBack(router)
    if (router.currentRoute.value.name === 'Home') return false
    if (window.history.state && window.history.state.back) {
      router.back()
      return true
    }
    // Opened straight on another page (a shared link): back goes Home first.
    router.push({ name: 'Home' })
    return true
  }
  // Whether back is the page's to take, said to the app ahead of time: then,
  // on Home with nothing open, Android's own back takes the app home and its
  // back gesture shows that it will. Anything Escape closes counts as open.
  const OPEN = '.cm-layer, [role="dialog"], [aria-modal="true"], .snd-layer'
  let pending = 0
  const sayBack = () => {
    pending = 0
    if (document.documentElement.dataset.gate) return setCanGoBack(false)
    const open = !!document.querySelector(OPEN)
    setCanGoBack(open || (ui && ui.isCompact.value ? !ui.atStart() : router.currentRoute.value.name !== 'Home'))
  }
  const soon = () => {
    if (!pending) pending = requestAnimationFrame(sayBack)
  }
  new MutationObserver(soon).observe(document.body, { childList: true, subtree: true })
  // The gate going up or down (model/gate.js) says it on the page's root.
  new MutationObserver(soon).observe(document.documentElement, { attributes: true, attributeFilter: ['data-gate'] })
  router.afterEach(soon)
  soon()
}
