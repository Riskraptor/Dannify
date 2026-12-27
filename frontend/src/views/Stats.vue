<template>
  <div class="stats pb-12">
    <ViewHeader
      :title="t('stats.title')"
      :tile="{ icon: 'ph:chart-bar-fill', kind: 'tile-stats' }"
    >
      <template #meta>
        <template v-if="data && data.first">{{ t('stats.since', { date: sinceDate }) }}</template>
        <template v-else>{{ t('stats.subtitle') }}</template>
      </template>
      <template #actions>
        <router-link :to="{ name: 'History' }" class="btn btn-pill">
          <Icon icon="ph:clock-counter-clockwise" class="h-4 w-4" />
          {{ t('history.title') }}
        </router-link>
        <router-link :to="{ name: 'Recap' }" class="btn btn-pill">
          <Icon icon="ph:confetti" class="h-4 w-4" />
          {{ t('recap.nav') }}
        </router-link>
      </template>
    </ViewHeader>

    <div class="view-pad">
      <!-- Not being counted: said first, with the way to change it. -->
      <div v-if="!listens.keeping.value" class="stats-off">
        <Icon icon="ph:pause-circle" class="h-5 w-5 shrink-0" />
        <p class="min-w-0 flex-1">{{ t('stats.off') }}</p>
        <button class="btn btn-pill h-7 text-xs" @click="listens.setKeeping(true)">{{ t('stats.turnOn') }}</button>
      </div>

      <!-- The account's listening, from every device, counts here too,
           brought in by itself as the page opens (model/ytmSync.js). -->
      <div v-if="listens.keeping.value && account.signedIn.value && ytmSyncOn" class="stats-source is-quiet">
        <Icon icon="ph:arrows-clockwise-bold" class="stats-source-mark h-4 w-4 shrink-0" />
        <p class="min-w-0 flex-1">
          <span class="font-semibold text-fg">{{ t('stats.withYouTube') }}</span>
          <span class="stats-source-line">{{ ytmSyncing ? t('stats.bringingIn') : syncLine(t, locale) }}</span>
        </p>
        <!-- And the other way: what is played here goes to the account. -->
        <span v-if="account.sendHistory.value" class="stats-source-both" :title="t('stats.bothWays')">
          <Icon icon="ph:arrows-left-right-bold" class="h-3.5 w-3.5" />
          {{ t('stats.bothWaysShort') }}
        </span>
        <span v-if="ytmSyncing" class="spinner h-3.5 w-3.5" :aria-label="t('stats.bringingIn')" />
      </div>
      <div v-else-if="listens.keeping.value && !account.signedIn.value" class="stats-source">
        <Icon icon="ph:arrows-clockwise-bold" class="stats-source-mark h-4 w-4 shrink-0" />
        <p class="min-w-0 flex-1">{{ t('stats.addYouTube') }}</p>
        <button class="btn btn-pill h-7 text-xs" :disabled="account.busy.value" @click="account.signIn()">
          <Icon icon="ph:google-logo" class="h-3.5 w-3.5" />
          {{ t('account.connect') }}
        </button>
      </div>

      <div v-if="!data && !failed" class="space-y-3 pt-2">
        <div class="skeleton h-8 w-80 max-w-full" />
        <div class="skeleton h-28" />
        <div class="skeleton h-56" />
      </div>

      <EmptyState v-else-if="failed && !data" icon="ph:cloud-warning" :title="t('stats.failed')">
        <button class="btn-accent btn-pill press" @click="load">
          <Icon icon="ph:arrows-clockwise" class="h-4 w-4" />
          {{ t('common.retry') }}
        </button>
      </EmptyState>

      <EmptyState
        v-else-if="!data.first"
        icon="ph:chart-bar"
        :title="t('stats.emptyTitle')"
        :text="t('stats.emptyText')"
      >
        <button class="btn-accent btn-pill" @click="ui.focusSearch()">
          <Icon icon="ph:magnifying-glass" class="h-4 w-4" />
          {{ t('nav.browse') }}
        </button>
      </EmptyState>

      <template v-else>
        <!-- The one filter. Everything under it is for the stretch it names,
             so the figures on the page always agree with each other. -->
        <div class="seg" role="radiogroup" :aria-label="t('stats.period')">
          <button
            v-for="p in PERIODS"
            :key="p.days"
            class="seg-item"
            role="radio"
            :aria-checked="days === p.days"
            :class="{ 'is-active': days === p.days }"
            @click="setDays(p.days)"
          >
            {{ t(phone && p.short ? p.short : p.label) }}
          </button>
        </div>

        <!-- A phone: the page in four parts, one at a time, rather than one
             long scroll. A computer has room for all of it at once. -->
        <nav v-if="phone" class="stats-tabs" role="tablist" :aria-label="t('stats.title')">
          <button
            v-for="tb in TABS"
            :key="tb.id"
            class="stats-tab"
            role="tab"
            :aria-selected="tab === tb.id"
            :class="{ 'is-active': tab === tb.id }"
            @click="pickTab(tb.id)"
          >
            <Icon :icon="tb.icon" class="h-[18px] w-[18px]" />
            <span>{{ t(tb.label) }}</span>
          </button>
        </nav>

        <!-- While another stretch loads, the last one stays where it is,
             dimmed: no blank page, and nothing jumps. -->
        <div class="stats-body" :class="{ 'is-stale': loading }" :aria-busy="loading">
          <div v-show="shown('overview')" class="tiles">
            <div class="tile is-hero">
              <p class="tile-label">{{ t('stats.timeListened') }}</p>
              <p class="tile-value">{{ durationText(data.seconds, t) }}</p>
              <p v-if="trend" class="tile-note">
                <Icon v-if="trend.direction !== 'same'" :icon="trend.direction === 'up' ? 'ph:arrow-up-bold' : 'ph:arrow-down-bold'" class="h-3 w-3" />
                {{ trendText }}
              </p>
            </div>
            <div class="tile">
              <p class="tile-label">{{ t('stats.plays') }}</p>
              <p class="tile-value">{{ number(data.plays) }}</p>
              <p class="tile-note">{{ t('stats.differentSongs', { count: data.songs }) }}</p>
            </div>
            <div class="tile">
              <p class="tile-label">{{ t('stats.artists') }}</p>
              <p class="tile-value">{{ number(data.artists) }}</p>
              <p v-if="data.albums" class="tile-note">{{ t('stats.albumCount', { count: data.albums }) }}</p>
            </div>
            <div class="tile">
              <p class="tile-label">{{ t('stats.streak') }}</p>
              <p class="tile-value">{{ number(data.streak) }}</p>
              <p class="tile-note">{{ t('stats.streakLongest', { count: data.longest_streak }) }}</p>
            </div>
          </div>

          <p v-if="!data.plays" class="stats-none">{{ t('stats.emptyPeriod') }}</p>

          <template v-else>
            <!-- What stood out: the biggest day, the longest sitting, an
                 average day, what was new, and the song on repeat. -->
            <section v-if="moments.length" v-show="shown('overview')" class="moments" data-tour="highlights" :aria-label="t('stats.highlights')">
              <div v-for="m in moments" :key="m.id" class="moment" :class="`is-${m.id}`">
                <span class="moment-icon"><Icon :icon="m.icon" class="h-4 w-4" /></span>
                <p class="moment-label">{{ m.label }}</p>
                <p class="moment-value" :title="m.value">{{ m.value }}</p>
                <p class="moment-note">{{ m.note }}</p>
              </div>
            </section>

            <div v-show="shown('when')" class="charts">
              <section class="panel">
                <h2 class="panel-title">{{ data.bucket === 'month' ? t('stats.byMonth') : t('stats.byDay') }}</h2>
                <BarChart
                  :bars="dayBars"
                  :scale="dayScale"
                  :labels="dayLabels"
                  :label="data.bucket === 'month' ? t('stats.byMonth') : t('stats.byDay')"
                  :columns="[data.bucket === 'month' ? t('stats.colMonth') : t('stats.colDay'), t('stats.timeListened')]"
                />
              </section>
              <section class="panel">
                <h2 class="panel-title">{{ t('stats.byHour') }}</h2>
                <p v-if="peak >= 0" class="panel-sub">{{ t('stats.byHourPeak', { hour: hourText(peak, locale) }) }}</p>
                <BarChart
                  dense
                  :height="132"
                  :bars="hourBars"
                  :scale="hourScale"
                  :labels="hourLabels"
                  :label="t('stats.byHour')"
                  :columns="[t('stats.colHour'), t('stats.timeListened')]"
                />
              </section>
              <section v-if="weekBars.length" class="panel">
                <h2 class="panel-title">{{ t('stats.byWeekday') }}</h2>
                <p v-if="weekPeak" class="panel-sub">{{ t('stats.byWeekdayPeak', { day: weekPeak }) }}</p>
                <BarChart
                  :height="132"
                  :bars="weekBars"
                  :scale="weekScale"
                  :labels="weekLabels"
                  :label="t('stats.byWeekday')"
                  :columns="[t('stats.colWeekday'), t('stats.timeListened')]"
                />
              </section>
            </div>

            <section v-show="shown('songs')" class="top">
              <header class="top-head">
                <h2 class="top-title">{{ t('stats.topSongs') }}</h2>
                <div class="flex items-center gap-1">
                  <button class="btn-ghost btn-pill h-8" @click="saveTop">
                    <Icon icon="ph:playlist" class="h-4 w-4" />
                    {{ t('playlists.saveQueue') }}
                  </button>
                  <button class="btn btn-pill h-8" @click="playRows(songRows, 0, { toggle: false })">
                    <Icon icon="ph:play-fill" class="h-3.5 w-3.5" />
                    {{ t('actions.play') }}
                  </button>
                </div>
              </header>
              <ol class="rank-list">
                <li v-for="(row, i) in shownSongs" :key="row.key">
                  <div
                    class="rank press"
                    role="button"
                    tabindex="0"
                    :class="{ 'is-current': isRowCurrent(row), 'is-gone': row.gone }"
                    :title="`${row.title}. ${row.artistText}`"
                    @click="playRows(songRows, i)"
                    @keydown.enter.prevent="playRows(songRows, i)"
                    @contextmenu="onSongMenu($event, row)"
                  >
                    <span class="rank-n">{{ i + 1 }}</span>
                    <CoverImage :src="row.cover" radius="sm" :size="44" class="rank-cover" />
                    <span class="rank-text">
                      <span class="rank-title">{{ row.title }}</span>
                      <span class="rank-sub">{{ row.artistText || t('common.unknownArtist') }}</span>
                    </span>
                    <span class="rank-meter" aria-hidden="true">
                      <span :style="{ width: `${Math.max(4, (row.plays / topPlays) * 100)}%` }" />
                    </span>
                    <span class="rank-plays">{{ t('stats.playCount', { count: row.plays }) }}</span>
                    <span class="rank-time">{{ durationText(row.seconds, t) }}</span>
                  </div>
                </li>
              </ol>
              <button v-if="songRows.length > FIRST" class="more-btn" @click="allSongs = !allSongs">
                {{ allSongs ? t('explore.showLess') : t('home.showAll') }}
              </button>
            </section>

            <!-- Songs heard for the first time in this stretch: to play again,
                 or keep. Nothing is new in "ever". -->
            <section v-if="newRows.length" v-show="shown('songs')" class="top">
              <header class="top-head">
                <div class="min-w-0">
                  <h2 class="top-title">{{ t('stats.newToYou') }}</h2>
                  <p class="top-sub">{{ t('stats.newToYouText') }}</p>
                </div>
                <div class="flex items-center gap-1">
                  <button class="btn-ghost btn-pill h-8" @click="saveNew">
                    <Icon icon="ph:playlist" class="h-4 w-4" />
                    {{ t('playlists.saveQueue') }}
                  </button>
                  <button class="btn btn-pill h-8" @click="playRows(newRows, 0, { toggle: false })">
                    <Icon icon="ph:play-fill" class="h-3.5 w-3.5" />
                    {{ t('actions.play') }}
                  </button>
                </div>
              </header>
              <ol class="rank-list">
                <li v-for="(row, i) in shownNew" :key="row.key">
                  <div
                    class="rank press"
                    role="button"
                    tabindex="0"
                    :class="{ 'is-current': isRowCurrent(row), 'is-gone': row.gone }"
                    :title="`${row.title}. ${row.artistText}`"
                    @click="playRows(newRows, i)"
                    @keydown.enter.prevent="playRows(newRows, i)"
                    @contextmenu="openContextMenu($event, trackMenu([row], { source: newRows }))"
                  >
                    <span class="rank-n"><Icon icon="ph:sparkle-fill" class="ml-auto h-3.5 w-3.5 text-accent" /></span>
                    <CoverImage :src="row.cover" radius="sm" :size="44" class="rank-cover" />
                    <span class="rank-text">
                      <span class="rank-title">{{ row.title }}</span>
                      <span class="rank-sub">{{ row.artistText || t('common.unknownArtist') }}</span>
                    </span>
                    <span class="rank-plays">{{ t('stats.playCount', { count: row.plays }) }}</span>
                    <span class="rank-time">{{ durationText(row.seconds, t) }}</span>
                  </div>
                </li>
              </ol>
              <button v-if="newRows.length > FIRST" class="more-btn" @click="allNew = !allNew">
                {{ allNew ? t('explore.showLess') : t('home.showAll') }}
              </button>
            </section>

            <!-- A shelf's cards have their own padding: pulled out by that
                 much, their pictures line up with everything above. -->
            <div v-show="shown('artists')" class="stats-shelves">
              <Shelf v-if="data.top_artists.length" :title="t('stats.topArtists')">
                <MediaCard
                  v-for="a in data.top_artists.slice(0, 16)"
                  :key="a.name"
                  :item="{ name: a.name, cover: artistPicture(a), fallback: coverURL(a.cover) }"
                  kind="artist"
                  :subtitle-text="`${t('stats.playCount', { count: a.plays })} · ${durationText(a.seconds, t)}`"
                  @open="openArtist(a)"
                />
              </Shelf>

              <Shelf v-if="data.top_albums.length" :title="t('stats.topAlbums')">
                <MediaCard
                  v-for="a in data.top_albums.slice(0, 16)"
                  :key="a.name + a.artist"
                  :item="{ name: a.name, cover: coverURL(a.cover) }"
                  kind="album"
                  :subtitle-text="`${a.artist} · ${t('stats.playCount', { count: a.plays })}`"
                  @open="openAlbum(a)"
                />
              </Shelf>
            </div>
          </template>
        </div>
      </template>
    </div>
  </div>
