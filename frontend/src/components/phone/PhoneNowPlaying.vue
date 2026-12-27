<template>
  <!-- Now Playing on a phone: one screen, no scrolling. The artwork in the
       middle gives way to the words or the queue, in place, from the row of
       buttons at the foot; the song's controls never move. The words show
       only when asked for. Dragged down by its top, it goes. -->
  <div
    class="pnp"
    :class="{
      'is-tinted': !!tone,
      'is-dragging': sheet.on,
      [`is-${mode}`]: true,
      'is-immersive': immersive,
      'is-resting': cur && !player.isPlaying.value,
    }"
    :style="[toneVars, sheetStyle]"
    @pointerdown.capture="wake"
  >
    <div class="pnp-bg" aria-hidden="true">
      <!-- The cover, small and blurred to its colours, filling the screen. -->
      <Transition name="pnp-cloud">
        <CoverCloud v-if="cur && cur.cover" :key="songKey" :src="cur.cover" class="pnp-cloud" />
      </Transition>
      <div class="pnp-scrim" />
    </div>

    <EmptyState
      v-if="!cur"
      class="pnp-empty"
      icon="ph:music-notes"
      :title="t('player.nothingPlaying')"
      :text="t('player.emptyHint')"
    >
      <button class="btn-accent btn-pill" @click="close">{{ t('nav.browse') }}</button>
    </EmptyState>

    <div
      v-else
      class="pnp-main"
      @pointerdown="gDown"
      @pointermove="gMove"
      @pointerup="gUp"
      @pointercancel="gCancel"
    >
      <header class="pnp-head">
        <button class="pnp-icon" :aria-label="t('common.close')" @click="close">
          <Icon icon="ph:caret-down-bold" class="h-6 w-6" />
        </button>
        <!-- Where the music comes from, Spotify's way ("Playing from
             playlist"), and a tap goes back there; otherwise the album. -->
        <!-- Playing on another device: where, and a tap chooses again. -->
        <button v-if="player.remote.value" class="pnp-from is-link" @click="openPicker()">
          <p class="pnp-from-label">{{ t('devices.title') }}</p>
          <p class="pnp-from-name is-elsewhere">{{ t('devices.playingOn', { name: player.remoteName.value }) }}</p>
        </button>
        <button v-else-if="from && mode === 'art'" class="pnp-from is-link" @click="goFrom">
          <p class="pnp-from-label">{{ fromLabel }}</p>
          <p class="pnp-from-name">{{ fromName }}</p>
        </button>
        <div v-else class="pnp-from">
          <p class="pnp-from-label">{{ modeLabel }}</p>
          <p v-if="row && row.album" class="pnp-from-name">{{ row.album }}</p>
        </div>
        <button class="pnp-icon" :aria-label="t('actions.more')" @click="onMore">
          <Icon icon="ph:dots-three-vertical-bold" class="h-6 w-6" />
        </button>
      </header>

      <!-- The middle: the cover, or in its place the words or the queue. -->
      <section class="pnp-stage">
        <Transition name="pnp-swap" mode="out-in">
          <div v-if="mode === 'art'" key="art" class="pnp-art-zone">
            <div
              class="pnp-art np-cover-wrap"
              :class="{ 'is-resting': !player.isPlaying.value }"
              :style="artStyle"
              @contextmenu="onMenu"
            >
              <CoverImage :key="songKey" :src="cur.cover" radius="lg" class="pnp-cover" eager />
              <span v-if="player.isBuffering.value" class="pnp-busy"><span class="spinner h-8 w-8 text-white" /></span>
              <span v-if="hearts" :key="hearts" class="pnp-heart" aria-hidden="true">
                <Icon icon="ph:heart-fill" />
              </span>
            </div>
          </div>
          <div v-else-if="mode === 'lyrics'" key="lyrics" class="pnp-panel">
            <LyricsView large class="pnp-lyrics" />
            <!-- Its tools once there are words: before, the empty card has its own. -->
            <LyricsToolbar v-if="lyricTools.hasLines.value || lyricTools.plain.value" bar class="pnp-lyrics-tools" />
          </div>
          <div v-else key="queue" class="pnp-panel">
            <QueueList class="pnp-queue" />
          </div>
        </Transition>
      </section>

      <div class="pnp-controls">
      <div class="pnp-controls-in">
      <!-- The song: big under the cover, small beside it otherwise. -->
      <div class="pnp-meta" :class="{ 'is-small': mode !== 'art' }">
        <CoverImage v-if="mode !== 'art'" :src="cur.cover" :size="48" radius="sm" class="pnp-thumb" @click="mode = 'art'" />
        <div :key="songKey" class="pnp-words">
          <h1 class="pnp-title">{{ cur.title }}</h1>
          <p class="pnp-artist"><ArtistLinks :artists="row ? row.artists : []" /></p>
        </div>
        <SaveSongButton :row="row" class="pnp-square" icon-class="h-6 w-6" />
        <button
          v-if="videoId"
          class="pnp-square"
          :class="{ 'is-on': liked }"
          :aria-label="liked ? t('account.removeFromLiked') : t('account.addToLiked')"
          :aria-pressed="liked"
          @click="like"
        >
          <Icon :icon="liked ? 'ph:heart-fill' : 'ph:heart'" class="h-6 w-6" />
        </button>
        <button
          v-if="isStation"
          class="pnp-square"
          :class="{ 'is-on': stationFav }"
          :aria-label="stationFav ? t('radio.removeFavourite') : t('radio.addFavourite')"
          :aria-pressed="stationFav"
          @click="toggleStationFav"
        >
          <Icon :icon="stationFav ? 'ph:heart-fill' : 'ph:heart'" class="h-6 w-6" />
        </button>
      </div>

      <!-- A live station: no line to move along, only that it is live, and
           what it is (where, what it plays, how it sounds). -->
      <div v-if="isStation" class="pnp-live">
        <p class="pnp-live-row">
          <span class="pnp-live-badge">{{ t('radio.live') }}</span>
          <span class="pnp-live-name">{{ shortName(cur.station.name) }}</span>
        </p>
        <p v-if="stationLine" class="pnp-live-facts">{{ stationLine }}</p>
      </div>
      <div v-else class="pnp-seek">
        <!-- Dragging: the words sung at that point, over the bar. -->
        <Transition name="pnp-scrub">
          <p v-if="scrubLine" class="pnp-scrub-line" dir="auto">{{ scrubLine }}</p>
        </Transition>
        <RangeSlider
          :value="player.progressPct.value / 100"
          :live="false"
          :disabled="!player.duration.value"
          :step="5 / Math.max(1, player.duration.value)"
          :label="t('player.seek')"
          :tooltip="(r) => formatTime(r * (player.duration.value || 0))"
          @change="(r) => player.seekRatio(r)"
          @scrub="onScrub"
        />
        <div class="pnp-times">
          <span>{{ formatTime(player.currentTime.value) }}</span>
          <span>{{ formatTime(player.duration.value) }}</span>
        </div>
      </div>

      <div class="pnp-transport">
        <button class="pnp-tool pnp-side" :class="{ 'is-on': player.shuffle.value }" :aria-pressed="player.shuffle.value" :aria-label="player.shuffle.value ? t('player.shuffleOn') : t('player.shuffleOff')" @click="toggleShuffle">
          <Icon icon="ph:shuffle-bold" />
        </button>
        <button class="pnp-round" :aria-label="t('player.previous')" @click="step('prev')">
          <Icon icon="ph:skip-back-fill" class="pnp-skip-icon" />
        </button>
        <button
          class="pnp-play"
          :aria-label="loading ? t('player.loadingSong') : player.isPlaying.value ? t('player.pause') : t('player.play')"
          :aria-busy="loading ? 'true' : undefined"
          @click="toggle"
        >
          <!-- On its way: said in the button itself, where a second press
               would otherwise go, whichever of the cover, the words or the
               queue is showing. -->
          <span v-if="loading" class="spinner h-8 w-8" />
          <PlayPauseIcon v-else :playing="player.isPlaying.value" class="pnp-play-icon" />
        </button>
        <button class="pnp-round" :aria-label="t('player.next')" @click="step('next')">
          <Icon icon="ph:skip-forward-fill" class="pnp-skip-icon" />
        </button>
        <button class="pnp-tool pnp-side" :class="{ 'is-on': player.repeatMode.value !== 'off' }" :aria-pressed="player.repeatMode.value !== 'off'" :aria-label="repeatTitle" @click="cycleRepeat">
          <Icon :icon="player.repeatMode.value === 'one' ? 'ph:repeat-once-bold' : 'ph:repeat-bold'" />
        </button>
      </div>

      <!-- The tabs: the queue and the words take the cover's place; the
           rest are switches, lit while on. -->
      <nav class="pnp-tools" :aria-label="t('player.title')">
        <button class="pnp-tool" :class="{ 'is-on': mode === 'queue' }" :aria-pressed="mode === 'queue'" :aria-label="t('player.queue')" @click="toggleMode('queue')">
          <Icon icon="ph:queue-bold" />
        </button>
        <button v-if="!isStation" class="pnp-tool" :class="{ 'is-on': mode === 'lyrics' }" :aria-pressed="mode === 'lyrics'" :aria-label="t('lyrics.title')" @click="toggleMode('lyrics')">
          <Icon icon="ph:microphone-stage-bold" />
        </button>
        <button class="pnp-tool" :class="{ 'is-on': sleep.on.value }" :aria-pressed="sleep.on.value" :aria-label="sleep.title.value" @click="onSleep">
          <Icon :icon="sleep.on.value ? 'ph:moon-fill' : 'ph:moon-bold'" />
          <span v-if="sleep.left.value" class="pnp-tool-badge">{{ sleep.left.value }}</span>
        </button>
        <button class="pnp-tool" :class="{ 'is-on': player.eq.value.on }" :aria-label="t('sound.title')" @click="ui.soundSheet.value = true">
          <Icon icon="ph:sliders-horizontal-bold" />
        </button>
        <button
          v-if="!isStation"
          class="pnp-tool"
          :class="{ 'is-on': inRoom }"
          :aria-pressed="inRoom"
          :aria-label="t('rooms.title')"
          @click="openRoom('', unreadBadge ? 'chat' : '')"
        >
          <Icon :icon="inRoom ? 'ph:users-three-fill' : 'ph:users-three-bold'" />
          <span v-if="unreadBadge" class="pnp-tool-badge" :aria-label="t('rooms.newMessages', { count: unreadBadge })">{{
            unreadBadge > 9 ? '9+' : unreadBadge
          }}</span>
          <span v-else-if="inRoom && listening > 1" class="pnp-tool-badge">{{ listening }}</span>
        </button>
        <!-- Your devices: where music plays. -->
        <button
          v-if="devicesShown && !isStation"
          class="pnp-tool"
          :class="{ 'is-on': player.remote.value }"
          :aria-pressed="player.remote.value"
          :aria-label="player.remote.value ? t('devices.playingOn', { name: player.remoteName.value }) : t('devices.title')"
          @click="openDevices"
        >
          <Icon :icon="player.remote.value ? 'ph:speaker-hifi-fill' : 'ph:devices-bold'" />
        </button>
      </nav>
      </div>
      </div>
      <!-- The words have the screen: a handle brings the controls back. -->
      <button v-if="immersive" class="pnp-wake" :aria-label="t('player.showControls')" @click="wake">
        <span />
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { Icon } from '@iconify/vue'
import { inRoom, listening, openRoom, unreadBadge } from '/src/model/room/state'
import { formatTime } from '/src/model/player'
import { useShownPlayer } from '/src/model/devices/view'
import { openPicker, shownOn as devicesShown } from '/src/model/devices/state'
import { useAccount } from '/src/model/account'
import { useUi } from '/src/model/ui'
import { queueRow, trackMenu, songVideoId } from '/src/model/tracks'
import { openContextMenu } from '/src/model/contextMenu'
import { closeNowPlaying } from '/src/model/nowPlaying'
import router from '/src/router'
import { coverTone } from '/src/model/artAccent'
import { useSleepTimer } from '/src/model/sleepTimer'
import { favourites, isFavourite, toggleFavourite } from '/src/model/radio/saved'
import { factsLine, shortName } from '/src/model/radio/catalog'
import { useLyricsTools } from '/src/model/lyrics/useLyricsTools'
import { haptic, keepScreenOn, barsOver } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'
import CoverImage from '/src/components/ui/CoverImage.vue'
import CoverCloud from '/src/components/phone/CoverCloud.vue'
import PlayPauseIcon from '/src/components/ui/PlayPauseIcon.vue'
import ArtistLinks from '/src/components/ui/ArtistLinks.vue'
import RangeSlider from '/src/components/ui/RangeSlider.vue'
import EmptyState from '/src/components/ui/EmptyState.vue'
import SaveSongButton from '/src/components/ui/SaveSongButton.vue'
import LyricsView from '/src/components/lyrics/LyricsView.vue'
import LyricsToolbar from '/src/components/lyrics/LyricsToolbar.vue'
import QueueList from '/src/components/shell/QueueList.vue'

