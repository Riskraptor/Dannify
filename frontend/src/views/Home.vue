<template>
  <div class="home pb-12">
    <div class="home-band" aria-hidden="true" />
    <!-- A special day's weather at the top of the page, behind everything. -->
    <div v-if="festive" class="home-fx" aria-hidden="true">
      <Particles :look="festive.look" :count="festive.look.motion === 'burst' ? 40 : 34" contain fall="300px" />
    </div>
    <header class="view-pad relative flex flex-col items-start gap-2 pb-5 pt-7">
      <!-- Signed in to YouTube: hello by name, the name said with a flourish. -->
      <h1 class="text-[32px] font-bold tracking-tight">
        {{ greeting }}<template v-if="firstName">, <AnimatedName :text="firstName" class="home-name" /></template>
      </h1>
      <!-- The day, said: a chip that opens its music. -->
      <button v-if="festive" class="home-day press" :style="{ '--day': festiveTone }" @click="openDayMusic">
        <Icon :icon="festive.icon" class="h-4 w-4" />
        <span>{{ festiveWords.title }}</span>
      </button>
    </header>

    <!-- Name that song, radio and podcasts: a tap from the first screen. -->
    <HomeShortcuts class="view-pad home-go" />

    <!-- Your Soundtrack, when it has something to show. -->
    <SoundtrackMoment />

    <!-- First run: nothing downloaded, nothing played, no feed yet -->
    <section v-if="isFresh" class="view-pad">
      <div class="welcome">
        <div class="welcome-glow" aria-hidden="true" />
        <img src="../assets/dannify.svg" alt="" class="relative h-14 w-14 drag-none" />
        <h2 class="relative mt-5 text-2xl font-bold tracking-tight">{{ t('home.welcomeTitle') }}</h2>
        <p class="relative mt-2 max-w-lg text-[14px] leading-relaxed text-fg/65">
          {{ t('home.welcomeText') }}
        </p>
        <form class="welcome-search relative" @submit.prevent="submitWelcome">
          <Icon icon="ph:magnifying-glass" class="welcome-search-icon" />
          <input
            v-model="welcomeQuery"
            type="text"
            class="field h-11 rounded-full pl-11 text-sm"
            :placeholder="t('search.placeholder')"
            spellcheck="false"
          />
        </form>
        <div class="relative mt-4 flex flex-wrap items-center justify-center gap-2 text-xs text-fg/55">
          <span class="pill-muted"><Icon icon="ph:magnifying-glass" class="h-3 w-3" /> {{ t('home.tipSearch') }}</span>
          <span class="pill-muted"><Icon icon="ph:download-simple" class="h-3 w-3" /> {{ t('home.tipDownload') }}</span>
          <span class="pill-muted"><Icon icon="ph:microphone-stage" class="h-3 w-3" /> {{ t('home.tipLyrics') }}</span>
        </div>
      </div>
    </section>

    <!-- Jump back in: the last things you played -->
    <section v-if="quick.length" class="shelf-block view-pad">
      <header class="shelf-head is-flush">
        <h2 class="shelf-title">{{ t('home.jumpBackIn') }}</h2>
        <!-- These are the last few; History has all of them. -->
        <button class="shelf-more" @click="router.push({ name: 'History' })">
          {{ t('history.title') }}
        </button>
      </header>
      <div
        ref="quickGrid"
        class="tile-grid is-quick"
        :class="{ 'is-few': quick.length < 3 }"
        :style="{ '--n': quickShown.length }"
      >
        <SongTile
          v-for="(row, i) in quickShown"
          :key="row.key + i"
          :row="row"
          :big="ui.isCompact.value"
          :source="quick"
          :menu="() => recentMenu(i)"
          @play="playRecent(i)"
        />
      </div>
    </section>

    <div class="shelves">
      <!-- A special day: its music, from YouTube Music. -->
      <Shelf
        v-if="festive && dayPlaylists.length"
        :title="t('occasion.musicFor', { day: festiveWords.name })"
        :more-label="t('home.showAll')"
        @more="openDayMusic"
      >
        <MediaCard
          v-for="it in dayPlaylists"
          :key="it.type + it.browse_id"
          :item="it"
          :kind="it.type"
          @open="openCard(it)"
        />
      </Shelf>
      <!-- Today, this week, this month, this year: each a story to open. -->
      <MusicLately />

      <!-- Mixes made from the listening and the library (model/mixes.js):
           there signed out and offline, unlike the feed. -->
      <Shelf
        v-if="mixes.length"
        data-tour="mixes"
        :title="t('mixes.shelf')"
        :more-label="t('stats.nav')"
        @more="router.push({ name: 'Stats' })"
      >
        <MixCard
          v-for="mix in mixes"
          :key="mix.id"
          :title="t(MIXES[mix.id].title)"
          :subtitle="t(MIXES[mix.id].text)"
          :covers="mixCovers(mix.rows)"
          :icon="MIXES[mix.id].icon"
          :tone="MIXES[mix.id].tone"
          @open="router.push({ name: 'Mix', params: { id: mix.id } })"
          @play="playRows(mix.rows, 0)"
        />
      </Shelf>

      <!-- YouTube Music's charts where you are: for everyone, signed in or
           not (its feed below has the new releases). A file of its own. -->
      <YtmCharts :releases="false" />

      <!-- Your YouTube Music picks (personalized once signed in) -->
      <template v-for="(section, si) in feedSections" :key="section.title + si">
        <section v-if="section.songs" class="shelf-block">
          <header class="shelf-head">
            <h2 class="shelf-title">{{ section.title }}</h2>
            <button class="shelf-more" @click="playRows(section.rows, 0)">
              {{ t('home.playAll') }}
            </button>
          </header>
          <div class="tile-grid is-flush is-swipe">
            <SongTile
              v-for="(row, i) in section.rows"
              :key="row.key"
              :row="row"
              :source="section.rows"
              @play="playRows(section.rows, i)"
            />
          </div>
        </section>
        <Shelf v-else :title="section.title">
          <MediaCard
            v-for="it in section.items"
            :key="it.type + it.browse_id"
            :item="it"
            :kind="it.type"
            @open="openCard(it)"
          />
        </Shelf>
      </template>

      <!-- No feed and no connection: said, rather than an empty page. -->
      <OfflineCard v-if="feedOffline" compact class="feed-offline" :text="t('net.offlineHome')" />

      <!-- Loading. Shaped like the shelves it stands in for: bare grey slabs
           read as a broken page, not a loading one. -->
      <div v-if="showFeedSkeleton && !feedSections.length" class="feed-skeleton">
        <div v-for="band in 2" :key="band" class="shelf-block">
          <header class="shelf-head">
            <span class="skeleton h-[18px] w-[150px] rounded" />
          </header>
          <div class="tile-grid is-flush">
            <div v-for="n in 6" :key="n" class="row-ghost">
              <span class="skeleton row-ghost-cover" />
              <span class="row-ghost-lines">
                <span class="skeleton h-[11px] rounded" :style="ghostWidth(n)" />
                <span class="skeleton h-[9px] w-[38%] rounded" />
              </span>
            </div>
          </div>
        </div>
      </div>

      <!-- Liked here or on YouTube Music: liking needs no account. -->
      <Shelf
        v-if="likedRows.length"
        :title="t('account.likedSongs')"
        :more-label="t('home.showAll')"
        @more="router.push({ name: 'Liked' })"
      >
        <MediaCard
          v-for="(row, i) in likedRows.slice(0, 12)"
          :key="row.key"
          :item="{ name: row.title, cover: row.cover }"
          kind="track"
          :subtitle-text="row.artistText"
          playable
          :menu="() => trackMenu([row], { source: likedRows })"
          @open="playRows(likedRows, i)"
          @play="playRows(likedRows, i)"
        />
      </Shelf>

      <Shelf
        v-if="account.signedIn.value && historyRows.length"
        :title="t('account.recentlyPlayed')"
      >
        <MediaCard
          v-for="(row, i) in historyRows.slice(0, 12)"
          :key="row.key"
          :item="{ name: row.title, cover: row.cover }"
          kind="track"
          :subtitle-text="row.artistText"
          playable
          :menu="() => trackMenu([row], { source: historyRows })"
          @open="playRows(historyRows, i)"
          @play="playRows(historyRows, i)"
        />
      </Shelf>

      <Shelf
        v-if="account.playlists.value.length"
        :title="t('account.yourPlaylists')"
      >
        <MediaCard
          v-for="p in account.playlists.value"
          :key="p.browse_id"
          :item="p"
          kind="playlist"
          @open="ex.openPlaylist(p.browse_id)"
        />
      </Shelf>

      <Shelf
        v-if="recentlyAdded.length"
        :title="t('home.recentlyAdded')"
        :more-label="t('home.showAll')"
        @more="router.push({ name: 'Library', query: { sort: 'added' } })"
      >
        <MediaCard
          v-for="(row, i) in recentlyAdded"
          :key="row.key"
          :item="{ name: row.title, cover: row.cover }"
          kind="track"
          :subtitle-text="row.artistText"
          playable
          :menu="() => trackMenu([row])"
          @open="playRows(recentlyAdded, i)"
          @play="playRows(recentlyAdded, i)"
        />
      </Shelf>

      <Shelf
        v-if="topArtists.length"
        :title="t('home.yourArtists')"
        :more-label="t('home.showAll')"
        @more="router.push({ name: 'Artists' })"
      >
        <MediaCard
          v-for="a in topArtists"
          :key="a.name"
          :item="{ name: a.name, cover: a.cover ? API.coverFileURL(a.cover, a.cover_v) : '' }"
          kind="artist"
          :subtitle-text="t('nav.artistSongs', { count: a.count })"
          playable
          @open="router.push({ name: 'Artist', params: { name: a.name } })"
          @play="playArtist(a.name)"
        />
      </Shelf>

      <!-- Once in a while, after real use: never a pop-up, and "Not now"
           is believed for two months (model/support.js). -->
      <section v-if="support.due.value" class="give-card">
        <Icon icon="ph:hand-heart-fill" class="give-icon" />
        <div class="min-w-0 flex-1">
          <p class="give-title">{{ t('support.nudgeTitle') }}</p>
          <p class="give-text">{{ support.config.message || t('support.nudgeText') }}</p>
        </div>
        <div class="give-actions">
          <button class="btn-ghost btn-pill h-8 px-3 text-xs" @click="support.notNow()">
            {{ t('support.notNow') }}
          </button>
          <button class="btn-accent btn-pill h-8 px-4 text-xs" @click="support.openSupport()">
            <Icon icon="ph:hand-heart-fill" class="h-3.5 w-3.5" />
            {{ t('support.sidebar') }}
          </button>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { ref, shallowRef, computed, watch, onActivated, onMounted, onBeforeUnmount, defineAsyncComponent } from 'vue'