</template>

<script>
import { ref as moduleRef } from 'vue'
const statsTab = moduleRef('overview')
</script>

<script setup>
import { useAccount } from '/src/model/account'
import { loadYtmStatus, syncLine, syncSoon, ytmSyncOn, ytmSyncing } from '/src/model/ytmSync'
import { ref, shallowRef, computed, watch, onActivated, onDeactivated } from 'vue'
import { useRouter } from 'vue-router'
import { Icon } from '@iconify/vue'
import { useListens } from '/src/model/listens'
import { useLibrary, albumRoute } from '/src/model/library'
import { useUi } from '/src/model/ui'
import { useArtistLinks } from '/src/model/artistLinks'
import { usePlaylists, entryRow, coverURL } from '/src/model/playlists'
import { playRows, isRowCurrent, trackMenu } from '/src/model/tracks'
import { openContextMenu } from '/src/model/contextMenu'
import { onRefresh } from '/src/model/useRefresh'
import {
  axisLabels,
  bucketTitle,
  change,
  durationText,
  hourText,
  peakHour,
  timeScale,
} from '/src/model/statsFormat'
import { weekStart } from '/src/model/weekStart'
import { useI18n } from '/src/i18n'
import { haptic } from '/src/desktop/bridge'
import ViewHeader from '/src/components/ui/ViewHeader.vue'
import EmptyState from '/src/components/ui/EmptyState.vue'
import BarChart from '/src/components/ui/BarChart.vue'
import CoverImage from '/src/components/ui/CoverImage.vue'
import Shelf from '/src/components/ui/Shelf.vue'
import MediaCard from '/src/components/MediaCard.vue'