const { t, locale } = useI18n()
// The player as shown: another device's, while this one controls it.
const player = useShownPlayer()
const account = useAccount()
const ui = useUi()
const lyricTools = useLyricsTools()
const sleep = useSleepTimer()

const cur = computed(() => player.currentTrack.value)
const songKey = computed(() => {
  const c = cur.value
  return c ? c.video_id || c.file || c.url || c.title || '' : ''
})
const row = computed(() => (cur.value ? queueRow(cur.value, player.currentIndex.value) : null))
const videoId = computed(() => (row.value ? songVideoId(row.value) : ''))
// A live station is not a song: no words, no seeking, no room or other
// device to send it to; its heart keeps it as a favourite.
const isStation = computed(() => !!cur.value && cur.value.type === 'radio')
const stationFav = computed(() => {
  void favourites.value
  return isStation.value && isFavourite(cur.value.station.uuid)
})
const stationLine = computed(() => (isStation.value ? factsLine(cur.value.station, locale.value) : ''))
function toggleStationFav() {
  haptic('tap')
  toggleFavourite(cur.value.station)
}
watch(isStation, (on) => {
  if (on && mode.value === 'lyrics') mode.value = 'art'
})
const liked = computed(() => account.isLiked(videoId.value))
const tone = computed(() => coverTone.value)
const toneVars = computed(() => (tone.value ? { '--tone': tone.value.deep, '--tone-glow': tone.value.glow } : null))