import { useRouter } from 'vue-router'
import { Icon } from '@iconify/vue'
import API from '/src/model/api'
import { useDeferred } from '/src/model/deferred'
import { usePlayer } from '/src/model/player'
import { useLibrary } from '/src/model/library'
import { useRecent, sameSong } from '/src/model/recent'
import { useHomeFeed } from '/src/model/home'
import { useConnectivity, whenOnline } from '/src/model/connectivity'
import { useAccount } from '/src/model/account'
import { localRow, songRow, queueRow, playRows, trackMenu, onArtistPage } from '/src/model/tracks'
import { useExplore } from '/src/model/explore'
import { warmAll } from '/src/model/prefetch'
import { onRefresh } from '/src/model/useRefresh'
import { useI18n } from '/src/i18n'
import { useUi } from '/src/model/ui'
import { useSupport } from '/src/model/support'
import { listensEpoch } from '/src/model/listens'
import { mixCovers, MIXES, useMixes } from '/src/model/mixes'
import { dayRoute, loadCalendar, today, toneOf, wordsFor } from '/src/model/occasions'
// Only on a special day: fetched then.
const Particles = defineAsyncComponent(() => import('/src/components/ui/Particles.vue'))
import Shelf from '/src/components/ui/Shelf.vue'
import SongTile from '/src/components/ui/SongTile.vue'
import MediaCard from '/src/components/MediaCard.vue'
import MixCard from '/src/components/MixCard.vue'
import OfflineCard from '/src/components/ui/OfflineCard.vue'
const YtmCharts = defineAsyncComponent(() => import('/src/components/YtmCharts.vue'))
import AnimatedName from '/src/components/ui/AnimatedName.vue'
import SoundtrackMoment from '/src/components/SoundtrackMoment.vue'
import HomeShortcuts from '/src/components/HomeShortcuts.vue'
// Fetched with the page's first paint out of the way.
const MusicLately = defineAsyncComponent(() => import('/src/components/MusicLately.vue'))

