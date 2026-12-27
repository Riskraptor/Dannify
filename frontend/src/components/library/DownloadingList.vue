<template>
  <!-- Songs on their way into Downloaded, at the top of it: each with how
       far it has got, and what can be done about it there and then. One
       place for the music on this device, not a second page beside it. -->
  <section v-if="items.length" class="dl view-pad" :aria-label="t('downloads.comingTitle')">
    <header class="dl-head">
      <span class="dl-head-icon" :class="{ 'is-failed': !active.length }">
        <Icon :icon="active.length ? 'ph:download-simple-bold' : 'ph:warning-bold'" class="h-5 w-5" />
      </span>
      <div class="min-w-0 flex-1">
        <p class="dl-title">
          {{ active.length ? t('downloads.comingTitle') : t('downloads.summaryFailed', { count: failed.length }) }}
        </p>
        <p class="dl-sub">{{ summary }}</p>
      </div>
      <div class="dl-head-acts">
        <button v-if="failed.length" class="btn btn-pill press h-8" @click="retryAll">
          <Icon icon="ph:arrow-clockwise-bold" class="h-4 w-4" />
          {{ t('downloads.retryFailed') }}
        </button>
        <button class="btn-ghost h-8 press" @click="stopAll">
          <Icon icon="ph:x-circle" class="h-4 w-4" />
          {{ active.length ? t('downloads.stopAll') : t('downloads.clearFailed') }}
        </button>
      </div>
    </header>
    <!-- How far the whole batch has got. -->
    <div v-if="active.length" class="dl-total" aria-hidden="true">
      <span :style="{ width: `${Math.max(2, totalPercent)}%` }" />
    </div>

    <ul class="dl-list">
      <li v-for="item in shown" :key="keyOf(item)" class="dl-row" :class="`is-${stateOf(item)}`" @contextmenu="onMenu($event, item)">
        <CoverImage :src="coverOf(item)" radius="sm" class="dl-cover h-11 w-11" />
        <div class="dl-words min-w-0 flex-1">
          <p class="truncate text-[14px] font-medium" dir="auto">{{ item.song.name }}</p>
          <p class="dl-state truncate" :class="{ 'is-error': stateOf(item) === 'error' }">
            <template v-if="stateOf(item) === 'error'">{{ item.message === 'switched_off' ? t('control.downloadsStopped') : t('downloads.statusError') }} · {{ artistsOf(item.song) }}</template>
            <template v-else-if="stateOf(item) === 'queued'">{{ t('downloads.statusQueued') }} · {{ artistsOf(item.song) }}</template>
            <template v-else>{{ stageLabel(item) }}<template v-if="!isWarmingUp(item)"> · {{ Math.round(item.progress || 0) }}%</template></template>
          </p>
          <div v-if="stateOf(item) === 'active'" class="progress-track mt-1" :class="{ 'is-indeterminate': isWarmingUp(item) }">
            <div class="progress-fill" :style="isWarmingUp(item) ? null : { width: `${Math.max(2, item.progress || 0)}%` }" />
          </div>
        </div>
        <div class="dl-acts">
          <button v-if="stateOf(item) === 'error'" class="icon-btn is-round press" :title="t('common.retry')" :aria-label="t('common.retry')" @click="retry(item)">
            <Icon icon="ph:arrow-clockwise-bold" class="h-4 w-4" />
          </button>
          <button
            class="icon-btn is-round press"
            :title="stateOf(item) === 'error' ? t('downloads.removeFromList') : t('downloads.stopOne')"
            :aria-label="stateOf(item) === 'error' ? t('downloads.removeFromList') : t('downloads.stopOne')"
            @click="dm.remove(item.song)"
          >
            <Icon icon="ph:x-bold" class="h-4 w-4" />
          </button>
        </div>
      </li>
    </ul>
    <button v-if="items.length > COLLAPSED" class="dl-more press" @click="open = !open">
      {{ open ? t('downloads.showFewer') : t('downloads.showAll', { count: items.length }) }}
      <Icon :icon="open ? 'ph:caret-up-bold' : 'ph:caret-down-bold'" class="h-3.5 w-3.5" />
    </button>
  </section>
</template>

<script setup>
import { ref, computed } from 'vue'
import { Icon } from '@iconify/vue'
import { useProgressTracker, useDownloadManager } from '/src/model/download'
import { openContextMenu } from '/src/model/contextMenu'
import { confirmDialog } from '/src/model/dialog'
import { useI18n } from '/src/i18n'
import { stopIfOff } from '/src/model/control'
import CoverImage from '/src/components/ui/CoverImage.vue'

// A few rows, then the rest a tap away: a hundred songs on their way would
// otherwise push the songs already here off the screen.
const COLLAPSED = 4
const OPEN_LIMIT = 200

const { t } = useI18n()
const pt = useProgressTracker()
const dm = useDownloadManager()
const open = ref(false)

const STAGE_KEYS = {
  'Finding source': 'downloads.stageFinding',
  Preparing: 'downloads.stagePreparing',
  Connecting: 'downloads.stageConnecting',
  Downloading: 'downloads.statusDownloading',
  Converting: 'downloads.stageConverting',
  Tagging: 'downloads.stageTagging',
}