// What the middle shows: the cover ('art'), the words, or the queue. The
// words never on their own: only when the button is pressed.
const mode = ref('art')
// A song asked to play and not sounding yet.
const loading = computed(() => player.isBuffering.value)
// Asked for from elsewhere (lyrics just published): the words, open.
watch(
  () => ui.lyricsAsked.value,
  (asked) => {
    if (!asked) return
    mode.value = 'lyrics'
    ui.lyricsAsked.value = false
  },
  { immediate: true }
)
function toggleMode(m) {
  mode.value = mode.value === m ? 'art' : m
  haptic('tap')
}
const from = computed(() => player.playingFrom.value)
function openDevices() {
  haptic('tap')
  openPicker()
}
const FROM_LABELS = {
  playlist: 'player.fromPlaylist',
  album: 'player.fromAlbum',
  artist: 'player.fromArtist',
  search: 'player.fromSearch',
  radio: 'player.fromRadio',
}
// Nothing said of where it came from (a song brought back, or another device's).
const fromLabel = computed(() => t(FROM_LABELS[from.value && from.value.kind] || 'player.fromHere'))
const fromName = computed(() => {
  const f = from.value
  if (!f) return ''
  return f.kind === 'search' ? `“${f.name}”` : f.name
})
async function goFrom() {
  const path = from.value && from.value.path
  if (!path) return
  haptic('tap')
  await closeNowPlaying()
  // Back where it came from already, or there now.
  if (router.currentRoute.value.fullPath !== path) router.push(path)
}
const modeLabel = computed(() =>
  mode.value === 'lyrics' ? t('lyrics.title') : mode.value === 'queue' ? t('player.queue') : t('player.nowPlaying')
)
// The screen stays on while the words are up and sung along to.
watch(
  () => mode.value === 'lyrics' && player.isPlaying.value,
  (on) => keepScreenOn(on),
  { immediate: true }
)
onBeforeUnmount(() => keepScreenOn(false))
// Tinted by the cover, the screen is dark under the system's bars whatever
// the theme: their icons are drawn light.
watch(
  () => !!tone.value,
  (dark) => barsOver(dark ? 'dark' : ''),
  { immediate: true }
)
onBeforeUnmount(() => barsOver(''))