const { t, locale } = useI18n()
const router = useRouter()
const ui = useUi()
const player = usePlayer()
const lib = useLibrary()
const recent = useRecent()
const account = useAccount()
const feed = useHomeFeed()
const ex = useExplore()
const support = useSupport()
// What the account played lately on YouTube Music (signed in).
const historyRows = computed(() => (account.history.value || []).map(songRow))
watch(
  () => account.signedIn.value,
  (on) => {
    if (on) account.loadHistory()
  },
  { immediate: true }
)

lib.ensureLoaded()
feed.load().then(warmFirstShelf)
onActivated(() => {
  lib.ensureLoaded()
  feed.load()
  loadListening()
  // Back on Home after a while: whether Your Soundtrack has news.
  lookForMoments()
})

// Your Soundtrack's news (model/storyNudge.js): looked for at most twice an
// hour from here, and the first time a little after the app starts (App.vue).
let lookedAt = Date.now()
function lookForMoments() {
  if (Date.now() - lookedAt < 30 * 60_000) return
  lookedAt = Date.now()
  import('/src/model/storyNudge').then((m) => m.nudgeStories(new Date(), { onHome: true }))
}

// Made for you: the mixes (model/mixes.js).
const { mixes, refresh: refreshMixes } = useMixes()
function loadListening() {
  refreshMixes()
}
loadListening()
watch(listensEpoch, loadListening)
// A special day (model/occasions.js): its weather at the top of the page,
// its name under the greeting, and its music from YouTube Music.
loadCalendar()
const festive = computed(() => today.value)
const festiveWords = computed(() => wordsFor(festive.value, t, locale.value))
const festiveTone = computed(() => toneOf(festive.value))
const dayPlaylists = shallowRef([])
let dayAsked = ''
watch(
  () => festiveWords.value.music,
  async (query) => {
    if (!query || query === dayAsked) return
    dayAsked = query
    try {
      const res = await API.exploreSearch(query, 12)
      if (dayAsked === query) dayPlaylists.value = ((res.data && res.data.playlists) || []).slice(0, 12)
    } catch {
      // No connection: the shelf is simply not there.
    }
  },
  { immediate: true }
)
function openDayMusic() {
  if (festive.value) router.push(dayRoute(festive.value))
}