// Your listening, added up: how much, what most, and when. All of it from
// the app's own history (model/listens.js), which never leaves this computer.

const { t, locale } = useI18n()
// YouTube Music's history, counted here too, and when it was brought in.
const account = useAccount()
const router = useRouter()
const ui = useUi()
const lib = useLibrary()
const listens = useListens()
const artistLinks = useArtistLinks()
const playlists = usePlaylists()

lib.ensureLoaded()

// A phone's four parts of the page (see the tabs above): kept while the app
// runs, so coming back finds the same one.
const TABS = [
  { id: 'overview', label: 'stats.tabOverview', icon: 'ph:chart-pie-slice' },
  { id: 'songs', label: 'stats.tabSongs', icon: 'ph:music-notes' },
  { id: 'artists', label: 'stats.artists', icon: 'ph:microphone-stage' },
  { id: 'when', label: 'stats.tabWhen', icon: 'ph:clock' },
]
const phone = computed(() => ui.isCompact.value)
const tab = statsTab
function pickTab(id) {
  if (tab.value === id) return
  tab.value = id
  haptic('tick')
}
function shown(id) {
  return !phone.value || tab.value === id
}

const PERIODS = [
  { days: 7, label: 'stats.days7', short: 'stats.days7Short', before: 'stats.before7' },
  { days: 30, label: 'stats.days30', short: 'stats.days30Short', before: 'stats.before30' },
  { days: 365, label: 'stats.days365', short: 'stats.days365Short', before: 'stats.before365' },
  { days: 0, label: 'stats.ever', before: '' },
]
const DAYS_KEY = 'dn.statsDays'
function storedDays() {
  try {
    const raw = localStorage.getItem(DAYS_KEY)
    // Nothing stored is not "0": that is All time, and the page opened on
    // it the first time.
    const v = raw === null ? NaN : Number(raw)
    return PERIODS.some((p) => p.days === v) ? v : 30
  } catch {
    return 30
  }
}
const days = ref(storedDays())
function setDays(v) {
  days.value = v
  try {
    localStorage.setItem(DAYS_KEY, String(v))
  } catch {
    // remembered for this run only
  }
}