const repeatTitle = computed(() =>
  player.repeatMode.value === 'one'
    ? t('player.repeatOne')
    : player.repeatMode.value === 'all'
      ? t('player.repeatAll')
      : t('player.repeatOff')
)

function toggleShuffle() {
  player.toggleShuffle()
  haptic(player.shuffle.value ? 'toggle-on' : 'toggle-off')
}
function cycleRepeat() {
  player.cycleRepeat()
  haptic(player.repeatMode.value === 'off' ? 'toggle-off' : 'toggle-on')
}

const hearts = ref(0)
function like() {
  if (!row.value) return
  const was = liked.value
  account.toggleLike(row.value.raw)
  haptic(was ? 'toggle-off' : 'like')
}

function close() {
  closeNowPlaying()
}
function toggle() {
  haptic(player.isPlaying.value ? 'pause' : 'play')
  player.toggle()
}
function step(way) {
  haptic('next')
  if (way === 'next') player.next()
  else player.prev()
}

// Dragging the bar: a light tick at every tenth of the song, and the line of
// words sung at the point under the finger.
const scrub = ref(null)
let scrubTenth = -1
function onScrub(ratio) {
  scrub.value = ratio
  if (ratio == null) {
    scrubTenth = -1
    return
  }
  const tenth = Math.floor(ratio * 10)
  if (scrubTenth >= 0 && tenth !== scrubTenth) haptic(tenth === 0 || tenth === 10 ? 'confirm' : 'tick')
  scrubTenth = tenth
}
const scrubLine = computed(() => {
  if (scrub.value == null) return ''
  const lines = player.lyricsLines.value || []
  const at = scrub.value * (player.duration.value || 0)
  let found = ''
  for (const line of lines) {
    if (line.time > at) break
    found = line.text || ''
  }
  return found
})

// With synced words up and the song playing, the controls step aside after
// five seconds untouched and the words have the screen; a touch brings them
// back (OpenTune's "lyrics take the screen").
const IMMERSE_AFTER = 5000
const immersive = ref(false)
let immerseTimer = 0
// Never while the Timing or Versions card is open: that is being worked with.
const canImmerse = computed(
  () =>
    mode.value === 'lyrics' &&
    player.isPlaying.value &&
    lyricTools.hasLines.value &&
    !ui.lyricsSyncOpen.value &&
    !lyricTools.versionsOpen.value
)
function arm() {
  clearTimeout(immerseTimer)
  immerseTimer = 0
  if (canImmerse.value) immerseTimer = setTimeout(() => (immersive.value = true), IMMERSE_AFTER)
}
function wake() {
  if (immersive.value) immersive.value = false
  arm()
}
watch(canImmerse, (can) => {
  if (!can) immersive.value = false
  arm()
})
onBeforeUnmount(() => clearTimeout(immerseTimer))
function onMenu(e) {
  if (row.value) openContextMenu(e, trackMenu([row.value], { queue: true, playing: true }))
}
function onMore(e) {
  if (row.value) openContextMenu(e, trackMenu([row.value], { queue: true, playing: true }), { anchor: true })
}
function onSleep(e) {
  openContextMenu(e, sleep.items(), { anchor: true })
}

// --- Fingers ---------------------------------------------------------------------
// Down from the top or the cover: the whole screen follows, and goes if let
// go far or fast enough. Up from the cover: the words. Sideways on the cover:
// the song changes. Two taps on the cover: liked. (The words and the queue
// scroll themselves.)
const sheet = reactive({ on: false, dy: 0 })
const art = reactive({ dx: 0 })
const sheetStyle = computed(() => (sheet.dy ? { transform: `translateY(${sheet.dy}px)` } : null))
const artStyle = computed(() => (art.dx ? { transform: `translateX(${art.dx}px)`, transition: 'none' } : null))
const EDGE = 24
let g = null
let lastTap = 0