// Home is where most sessions start, so the songs at the top of it get
// resolved before anyone reaches for the mouse.
function warmFirstShelf() {
  const first = feedSections.value.find((section) => section.songs)
  if (first) warmAll(first.rows.map((row) => row.raw), 4)
}
onRefresh(() => feed.load(true))

const feedLoading = feed.loading
// The feed is usually already warm, so a skeleton would flash. Only show
// one for a load slow enough that the user would otherwise see nothing.
const showFeedSkeleton = useDeferred(feedLoading)

// No feed because there is no connection: said on the page, and the feed
// fetched again by itself when the connection is back. Asked quietly (a
// probe, not the "no internet" notice): the page already says it.
const connectivity = useConnectivity()
const feedOffline = computed(
  () =>
    feed.loaded.value &&
    !feed.loading.value &&
    !!feed.error.value &&
    !feed.sections.value.length &&
    connectivity.isOffline.value
)
watch(
  () => feed.error.value,
  async (err) => {
    if (!err || feed.sections.value.length) return
    if (!(await connectivity.probe())) whenOnline(() => feed.load(true))
  }
)

// Your first name: your Dannify profile's, else the Google account's.
const firstName = computed(() => String(account.displayName.value || '').trim().split(/\s+/)[0].slice(0, 24))
const greeting = computed(() => {
  const h = new Date().getHours()
  if (h < 5) return t('home.goodEvening')
  if (h < 12) return t('home.goodMorning')
  if (h < 18) return t('home.goodAfternoon')
  return t('home.goodEvening')
})