const data = shallowRef(null)
const loading = ref(false)
const failed = ref(false)
// Only the answer to the latest question is shown: switching from a year to
// a week and back must not leave the week's figures under the year's name.
let asked = 0
let seenEpoch = -1
async function load() {
  const mine = ++asked
  loading.value = true
  seenEpoch = listens.listensEpoch.value
  try {
    const got = await listens.fetchStats(days.value)
    if (mine !== asked) return
    data.value = got
    failed.value = false
  } catch {
    if (mine === asked) failed.value = true
  } finally {
    if (mine === asked) loading.value = false
  }
}
watch(days, load, { immediate: true })
// What was played on YouTube Music meanwhile comes in as the page opens.
loadYtmStatus()
syncSoon()

// A song that ends while the page is open is counted on it there and then;
// one that ends while it is away, when it comes back.
let active = true
watch(listens.listensEpoch, () => {
  if (active) load()
})
onActivated(() => {
  active = true
  syncSoon()
  if (seenEpoch !== listens.listensEpoch.value) load()
})
onDeactivated(() => {
  active = false
})
onRefresh(load)

const sinceDate = computed(() =>
  data.value && data.value.first
    ? new Intl.DateTimeFormat(locale.value, { day: 'numeric', month: 'long', year: 'numeric' }).format(
        new Date(data.value.first * 1000)
      )
    : ''
)