function gDown(e) {
  if (e.button > 0 || e.target.closest('button, a, .rs, .pnp-panel')) return
  if (e.clientX < EDGE || e.clientX > window.innerWidth - EDGE) return
  g = {
    id: e.pointerId,
    x: e.clientX,
    y: e.clientY,
    t: performance.now(),
    axis: '',
    onArt: !!e.target.closest('.pnp-art-zone'),
  }
}
function gMove(e) {
  if (!g || e.pointerId !== g.id) return
  const dx = e.clientX - g.x
  const dy = e.clientY - g.y
  if (!g.axis) {
    if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return
    g.axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y'
    e.currentTarget.setPointerCapture && e.currentTarget.setPointerCapture(e.pointerId)
  }
  if (g.axis === 'x' && g.onArt) {
    art.dx = dx
  } else if (g.axis === 'y' && dy > 0) {
    sheet.on = true
    sheet.dy = dy
  }
}
function gUp(e) {
  if (!g || e.pointerId !== g.id) return
  const dx = e.clientX - g.x
  const dy = e.clientY - g.y
  const ms = Math.max(1, performance.now() - g.t)
  if (g.axis === 'x' && g.onArt) {
    if (Math.abs(dx) > window.innerWidth * 0.28 || (Math.abs(dx) / ms > 0.5 && Math.abs(dx) > 30)) {
      haptic('threshold')
      if (dx < 0) player.next()
      else player.prev()
    }
  } else if (g.axis === 'y' && g.onArt && dy < -64) {
    // Up from the cover: the words take its place (OpenTune's way).
    haptic('tick')
    mode.value = 'lyrics'
  } else if (g.axis === 'y' && sheet.on) {
    if (dy > window.innerHeight * 0.22 || (dy / ms > 0.8 && dy > 40)) {
      haptic('gesture-end')
      g = null
      // Off the bottom, then gone.
      sheet.on = false
      sheet.dy = window.innerHeight
      setTimeout(close, 160)
      return
    }
  } else if (!g.axis && g.onArt) {
    const now = performance.now()
    if (now - lastTap < 320 && videoId.value) {
      if (!liked.value) like()
      hearts.value++
      lastTap = 0
    } else {
      lastTap = now
    }
  }
  gCancel()
}
function gCancel() {
  g = null
  sheet.on = false
  if (sheet.dy < window.innerHeight) sheet.dy = 0
  art.dx = 0
}

// Back (Android's, or Escape): out of the words or the queue first.
function onKey(e) {
  if (e.key !== 'Escape' || mode.value === 'art') return
  e.preventDefault()
  e.stopPropagation()
  mode.value = 'art'
}
onMounted(() => window.addEventListener('keydown', onKey, true))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey, true))
</script>

<style scoped>
.pnp {
  --tone: var(--c-raised);
  --tone-glow: var(--c-elev);
  position: relative;
  height: 100%;
  overflow: hidden;
  color: rgb(var(--c-fg));
  background: rgb(var(--c-panel));
  animation: pnp-in 0.38s cubic-bezier(0.05, 0.7, 0.1, 1) both;
  transition: transform 0.24s cubic-bezier(0.2, 0, 0, 1);
  /* Grown out of the mini player as one card (index.css). */
  view-transition-name: np-card;
}
/* Where the browser carries the card from the mini player, it is the
   arrival: no rise of its own on top of it. */
@supports (view-transition-name: a) {
  .pnp {
    animation: none;
  }
}
.pnp.is-dragging {
  transition: none;
}
@keyframes pnp-in {
  from {
    transform: translateY(14%);
    opacity: 0.4;
  }
}
.pnp.is-tinted {
  --c-fg: 255 255 255;
  --c-tint: 255 255 255;
  color: #fff;
}
.pnp-bg {
  position: absolute;
  inset: 0;
  overflow: hidden;
  background:
    radial-gradient(120% 55% at 50% 0%, rgb(var(--tone-glow) / 0.5), transparent 70%),
    linear-gradient(180deg, rgb(var(--tone)) 0%, rgb(var(--tone)) 45%, rgb(var(--c-panel)) 100%);
  transition: background 0.6s ease;
}
[data-mode='light'] .pnp.is-tinted .pnp-bg {
  background:
    radial-gradient(120% 55% at 50% 0%, rgb(var(--tone-glow) / 0.5), transparent 70%),
    linear-gradient(180deg, rgb(var(--tone)) 0%, rgb(var(--tone)) 45%, rgb(18 18 21) 100%);
}
/* The cover's colours: the picture, small, grown past the screen's edges and
   blurred until only its colours are left. Laid once; a song changes it with
   a slow cross-fade. */
.pnp-cloud {
  position: absolute;
  left: -30%;
  top: -20%;
  width: 160%;
  height: 140%;
  opacity: 0.85;
  transform: translateZ(0);
}
/* A cover with no colour of its own (black and white, greys): its picture
   still gives the screen a soft wash, lighter, under the page's own words. */
.pnp:not(.is-tinted) .pnp-cloud {
  opacity: 0.38;
}
/* In a dark look a pale cover (white, light grey) washed the whole player
   grey, the lyrics' grey lines on grey: there it stays a dim shadow. */