// The welcome panel is for a genuinely empty app, not for the two seconds
// before the feed lands. Showing it during the load meant every launch
// flashed "Welcome to Dannify" and then replaced it with shelves.
const isFresh = computed(
  () =>
    lib.loaded.value &&
    feed.loaded.value &&
    !feed.loading.value &&
    lib.tracks.value.length === 0 &&
    recent.played.value.length === 0 &&
    !feed.sections.value.length
)

// Titles are not all one length, and a column of identical bars is the thing
// that makes a skeleton look fake. Deterministic so it does not reflow.
const GHOST_WIDTHS = ['72%', '54%', '83%', '61%', '77%', '48%']
function ghostWidth(n) {
  return { width: GHOST_WIDTHS[(n - 1) % GHOST_WIDTHS.length] }
}

// Recently played, as rows so the tiles share the track context menu.
// Eight on a computer; nine on a phone, three rows of three big covers.
// One tile a song: a song played as its video and again as its audio (two
// different ids, the same name and singer) is shown once.
const quick = computed(() => {
  const most = ui.isCompact.value ? 9 : 8
  const seen = new Set()
  const out = []
  for (const tr of recent.played.value) {
    const singer = String(tr.artist || '').split(',')[0]
    const name = `${String(tr.title || '').trim().toLowerCase()}|${singer.trim().toLowerCase()}`
    if (tr.title && seen.has(name)) continue
    seen.add(name)
    out.push(tr)
    if (out.length >= most) break
  }
  return out.map((tr, i) => queueRow(tr, i))
})

// Only whole rows: four songs in three columns left one alone on a second
// row, which read as something missing rather than something played. Two
// rows at most when the grid is wide, four when it is down to one or two
// columns. The grid says how many columns it has made.
const quickGrid = ref(null)
const quickCols = ref(4)
let quickObserver = null
function measureQuick() {
  const el = quickGrid.value
  if (!el) return
  const cols = getComputedStyle(el).gridTemplateColumns.split(' ').filter(Boolean).length
  if (cols > 0) quickCols.value = cols
}
onMounted(() => {
  if (typeof ResizeObserver === 'undefined') return
  quickObserver = new ResizeObserver(measureQuick)
  watch(quickGrid, (el, old) => {
    if (old) quickObserver.unobserve(old)
    if (el) quickObserver.observe(el)
  }, { immediate: true })
})
onBeforeUnmount(() => quickObserver && quickObserver.disconnect())
const quickShown = computed(() => {
  const list = quick.value
  const cols = quickCols.value
  if (list.length <= cols) return list
  const rows = Math.min(Math.floor(list.length / cols), ui.isCompact.value ? 3 : cols >= 3 ? 2 : 4)
  return list.slice(0, rows * cols)
})