function number(n) {
  return new Intl.NumberFormat(locale.value).format(n || 0)
}

// ----- against the stretch before ---------------------------------------------
const trend = computed(() =>
  data.value && data.value.previous ? change(data.value.seconds, data.value.previous.seconds) : null
)
const trendText = computed(() => {
  const period = PERIODS.find((p) => p.days === (data.value ? data.value.days : days.value))
  const before = period && period.before ? t(period.before) : ''
  if (!trend.value || !before) return ''
  if (trend.value.direction === 'same') return t('stats.same', { period: before })
  return t(trend.value.direction === 'up' ? 'stats.up' : 'stats.down', {
    percent: trend.value.percent,
    period: before,
  })
})

// ----- the charts -------------------------------------------------------------
const dayBars = computed(() =>
  data.value.buckets.map((b) => ({
    key: b.label,
    value: b.seconds,
    title: bucketTitle(b.label, data.value.bucket, locale.value),
    text: durationText(b.seconds, t),
    note: b.plays ? t('stats.playCount', { count: b.plays }) : '',
  }))
)
const dayScale = computed(() => timeScale(Math.max(0, ...data.value.buckets.map((b) => b.seconds)), t))
const dayLabels = computed(() =>
  axisLabels(
    data.value.buckets.map((b) => b.label),
    data.value.bucket,
    locale.value,
    // A phone's chart has room for fewer dates under it.
    phone.value ? 5 : 8
  )
)

const peak = computed(() => peakHour(data.value.by_hour))
const hourBars = computed(() =>
  data.value.by_hour.map((seconds, hour) => ({
    key: hour,
    value: seconds,
    title: hourText(hour, locale.value),
    text: durationText(seconds, t),
  }))
)
const hourScale = computed(() => timeScale(Math.max(0, ...data.value.by_hour), t))
const hourLabels = computed(() =>
  [0, 6, 12, 18].map((hour) => ({ index: hour, text: hourText(hour, locale.value) }))
)

// ----- what was played most ---------------------------------------------------
const FIRST = 10
const allSongs = ref(false)
watch(days, () => {
  allSongs.value = false
})
// Rows the way a playlist makes them: from the library when the song is
// saved, from YouTube when it is not.
const songRows = computed(() => {
  // Re-made when the library is read again: a song saved since plays from disk.
  void lib.tracks.value
  return ((data.value && data.value.top_songs) || []).map((song, i) => ({
    ...entryRow(song, i),
    plays: song.plays,
    seconds: song.seconds,
  }))
})
const shownSongs = computed(() => (allSongs.value ? songRows.value : songRows.value.slice(0, FIRST)))
const topPlays = computed(() => Math.max(1, ...songRows.value.map((r) => r.plays)))