html[data-mode='dark'] .pnp:not(.is-tinted) .pnp-cloud {
  opacity: 0.12;
}
.pnp-cloud-enter-active,
.pnp-cloud-leave-active {
  transition: opacity 0.9s ease;
}
.pnp-cloud-enter-from,
.pnp-cloud-leave-to {
  opacity: 0;
}
/* Darker towards the foot, where the controls are. */
.pnp-scrim {
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg, rgb(0 0 0 / 0.14) 0%, rgb(0 0 0 / 0.3) 50%, rgb(0 0 0 / 0.58) 100%);
}
.pnp:not(.is-tinted) .pnp-scrim {
  display: none;
}
.pnp-empty {
  position: relative;
  padding-top: calc(80px + var(--inset-top, 0px));
}

/* One screen: the top, the middle that takes what is left, then the song
   and its controls, all a hand's width, centred on a tablet. */
.pnp-main {
  position: relative;
  display: flex;
  flex-direction: column;
  height: 100%;
  max-width: 620px;
  margin: 0 auto;
  padding: calc(var(--inset-top, 0px) + 4px) 20px calc(var(--inset-bottom, 0px) + 14px);
  touch-action: none;
}
.pnp-head {
  display: flex;
  align-items: center;
  gap: 4px;
  height: 56px;
  flex-shrink: 0;
  margin: 0 -12px;
}
.pnp-from {
  flex: 1;
  min-width: 0;
  text-align: center;
}
.pnp-from.is-link {
  border-radius: 12px;
  padding: 2px 6px;
}
.pnp-from.is-link:active {
  background: rgb(255 255 255 / 0.08);
}
.pnp-from-label {
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: rgb(var(--c-fg) / 0.72);
}
.pnp-from-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
  font-weight: 700;
}
.pnp-icon {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  flex-shrink: 0;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.9);
  touch-action: manipulation;
}
.pnp-icon:active {
  background: rgb(var(--c-tint) / 0.12);
}

/* --- The middle ------------------------------------------------------------------ */
.pnp-stage {
  position: relative;
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  min-height: 0;
  margin: 4px 0 12px;
}
.pnp-art-zone {
  display: grid;
  place-items: center;
  flex: 1;
  min-height: 0;
}
.pnp-art {
  position: relative;
  /* Square, as big as the room allows either way. */
  width: min(100%, 100cqh, 480px);
  aspect-ratio: 1;
  max-height: 100%;
  border-radius: 28px;
  /* Paused, it eases back and settles with a little give. */
  transition:
    transform 0.6s cubic-bezier(0.34, 1.4, 0.64, 1),
    filter 0.45s ease;
}
.pnp-art-zone {
  container-type: size;
}
.pnp-art.is-resting {
  transform: scale(0.86);
}
/* A moving cover: while the song plays the picture drifts slowly inside its
   frame, a little larger than it, and holds still where it is on pause. */
.pnp-cover :deep(img) {
  animation: pnp-living 26s ease-in-out infinite alternate;
  transform-origin: 50% 50%;
}
.pnp-art.is-resting .pnp-cover :deep(img) {
  animation-play-state: paused;
}
@keyframes pnp-living {
  0% {
    transform: scale(1.05) translate(-1.2%, -0.8%);
  }
  50% {
    transform: scale(1.09) translate(1%, 1.2%);
  }
  100% {
    transform: scale(1.06) translate(1.4%, -1%);
  }
}
@media (prefers-reduced-motion: reduce) {
  .pnp-cover :deep(img) {
    animation: none;
  }
}
.pnp-cover {
  width: 100%;
  height: 100%;
  border-radius: 28px;
  overflow: hidden;
  box-shadow:
    0 28px 60px rgb(0 0 0 / 0.45),
    0 8px 18px rgb(0 0 0 / 0.25);
}
.pnp-busy {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  border-radius: 28px;
  background: rgb(0 0 0 / 0.35);
}
.pnp-heart {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  color: #fff;
  pointer-events: none;
  animation: pnp-heart 0.8s cubic-bezier(0.2, 0.9, 0.2, 1) both;
}
.pnp-heart :deep(svg) {
  width: 30%;
  height: 30%;
  filter: drop-shadow(0 6px 18px rgb(0 0 0 / 0.45));
}
@keyframes pnp-heart {
  0% {
    opacity: 0;
    transform: scale(0.4);
  }
  25% {
    opacity: 1;
    transform: scale(1.1);
  }
  70% {
    opacity: 1;
    transform: scale(1);
  }
  100% {
    opacity: 0;
    transform: scale(1.05);
  }
}
.pnp-panel {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  /* The lyrics toolbar sizes itself against this. */
  container: lyricsbar / inline-size;
}
.pnp-lyrics {
  flex: 1;
  min-height: 0;
  margin: 0 -8px;
}
.pnp-lyrics :deep(.synced-scroll),
.pnp-lyrics :deep(.plain-scroll) {
  padding-left: 8px !important;
  padding-right: 8px;
}
.pnp-lyrics-tools {
  flex-shrink: 0;
  color: rgb(var(--c-fg));
}
.pnp-queue {
  flex: 1;
  min-height: 0;
  margin: 0 -8px;
  border-radius: 16px;
  background: rgb(0 0 0 / 0.18);
}
.pnp:not(.is-tinted) .pnp-queue {
  background: rgb(var(--c-raised));
}
.pnp-swap-enter-active,
.pnp-swap-leave-active {
  transition:
    opacity 0.18s ease,
    transform 0.22s cubic-bezier(0.2, 0, 0, 1);
}
.pnp-swap-enter-from {
  opacity: 0;
  transform: translateY(10px) scale(0.98);
}
.pnp-swap-leave-to {
  opacity: 0;
}