// Sections whose items are all songs get the wide-tile grid; everything else
// (albums, playlists, artists) keeps the card shelf.
//
// YouTube's feed happily repeats a track across "Quick picks", "Trending"
// and "Listen again", and the tiles above already show what you just
// played. Anything seen once is dropped from every later shelf, so the page
// never shows you the same song twice.
const feedSections = computed(() => {
  const seen = new Set(
    quick.value.map((row) => row.raw && (row.raw.video_id || row.raw.song_id)).filter(Boolean)
  )
  const out = []
  // YouTube's feed can carry two shelves of one name ("All hits" twice):
  // one shelf, with both shelves' songs or cards.
  const named = new Map()
  for (const section of feed.sections.value) {
    const fresh = []
    for (const item of section.items || []) {
      if (!item) continue
      const id = item.song_id || item.video_id || item.browse_id
      if (id && seen.has(id)) continue
      if (id) seen.add(id)
      fresh.push(item)
    }
    if (!fresh.length) continue
    const songs = fresh.every((it) => it.type === 'song')
    const title = section.title || t('home.forYou')
    const same = named.get(title.toLowerCase())
    if (same) {
      if (same.songs === songs) {
        same.items.push(...(songs ? fresh : fresh.filter((it) => it.type !== 'song')))
        if (songs) same.rows = same.items.slice(0, 12).map(songRow)
      }
      continue
    }
    const entry = {
      title,
      items: songs ? fresh : fresh.filter((it) => it.type !== 'song'),
      songs,
      rows: songs ? fresh.slice(0, 12).map(songRow) : [],
    }
    // A shelf of three leftovers looks broken; fold it away instead.
    if (entry.songs ? entry.rows.length >= 2 : entry.items.length >= 3) {
      out.push(entry)
      named.set(title.toLowerCase(), entry)
    }
  }
  return out
})

const likedRows = computed(() => account.liked.value.map(songRow))

const recentlyAdded = computed(() =>
  [...lib.tracks.value]
    .sort((a, b) => (b.added || 0) - (a.added || 0))
    .slice(0, 16)
    .map(localRow)
)

const topArtists = computed(() =>
  [...lib.artists.value].sort((a, b) => b.count - a.count).slice(0, 16)
)

function playRecent(i) {
  const list = recent.played.value
  const tr = list[i]
  if (!tr) return
  if (player.currentTrack.value && sameSong(player.currentTrack.value, tr)) {
    player.toggle()
    return
  }
  // Queue the history from the clicked track onward.
  player.setPlaylist(list.slice(i).map((x) => ({ ...x })), { startIndex: 0 })
}

function recentMenu(i) {
  const tr = recent.played.value[i]
  return [
    { label: t('actions.play'), icon: 'ph:play', action: () => playRecent(i) },
    { label: t('actions.playNext'), icon: 'ph:queue', action: () => player.enqueue([{ ...tr }], { next: true }) },
    { label: t('actions.addToQueue'), icon: 'ph:list-plus', action: () => player.enqueue([{ ...tr }]) },
    { divider: true },
    {
      label: t('home.removeFromHistory'),
      icon: 'ph:clock-counter-clockwise',
      action: () => recent.forgetPlayed(tr),
    },
  ]
}

function openCard(item) {
  if (item.type === 'artist') ex.openArtist(item.browse_id)
  else if (item.type === 'playlist') ex.openPlaylist(item.browse_id)
  else ex.openAlbum(item.browse_id)
}

function playArtist(name) {
  const rows = lib.tracks.value
    .filter((tr) => onArtistPage(tr, name))
    .map(localRow)
  playRows(rows, 0)
}

const welcomeQuery = ref('')
function submitWelcome() {
  const q = welcomeQuery.value.trim()
  if (!q) return
  recent.rememberSearch(q)
  router.push({ name: 'Search', params: { query: q } })
}
</script>

<style scoped>
.welcome {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  overflow: hidden;
  padding: 48px 24px 40px;
  border-radius: 14px;
  text-align: center;
  background: rgb(var(--c-raised));
  border: 1px solid rgb(var(--c-tint) / 0.06);
}
.welcome-glow {
  position: absolute;
  top: -120px;
  left: 50%;
  width: 520px;
  height: 320px;
  transform: translateX(-50%);
  border-radius: 999px;
  background: rgb(var(--c-accent) / 0.22);
  filter: blur(80px);
  /* A layer of its own: blurred once and then moved, instead of blurred
     again on every repaint while the page scrolls. */
  will-change: transform;
}
.welcome-search {
  width: min(520px, 100%);
  margin-top: 24px;
}
.welcome-search-icon {
  position: absolute;
  left: 16px;
  top: 50%;
  width: 18px;
  height: 18px;
  transform: translateY(-50%);
  color: rgb(var(--c-fg) / var(--fg-50));
  pointer-events: none;
}
/* The shortcuts under the greeting: up against it, clear of the shelves. */
.home-go {
  margin: -6px 0 22px;
}
.tile-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: 8px;
  margin-bottom: 32px;
}
.tile-grid.is-flush {
  margin-bottom: 0;
  padding: 0 10px;
}
/* A phone's song shelves as OpenTune and YouTube Music lay them out: four
   rows, swiped sideways a column at a time, the next column peeking in so
   it is plain there is more. Not a list two screens long. */