// ----- the moments -------------------------------------------------------
function dayText(iso, options = { weekday: 'long', day: 'numeric', month: 'long' }) {
  const [y, m, d] = String(iso || '').split('-').map(Number)
  if (!y) return ''
  return new Intl.DateTimeFormat(locale.value, options).format(new Date(y, (m || 1) - 1, d || 1))
}
const moments = computed(() => {
  const h = data.value && data.value.highlights
  if (!h) return []
  const out = []
  if (h.best_day && h.active_days > 1) {
    out.push({ id: 'day', icon: 'ph:trophy-fill', label: t('stats.hlBestDay'), value: durationText(h.best_day.seconds, t), note: dayText(h.best_day.date) })
  }
  if (h.session && h.session.plays > 1) {
    const date = dayText(localIso(h.session.start), { day: 'numeric', month: 'long' })
    out.push({ id: 'session', icon: 'ph:headphones-fill', label: t('stats.hlSession'), value: durationText(h.session.seconds, t), note: t('stats.hlSessionNote', { count: h.session.plays, date }) })
  }
  if (h.per_day && h.active_days > 1) {
    out.push({ id: 'average', icon: 'ph:calendar-check-fill', label: t('stats.hlAverage'), value: durationText(h.per_day, t), note: t('stats.hlActiveDays', { count: h.active_days }) })
  }
  if (h.new_songs) {
    out.push({
      id: 'new',
      icon: 'ph:sparkle-fill',
      label: t('stats.hlNew'),
      value: t('stats.hlNewValue', { count: h.new_songs }),
      note: h.new_artists ? t('stats.hlNewArtists', { count: h.new_artists }) : t('stats.hlNewKnown'),
    })
  }
  if (h.repeat && h.repeat.song) {
    out.push({
      id: 'repeat',
      icon: 'ph:repeat-fill',
      label: t('stats.hlRepeat'),
      value: h.repeat.song.title || '',
      note: t('stats.hlRepeatNote', { count: h.repeat.plays, date: dayText(h.repeat.date, { day: 'numeric', month: 'long' }) }),
    })
  }
  return out
})
// A time as the date it fell on here, "2026-10-14".
function localIso(seconds) {
  const d = new Date(seconds * 1000)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

// ----- the week, in the order this listener's week runs ----------------------
// 5 January 2026 was a Monday: day i of the server's week (Monday 0) is the
// 5th plus i.
function weekdayName(i, style) {
  return new Intl.DateTimeFormat(locale.value, { weekday: style }).format(new Date(2026, 0, 5 + i))
}
const weekOrder = computed(() => Array.from({ length: 7 }, (_, i) => (weekStart.value + i) % 7))
const weekBars = computed(() => {
  const week = (data.value && data.value.by_weekday) || []
  if (!week.some((s) => s > 0)) return []
  return weekOrder.value.map((d) => ({
    key: d,
    value: week[d] || 0,
    title: weekdayName(d, 'long'),
    text: durationText(week[d] || 0, t),
  }))
})
const weekScale = computed(() => timeScale(Math.max(0, ...((data.value && data.value.by_weekday) || [0])), t))
const weekLabels = computed(() => weekOrder.value.map((d, index) => ({ index, text: weekdayName(d, 'short') })))
const weekPeak = computed(() => {
  const week = (data.value && data.value.by_weekday) || []
  const most = Math.max(0, ...week)
  return most > 0 ? weekdayName(week.indexOf(most), 'long') : ''
})

// ----- new to you ---------------------------------------------------------
const allNew = ref(false)
watch(days, () => {
  allNew.value = false
})
const newRows = computed(() => {
  void lib.tracks.value
  return ((data.value && data.value.discoveries) || []).map((song, i) => ({
    ...entryRow(song, i),
    plays: song.plays,
    seconds: song.seconds,
  }))
})
const shownNew = computed(() => (allNew.value ? newRows.value : newRows.value.slice(0, FIRST)))
function saveNew() {
  const period = PERIODS.find((p) => p.days === days.value)
  playlists.createPlaylist(newRows.value, {
    name: t('stats.newPlaylistName', { period: t(period.label) }),
  })
}

function onSongMenu(e, row) {
  openContextMenu(e, trackMenu([row], { source: songRows.value }))
}

function saveTop() {
  const period = PERIODS.find((p) => p.days === days.value)
  playlists.createPlaylist(songRows.value, {
    name: t('stats.topPlaylistName', { period: t(period.label) }),
  })
}

const savedArtists = computed(() => new Set(lib.artists.value.map((a) => a.name)))
function artistPicture(a) {
  return artistLinks.artistPhoto(a.name, 220) || coverURL(a.cover)
}
function openArtist(a) {
  // Their page in the library when there is one: it has what is saved of
  // theirs first, and the rest of their music under it.
  if (savedArtists.value.has(a.name)) router.push({ name: 'Artist', params: { name: a.name } })
  else if (a.id) router.push({ name: 'ExploreArtist', params: { id: a.id } })
  else router.push({ name: 'Search', params: { query: a.name } })
}
function openAlbum(a) {
  const saved = lib.albums.value.find(
    (x) => x.name.toLowerCase() === a.name.toLowerCase() && x.artist.toLowerCase() === a.artist.toLowerCase()
  )
  if (saved) router.push(albumRoute(saved))
  else if (a.album_id) router.push({ name: 'ExploreAlbum', params: { id: a.album_id } })
  else router.push({ name: 'Search', params: { query: `${a.artist} ${a.name}`.trim() } })
}
</script>

<style scoped>
.stats-source.is-quiet {
  padding-top: 8px;
  padding-bottom: 8px;
}
.stats-source-busy {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.stats-source {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
  padding: 8px 10px 8px 12px;
  border-radius: 12px;
  font-size: 13px;
  color: rgb(var(--c-fg) / 0.75);
  background: rgb(var(--c-tint) / 0.05);
}
.stats-source-mark {
  color: #ff3b52;
}
/* A phone: the button under the words, the card's width; beside them it
   squeezed them into half the line. */
html.is-compact .stats-source:has(> .btn) {
  flex-wrap: wrap;
  padding: 12px;
}
html.is-compact .stats-source > .btn {
  flex: 1 1 100%;
  justify-content: center;
  height: 40px;
}
.stats-source-line {
  display: block;
  font-size: 12px;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.stats-source-both {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 700;
  color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.12);
}
.stats {
  container: stats / inline-size;
}
.stats-off {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
  padding: 10px 14px;
  border-radius: 10px;
  background: rgb(var(--c-warn) / 0.12);
  font-size: 13px;
}
.stats-body {
  margin-top: 18px;
  transition: opacity 0.15s ease;
}
.stats-body.is-stale {
  opacity: 0.55;
}
.stats-none {
  margin: 28px 0;
  font-size: 13.5px;
  color: rgb(var(--c-fg) / var(--fg-60));
}

/* ----- the figures ----- */
.tiles {
  display: grid;
  grid-template-columns: 1.5fr repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.tile {
  min-width: 0;
  padding: 16px 18px;
  border-radius: 12px;
  border: 1px solid rgb(var(--c-tint) / 0.06);
  background: rgb(var(--c-raised));
}
.tile-label {
  font-size: 12.5px;
  font-weight: 600;
  color: rgb(var(--c-fg) / var(--fg-60));
}
/* Proportional figures: a number this size set in tabular ones looks as if
   it had been typed with spaces in it. */
.tile-value {
  margin-top: 4px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-display, inherit);
  font-size: 26px;
  font-weight: 700;
  /* Room for the bottom of a "y": it was cut off at anything less. */
  line-height: 1.3;
  letter-spacing: -0.02em;
}
/* The one figure the page leads with. */
.tile.is-hero .tile-value {
  font-size: 48px;
  letter-spacing: -0.03em;
}
.tile-note {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-top: 6px;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / var(--fg-60));
}
@container stats (max-width: 860px) {
  .tiles {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .tile.is-hero {
    grid-column: 1 / -1;
  }
}
@container stats (max-width: 520px) {
  /* A phone: the lead figure across, the other three side by side under it. */
  .tiles {
    gap: 8px;
  }
  .tile:not(.is-hero) {
    padding: 12px 12px 13px;
  }
  .tile:not(.is-hero) .tile-label {
    font-size: 11.5px;
  }
  .tile:not(.is-hero) .tile-value {
    font-size: 22px;
  }
  .tile:not(.is-hero) .tile-note {
    font-size: 11.5px;
    line-height: 1.3;
  }
  .tile.is-hero .tile-value {
    font-size: 38px;
  }
}
/* A phone's periods: four even parts, the whole width. */
html.is-compact .seg {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  width: 100%;
}
html.is-compact .seg-item {
  justify-content: center;
  padding: 0 4px;
}

/* ----- the charts ----- */
.charts {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 10px;
  margin-top: 10px;
}
.charts > .panel:first-child {
  grid-column: 1 / -1;
}
@container stats (max-width: 860px) {
  .charts {
    grid-template-columns: minmax(0, 1fr);
  }
}
.panel {
  min-width: 0;
  padding: 18px 20px 14px;
  border-radius: 12px;
  border: 1px solid rgb(var(--c-tint) / 0.06);
  background: rgb(var(--c-raised));
}
.panel-title {
  font-size: 15px;
  font-weight: 700;
}
.panel-sub {
  margin-top: 2px;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.panel :deep(.bc) {
  margin-top: 22px;
}

/* ----- played most ----- */
.top {
  margin: 30px 0 28px;
}
.top-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 16px;
  margin-bottom: 8px;
}
.top-title {
  font-size: 24px;
  font-weight: 700;
  letter-spacing: -0.015em;
}
.top-sub {
  margin-top: 2px;
  font-size: 13px;
  color: rgb(var(--c-fg) / var(--fg-60));
}

/* ----- the moments ----- */
.moments {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  gap: 10px;
  margin-top: 10px;
}
.moment {
  --m: var(--c-accent);
  min-width: 0;
  padding: 14px 16px;
  border-radius: 12px;
  border: 1px solid rgb(var(--c-tint) / 0.06);
  background:
    radial-gradient(120% 90% at 100% 0%, rgb(var(--m) / 0.14), transparent 60%),
    rgb(var(--c-raised));
}
.moment.is-day {
  --m: 245 166 35;
}
.moment.is-session {
  --m: 80 155 245;
}
.moment.is-average {
  --m: 29 185 84;
}
.moment.is-new {
  --m: 175 40 150;
}
.moment.is-repeat {
  --m: 232 17 91;
}
.moment-icon {
  display: inline-grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border-radius: 8px;
  background: rgb(var(--m) / 0.18);
  color: rgb(var(--m));
}
.moment-label {
  margin-top: 10px;
  font-size: 12px;
  font-weight: 600;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.moment-value {
  margin-top: 2px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 19px;
  font-weight: 800;
  letter-spacing: -0.01em;
}
.moment-note {
  margin-top: 2px;
  font-size: 12px;
  color: rgb(var(--c-fg) / var(--fg-60));
}
/* A phone: two to a row. */
@container stats (max-width: 520px) {
  .moments {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
  }
  .moment {
    padding: 12px 13px;
  }
  .moment-value {
    font-size: 17px;
  }
}
.rank-list {
  margin: 0;
  padding: 0;
  list-style: none;
}
.rank {
  display: flex;
  align-items: center;
  gap: 14px;
  height: 56px;
  padding: 0 12px 0 8px;
  border-radius: 6px;
  outline: none;
}
.rank:hover,
.rank:focus-visible {
  background: rgb(var(--c-tint) / 0.06);
}
.rank:focus-visible {
  box-shadow: inset 0 0 0 2px rgb(var(--c-accent) / 0.7);
}
.rank.is-gone {
  opacity: 0.45;
}
.rank-n {
  width: 22px;
  flex-shrink: 0;
  text-align: right;
  font-size: 14px;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.rank-cover {
  width: 44px;
  height: 44px;
  flex-shrink: 0;
}
.rank-text {
  min-width: 0;
  flex: 1 1 0;
}
.rank-title,
.rank-sub {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rank-title {
  font-size: 14px;
  font-weight: 600;
}
.rank.is-current .rank-title {
  color: rgb(var(--c-accent));
}
.rank-sub {
  font-size: 12.5px;
  color: rgb(var(--c-fg) / var(--fg-55));
}
/* How each song stands against the one played most. */
.rank-meter {
  width: 22%;
  max-width: 220px;
  height: 4px;
  flex-shrink: 0;
  border-radius: 999px;
  background: rgb(var(--c-accent) / 0.16);
}
.rank-meter > span {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: rgb(var(--c-accent));
}
.rank-plays,
.rank-time {
  flex-shrink: 0;
  font-size: 12.5px;
  text-align: right;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.rank-plays {
  width: 76px;
  color: rgb(var(--c-fg) / 0.85);
}
.rank-time {
  width: 84px;
  color: rgb(var(--c-fg) / var(--fg-55));
}
@container stats (max-width: 720px) {
  .rank-meter,
  .rank-time {
    display: none;
  }
}
.stats-shelves {
  margin: 0 -10px;
}
.more-btn {
  margin: 8px 0 0 8px;
  font-size: 13px;
  font-weight: 700;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.more-btn:hover {
  color: rgb(var(--c-fg));
  text-decoration: underline;
}

/* --- A phone's tabs ---------------------------------------------------------- */
.stats-tabs {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  margin: 4px 0 16px;
  border-bottom: 1px solid rgb(var(--c-tint) / 0.1);
}
.stats-tab {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  min-width: 0;
  padding: 8px 2px 10px;
  font-size: 12.5px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.6);
  transition: color 0.15s ease;
}
.stats-tab span {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.stats-tab.is-active {
  color: rgb(var(--c-fg));
}
.stats-tab::after {
  content: '';
  position: absolute;
  left: 22%;
  right: 22%;
  bottom: -1px;
  height: 3px;
  border-radius: 3px 3px 0 0;
  background: rgb(var(--c-accent));
  transform: scaleX(0);
  transition: transform 0.2s cubic-bezier(0.2, 0, 0, 1);
}
.stats-tab.is-active::after {
  transform: scaleX(1);
}
/* Held under the top bar while a tab scrolls, in the bar's own colour, so
   the others are a tap away from anywhere in a long list. */
html.is-compact .stats-tabs {
  position: sticky;
  top: var(--sticky-top, 0px);
  z-index: 6;
  margin-inline: -16px;
  padding-inline: 16px;
  background: rgb(var(--c-panel) / 0.97);
}
</style>