/* --- The song ---------------------------------------------------------------------- */
.pnp-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.pnp-thumb {
  width: 48px;
  height: 48px;
  flex-shrink: 0;
  margin-right: 4px;
}
.pnp-words {
  flex: 1;
  min-width: 0;
  animation: pnp-words-in 0.35s var(--ease-out) both;
}
@keyframes pnp-words-in {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
}
.pnp-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 22px;
  font-weight: 800;
  letter-spacing: -0.015em;
  line-height: 1.25;
}
.pnp-artist {
  /* A thumb's height around the names, in room the cut-off line leaves for it. */
  margin: -13px 0 -15px;
  padding-block: 15px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 15px;
  color: rgb(var(--c-fg) / 0.72);
}
.pnp-artist :deep(.link)::before {
  inset: -15px -6px;
}
.pnp-meta.is-small .pnp-title {
  font-size: 16px;
}
.pnp-meta.is-small .pnp-artist {
  font-size: 13.5px;
}
/* Round panes of glass beside the song's name. */
.pnp-square {
  display: grid;
  place-items: center;
  width: 52px;
  height: 52px;
  flex-shrink: 0;
  border-radius: 50%;
  background: rgb(var(--c-tint) / 0.14);
  -webkit-backdrop-filter: blur(16px);
  backdrop-filter: blur(16px);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg));
  touch-action: manipulation;
  transition:
    transform 0.35s cubic-bezier(0.3, 1.5, 0.5, 1),
    background-color 0.2s ease;
}
.pnp-square:active {
  background: rgb(var(--c-tint) / 0.22);
  transform: scale(0.9);
}
.pnp-square.is-on {
  background: rgb(var(--c-fg));
  color: rgb(var(--tone));
}
.pnp:not(.is-tinted) .pnp-square.is-on {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}

.pnp-seek {
  position: relative;
  flex-shrink: 0;
  margin-top: 10px;
}
.pnp-scrub-line {
  position: absolute;
  left: 0;
  right: 0;
  bottom: calc(100% + 6px);
  z-index: 2;
  overflow: hidden;
  padding: 8px 14px;
  border-radius: 14px;
  background: rgb(0 0 0 / 0.55);
  -webkit-backdrop-filter: blur(14px);
  backdrop-filter: blur(14px);
  color: #fff;
  font-size: 15px;
  font-weight: 700;
  text-align: center;
  text-overflow: ellipsis;
  white-space: nowrap;
  pointer-events: none;
}
.pnp-scrub-enter-active,
.pnp-scrub-leave-active {
  transition:
    opacity 0.18s ease,
    transform 0.18s ease;
}
.pnp-scrub-enter-from,
.pnp-scrub-leave-to {
  opacity: 0;
  transform: translateY(6px);
}
/* A thumb's whole height to land on, with the bar as thin as ever and nothing
   around it moved: the extra room reaches into the margins. */
.pnp-seek :deep(.rs) {
  height: 48px;
  margin-block: -4px;
}
.pnp-seek :deep(.rs-track) {
  height: 6px;
  transition: height 0.2s ease;
}
.pnp-seek :deep(.rs:active .rs-track) {
  height: 12px;
}
/* The time under the finger: dark glass, readable on any cover and in any theme. */
.pnp-seek :deep(.rs-tip) {
  background: rgb(0 0 0 / 0.6);
  color: #fff;
  font-size: 12.5px;
  -webkit-backdrop-filter: blur(12px);
  backdrop-filter: blur(12px);
}
.pnp-seek :deep(.rs-fill) {
  background: rgb(var(--c-fg));
}
.pnp-live {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
  min-height: 52px;
  margin-top: 10px;
}
.pnp-live-row {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  max-width: 100%;
}
.pnp-live-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13.5px;
  font-weight: 650;
  color: rgb(var(--c-fg) / 0.9);
}
.pnp-live-badge {
  flex-shrink: 0;
  padding: 3px 10px;
  border-radius: 999px;
  background: #e5484d;
  color: #fff;
  font-size: 11.5px;
  font-weight: 800;
  letter-spacing: 0.08em;
}
.pnp-live-facts {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.68);
}
.pnp-times {
  display: flex;
  justify-content: space-between;
  margin-top: -6px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.68);
}

/* As a phone's music apps have them: a round play in the middle, the
   skips beside it as plain icons, each well within a thumb's reach. */