html.is-compact .tile-grid.is-swipe {
  grid-template-columns: none;
  grid-template-rows: repeat(4, auto);
  grid-auto-flow: column;
  grid-auto-columns: calc(100% - 48px);
  gap: 6px 10px;
  padding: 0 12px;
  overflow-x: auto;
  overscroll-behavior-x: contain;
  scroll-snap-type: x mandatory;
  scroll-padding-inline: 12px;
  scrollbar-width: none;
}
html.is-compact .tile-grid.is-swipe::-webkit-scrollbar {
  display: none;
}
html.is-compact .tile-grid.is-swipe > * {
  scroll-snap-align: start;
}
/* Each song as OpenTune lists one: no card behind it, a rounded cover, its
   name and artist, and ⋮ for the rest. */
html.is-compact .tile-grid.is-swipe :deep(.stile) {
  gap: 14px;
  height: 60px;
  padding: 0;
  border-radius: 10px;
  background: none;
}
html.is-compact .tile-grid.is-swipe :deep(.stile:active) {
  background: rgb(var(--c-tint) / 0.07);
}
html.is-compact .tile-grid.is-swipe :deep(.stile-cover) {
  width: 54px;
  height: 54px;
  border-radius: 8px;
  box-shadow: none;
}
html.is-compact .tile-grid.is-swipe :deep(.stile-title) {
  font-size: 15px;
}
html.is-compact .tile-grid.is-swipe :deep(.stile-sub) {
  margin-top: 2px;
  font-size: 13px;
}
html.is-compact .tile-grid.is-swipe :deep(.stile-time) {
  display: none;
}
/* The song playing: bars over its cover, where the eye already is. */
html.is-compact .tile-grid.is-swipe :deep(.stile-play) {
  left: 0;
  right: auto;
  width: 54px;
  height: 54px;
  border-radius: 8px;
  background: rgb(0 0 0 / 0.45);
  color: #fff;
  transform: none;
}
html.is-compact .tile-grid.is-swipe :deep(.stile-play .equalizer span) {
  background: #fff;
}
html.is-compact .tile-grid.is-swipe :deep(.stile:not(.is-current) .stile-play) {
  opacity: 0;
}
/* One or two recent songs: they share the row instead of sitting at the left
   of a mostly empty grid, but stop short of turning into one long bar. The
   row is what is capped, not each column: with a fixed largest column the
   grid counted how many 420px columns fit, found one, and stacked them. */
.tile-grid.is-few {
  grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
  max-width: calc(var(--n, 2) * 420px + (var(--n, 2) - 1) * 8px);
}
/* A phone's "Jump back in" as a speed dial: three to a row, the covers big
   and rounded, the song's name on the picture, nine in all, a tap each. */