function stateOf(item) {
  if (item.isErrored()) return 'error'
  if (item.isDownloaded()) return 'done'
  if (item.isDownloading() || (item.progress || 0) > 0) return 'active'
  return 'queued'
}
// Before the first bytes there is no count to show: the bar sweeps.
function isWarmingUp(item) {
  return (item.progress || 0) < 4
}
function stageLabel(item) {
  const key = STAGE_KEYS[item.message]
  return key ? t(key) : item.message || t('downloads.statusDownloading')
}
function keyOf(item) {
  return String(item.song.song_id || item.song.url || item.song.name)
}

// A song on its way has no artwork of its own yet: its video's picture
// meanwhile, rather than an empty square.
function coverOf(item) {
  const song = item.song || {}
  if (song.cover_url) return song.cover_url
  const id = [song.video_id, song.song_id].find((v) => typeof v === 'string' && /^[A-Za-z0-9_-]{11}$/.test(v)) ||
    (String(song.url || '').match(/[?&]v=([A-Za-z0-9_-]{11})/) || [])[1]
  return id ? `https://i.ytimg.com/vi/${id}/mqdefault.jpg` : ''
}
function artistsOf(song) {
  if (Array.isArray(song.artists) && song.artists.length) return song.artists.join(', ')
  return song.artist || t('common.unknownArtist')
}

// What is not here yet: on its way, waiting, or failed. Finished ones are
// the songs below.
const items = computed(() => {
  const rank = { error: 0, active: 1, queued: 2 }
  return pt.downloadQueue.value.filter((it) => stateOf(it) !== 'done').sort((a, b) => rank[stateOf(a)] - rank[stateOf(b)])
})
const active = computed(() => items.value.filter((it) => stateOf(it) !== 'error'))
const failed = computed(() => items.value.filter((it) => stateOf(it) === 'error'))
const shown = computed(() => items.value.slice(0, open.value ? OPEN_LIMIT : COLLAPSED))
const totalPercent = computed(() => {
  const list = active.value
  if (!list.length) return 0
  return list.reduce((sum, it) => sum + (it.progress || 0), 0) / list.length
})
const summary = computed(() => {
  const parts = []
  if (active.value.length) parts.push(t('downloads.summaryActive', { count: active.value.length }))
  if (failed.value.length && active.value.length) parts.push(t('downloads.summaryFailed', { count: failed.value.length }))
  if (!active.value.length) parts.push(t('downloads.failedHint'))
  return parts.join(' · ')
})

function retry(item) {
  // Still switched off: said, and the row stays as it is.
  if (stopIfOff('downloads')) return
  item.setDownloading()
  item.progress = 0
  item.message = ''
  dm.downloadSongs([item.song])
}
function retryAll() {
  for (const item of failed.value) retry(item)
}
// Stopping is asked about while songs are still coming: that is all it
// stops. Failed ones are just taken off the list.
async function stopAll() {
  if (active.value.length) {
    const ok = await confirmDialog({
      title: t('downloads.stopAll'),
      message: t('downloads.stopAllPrompt', { count: active.value.length }),
      confirmText: t('downloads.stopAll'),
      icon: 'ph:x-circle',
    })
    if (!ok) return
  }
  for (const item of [...items.value]) dm.remove(item.song)
}

function onMenu(e, item) {
  const s = stateOf(item)
  openContextMenu(e, [
    s === 'error' && { label: t('common.retry'), icon: 'ph:arrow-clockwise', action: () => retry(item) },
    {
      label: s === 'error' ? t('downloads.removeFromList') : t('downloads.stopOne'),
      icon: 'ph:x',
      action: () => dm.remove(item.song),
    },
  ])
}
</script>

<style scoped>
.dl {
  display: grid;
  gap: 10px;
  margin: 4px 0 18px;
}
.dl-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}
.dl-head-icon {
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  flex-shrink: 0;
  border-radius: 12px;
  background: rgb(var(--c-accent) / 0.15);
  color: rgb(var(--c-accent));
}
.dl-head-icon.is-failed {
  background: rgb(var(--c-danger) / 0.15);
  color: rgb(var(--c-danger));
}
.dl-title {
  font-size: 15px;
  font-weight: 700;
}
.dl-sub {
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.6);
}
.dl-head-acts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.dl-total {
  height: 4px;
  overflow: hidden;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.1);
}
.dl-total span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: rgb(var(--c-accent));
  transition: width 0.4s ease;
}
.dl-list {
  display: grid;
  gap: 2px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.dl-row {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 60px;
  padding: 6px 8px;
  border-radius: 8px;
}
.dl-row:hover {
  background: rgb(var(--c-tint) / 0.05);
}
.dl-cover {
  flex-shrink: 0;
}
.dl-state {
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.6);
}
.dl-state.is-error {
  color: rgb(var(--c-danger));
}
.dl-acts {
  display: flex;
  flex-shrink: 0;
  gap: 2px;
}
.dl-acts .icon-btn {
  width: 36px;
  height: 36px;
}
html.is-touch .dl-acts .icon-btn {
  width: 44px;
  height: 44px;
}
.dl-more {
  display: inline-flex;
  align-items: center;
  justify-self: start;
  gap: 6px;
  height: 36px;
  padding: 0 14px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.07);
  font-size: 13px;
  font-weight: 600;
}
.dl-more:hover {
  background: rgb(var(--c-tint) / 0.12);
}
</style>