.pnp-transport {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  flex-shrink: 0;
  margin-top: 10px;
}
/* Shuffle and repeat, at the ends of the transport. */
.pnp-side {
  flex: 0 0 48px;
  width: 48px;
  height: 48px;
}
.pnp-round {
  display: grid;
  place-items: center;
  width: 64px;
  height: 64px;
  flex-shrink: 0;
  border-radius: 999px;
  color: rgb(var(--c-fg));
  touch-action: manipulation;
  transition: transform 0.38s cubic-bezier(0.3, 1.5, 0.5, 1);
}
.pnp-round:active {
  transform: scale(0.86);
  background: rgb(var(--c-tint) / 0.12);
  transition-duration: 0.12s;
}
.pnp-skip-icon {
  width: 42px;
  height: 42px;
}
.pnp-play {
  display: grid;
  place-items: center;
  width: 84px;
  height: 84px;
  flex-shrink: 0;
  border-radius: 999px;
  background: rgb(var(--c-fg));
  color: rgb(var(--c-panel));
  box-shadow:
    0 12px 30px rgb(0 0 0 / 0.3),
    0 3px 8px rgb(0 0 0 / 0.2);
  touch-action: manipulation;
  transition: transform 0.42s cubic-bezier(0.3, 1.5, 0.5, 1);
}
.pnp.is-tinted .pnp-play {
  color: rgb(var(--tone));
}
.pnp-play:active {
  transform: scale(0.9);
  transition-duration: 0.12s;
}
.pnp-play-icon {
  width: 40px;
  height: 40px;
}

/* The tabs and switches: outlined, filled while on. */
.pnp-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-shrink: 0;
  margin-top: 16px;
}
/* Plain icons; one that is on is lit, with a dot under it. */
.pnp-tool {
  position: relative;
  display: grid;
  flex: 1;
  place-items: center;
  max-width: 56px;
  height: 52px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.78);
  font-size: 25px;
  touch-action: manipulation;
  transition:
    background-color 0.18s ease,
    color 0.18s ease;
}
.pnp-tool:active {
  background: rgb(var(--c-tint) / 0.12);
}
.pnp-tool.is-on {
  color: rgb(var(--c-fg));
}
.pnp:not(.is-tinted) .pnp-tool.is-on {
  color: rgb(var(--c-accent));
}
.pnp-tool.is-on::after {
  content: '';
  position: absolute;
  bottom: 2px;
  left: 50%;
  width: 4px;
  height: 4px;
  border-radius: 999px;
  background: currentColor;
  transform: translateX(-50%);
}
.pnp-from-name.is-elsewhere {
  color: rgb(var(--c-accent));
}
.pnp.is-tinted .pnp-from-name.is-elsewhere {
  color: inherit;
}
.pnp-tool-badge {
  position: absolute;
  top: -6px;
  right: -6px;
  min-width: 20px;
  height: 20px;
  padding: 0 5px;
  border-radius: 999px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
  font-size: 11px;
  font-weight: 800;
  line-height: 20px;
}

/* The song's controls, in one block that can step aside: its height eases
   to nothing and back, and the middle takes the room. */
.pnp-controls {
  display: grid;
  grid-template-rows: 1fr;
  flex-shrink: 0;
  transition:
    grid-template-rows 0.52s cubic-bezier(0.3, 0.1, 0.2, 1),
    opacity 0.4s ease;
}
.pnp-controls-in {
  min-height: 0;
  overflow: hidden;
  /* Room for the play button's shadow and a skip's press. */
  margin: 0 -12px;
  padding: 0 12px 6px;
}
.pnp.is-immersive .pnp-controls {
  grid-template-rows: 0fr;
  opacity: 0;
  pointer-events: none;
}
.pnp.is-immersive .pnp-head {
  opacity: 0.6;
}
/* The words alone: their tools step aside with the controls. */
.pnp-lyrics-tools {
  transition: opacity 0.3s ease;
}
.pnp.is-immersive .pnp-lyrics-tools {
  display: none;
}
.pnp-wake {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  height: 28px;
  margin: 4px auto -6px;
  width: 96px;
  animation: pnp-wake-in 0.4s ease both 0.3s;
}
.pnp-wake span {
  width: 40px;
  height: 5px;
  border-radius: 999px;
  background: rgb(var(--c-fg) / 0.45);
}
@keyframes pnp-wake-in {
  from {
    opacity: 0;
  }
}
/* A short phone: the cover gives way first, never the controls. */
@media (max-height: 640px) {
  .pnp-round {
    width: 56px;
    height: 56px;
  }
  .pnp-skip-icon {
    width: 36px;
    height: 36px;
  }
  .pnp-play {
    width: 70px;
    height: 70px;
  }
  .pnp-play-icon {
    width: 34px;
    height: 34px;
  }
  .pnp-tools {
    margin-top: 10px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .pnp,
  .pnp-heart,
  .pnp-words {
    animation: none;
  }
}
/* A phone on its side: the middle beside the controls. */
@media (orientation: landscape) and (max-height: 500px) {
  .pnp-main {
    display: grid;
    grid-template-columns: minmax(0, 0.9fr) minmax(0, 1fr);
    grid-template-rows: auto 1fr auto auto auto auto;
    column-gap: 24px;
    max-width: none;
    padding-left: calc(20px + var(--inset-left, 0px));
    padding-right: calc(20px + var(--inset-right, 0px));
  }
  .pnp-head {
    grid-column: 1 / -1;
  }
  .pnp-stage {
    grid-column: 1;
    grid-row: 2 / 7;
    margin: 0;
  }
  .pnp-meta,
  .pnp-seek,
  .pnp-transport,
  .pnp-tools {
    grid-column: 2;
  }
}
</style>