html.is-compact .tile-grid.is-quick {
  grid-template-columns: repeat(3, minmax(0, 1fr));
  max-width: none;
  gap: 8px;
  margin-bottom: 8px;
}
html.is-compact .tile-grid.is-quick :deep(.stile) {
  display: block;
  height: auto;
  aspect-ratio: 1;
  padding: 0;
  border-radius: 16px;
  background: rgb(var(--c-tint) / 0.08);
  transition: transform 0.35s cubic-bezier(0.3, 1.5, 0.5, 1);
}
html.is-compact .tile-grid.is-quick :deep(.stile:active) {
  transform: scale(0.95);
}
html.is-compact .tile-grid.is-quick :deep(.stile-cover) {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  border-radius: 0;
}
/* A shade under the name, so it reads on any cover. */
html.is-compact .tile-grid.is-quick :deep(.stile::after) {
  content: '';
  position: absolute;
  inset: 40% 0 0;
  background: linear-gradient(180deg, transparent, rgb(0 0 0 / 0.72));
  pointer-events: none;
}
html.is-compact .tile-grid.is-quick :deep(.stile-title) {
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 9px;
  z-index: 1;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  white-space: normal;
  font-size: 13px;
  font-weight: 750;
  line-height: 1.2;
  color: #fff;
}
html.is-compact .tile-grid.is-quick :deep(.stile-sub),
html.is-compact .tile-grid.is-quick :deep(.stile-time) {
  display: none;
}
/* The song playing: its bars in the corner, on the picture. */
html.is-compact .tile-grid.is-quick :deep(.stile-play) {
  display: none;
}
html.is-compact .tile-grid.is-quick :deep(.stile-more) {
  display: none;
}
html.is-compact .tile-grid.is-quick :deep(.stile.is-current .stile-play) {
  position: absolute;
  top: 8px;
  right: 8px;
  z-index: 1;
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 999px;
  background: rgb(0 0 0 / 0.5);
  color: #fff;
}
.shelves {
  padding: 0 14px;
}
@media (min-width: 1024px) {
  .shelves {
    padding: 0 22px;
  }
}
.shelf-block {
  margin-bottom: 28px;
}
.shelf-head.is-flush {
  padding-left: 0;
  padding-right: 0;
}
.shelf-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 10px;
  padding: 0 10px;
}
.shelf-title {
  font-size: 21px;
  font-weight: 700;
  letter-spacing: -0.01em;
}
.shelf-more {
  flex-shrink: 0;
  font-size: 13px;
  font-weight: 600;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.shelf-more:hover {
  color: rgb(var(--c-fg));
  text-decoration: underline;
}
.feed-offline {
  margin-bottom: 28px;
}
.feed-skeleton {
  padding-bottom: 28px;
}

.give-card {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 14px 16px;
  margin-top: 36px;
  padding: 16px 18px;
  border-radius: 12px;
  border: 1px solid rgb(var(--c-accent) / 0.18);
  background: linear-gradient(120deg, rgb(var(--c-accent) / 0.1), rgb(var(--c-tint) / 0.03));
}
.give-icon {
  width: 28px;
  height: 28px;
  flex-shrink: 0;
  color: rgb(var(--c-accent));
}
.give-title {
  font-size: 14px;
  font-weight: 700;
}
.give-text {
  margin-top: 2px;
  font-size: 12.5px;
  line-height: 1.45;
  color: rgb(var(--c-fg) / var(--fg-62));
}
.give-actions {
  display: flex;
  gap: 8px;
  margin-left: auto;
}
.home {
  position: relative;
  isolation: isolate;
}
.home-name {
  --an-shine: rgb(var(--c-accent));
}
.home-day {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 30px;
  padding: 0 14px 0 11px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 700;
  color: rgb(var(--c-fg));
  background: color-mix(in srgb, var(--day) 22%, rgb(var(--c-raised)));
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--day) 40%, transparent);
  transition: background 0.15s ease;
}
.home-day svg {
  color: var(--day);
}
.home-day:hover {
  background: color-mix(in srgb, var(--day) 32%, rgb(var(--c-raised)));
}
.home-fx {
  position: absolute;
  inset: 0 0 auto 0;
  z-index: -1;
  height: 300px;
  pointer-events: none;
  -webkit-mask-image: linear-gradient(to bottom, #000 55%, transparent);
  mask-image: linear-gradient(to bottom, #000 55%, transparent);
}
.home-band {
  position: absolute;
  inset: 0 0 auto 0;
  z-index: -1;
  height: 300px;
  background: linear-gradient(180deg, rgb(var(--c-accent) / 0.16) 0%, rgb(var(--c-accent) / 0.05) 55%, transparent 100%);
  pointer-events: none;
}
/* A phone: the band runs up under the top bar and the system's own. */
html.is-compact .home-band {
  top: calc(-56px - var(--inset-top, 0px));
  height: calc(300px + 56px + var(--inset-top, 0px));
}

html.is-compact .shelves {
  --shelf-bleed: 6px;
  padding: 0 6px;
}
</style>
