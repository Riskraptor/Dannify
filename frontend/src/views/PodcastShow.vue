<template>
  <div class="show pb-12">
    <div v-if="busy && !page" class="view-pad sh-ghost">
      <div class="skeleton sh-ghost-art" />
      <div class="skeleton sh-ghost-line" />
      <div v-for="n in 6" :key="n" class="skeleton sh-ghost-row" />
    </div>
    <div v-else-if="error && !page" class="view-pad sh-failed">
      <OfflineCard v-if="error === 'offline'" compact :text="t('podcasts.failed')" />
      <template v-else>
        <p>{{ t('podcasts.failed') }}</p>
        <button class="btn btn-pill" @click="load">{{ t('radio.tryAgain') }}</button>
      </template>
    </div>

    <template v-else-if="page">
      <header class="sh-head view-pad">
        <CoverImage :src="page.cover_url" radius="lg" class="sh-art" eager />
        <div class="sh-words">
          <p class="sh-kind">{{ t('explore.podcast') }}</p>
          <h1 class="sh-title">{{ page.name }}</h1>
          <p v-if="page.author" class="sh-author">{{ page.author }}</p>
          <p class="sh-count">{{ t('podcasts.episodes', { count: episodes.length }) }}</p>
        </div>
      </header>
      <div class="sh-actions view-pad">
        <button class="btn-accent btn-pill sh-play" :disabled="!episodes.length" @click="playFirst">
          <Icon icon="ph:play-fill" class="h-5 w-5" />
          {{ resumeIndex >= 0 ? t('podcasts.resume') : t('podcasts.latest') }}
        </button>
        <button class="btn btn-pill sh-sub" :class="{ 'is-on': subscribed }" :aria-pressed="subscribed" @click="toggle">
          <Icon :icon="subscribed ? 'ph:check' : 'ph:plus'" class="h-5 w-5" />
          {{ subscribed ? t('podcasts.subscribed') : t('podcasts.subscribe') }}
        </button>
      </div>
      <p v-if="page.description" class="sh-about view-pad" :class="{ 'is-open': aboutOpen }" @click="aboutOpen = !aboutOpen">{{ page.description }}</p>

      <ul class="sh-eps view-pad" role="list">
        <li v-for="(e, i) in episodes" :key="e.video_id" class="sh-ep" :class="{ 'is-current': isCurrent(e), 'is-done': progress(e) && progress(e).done }">
          <button class="sh-ep-main" @click="play(i)">
            <span class="sh-ep-title">{{ e.name }}</span>
            <span class="sh-ep-sub">
              <template v-if="progress(e) && progress(e).done">
                <Icon icon="ph:check-circle-fill" class="h-4 w-4 text-accent" /> {{ t('podcasts.played') }}
              </template>
              <template v-else-if="progress(e) && progress(e).at">{{ t('podcasts.left', { minutes: minutesLeft(progress(e)) }) }}</template>
              <template v-else-if="e.duration">{{ lengthOf(e.duration) }}</template>
            </span>
            <span v-if="progress(e) && progress(e).at && !progress(e).done" class="sh-bar" aria-hidden="true">
              <i :style="{ width: `${heardShare(progress(e)) * 100}%` }" />
            </span>
          </button>
          <button class="sh-more press" :aria-label="t('actions.more')" @click="onMenu($event, e, i)">
            <Icon icon="ph:dots-three-vertical-bold" class="h-5 w-5" />
          </button>
        </li>
      </ul>
    </template>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Icon } from '@iconify/vue'
import CoverImage from '/src/components/ui/CoverImage.vue'
import OfflineCard from '/src/components/ui/OfflineCard.vue'
import { radioApi } from '/src/model/radio/api'
import { usePlayer, songToTrack } from '/src/model/player'
import { markPlayed, notePlace } from '/src/model/player/places'
import { heardShare, isSubscribed, minutesLeft, progressOf, subscriptions, toggleSubscription } from '/src/model/podcasts'
import { openContextMenu } from '/src/model/contextMenu'
import { useUi } from '/src/model/ui'
import { haptic } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const route = useRoute()
const player = usePlayer()
const ui = useUi()

const page = ref(null)
const busy = ref(false)
const error = ref('')
const aboutOpen = ref(false)
const id = computed(() => String(route.params.id || ''))

async function load() {
  const want = id.value
  if (!want) return
  busy.value = true
  error.value = ''
  try {
    const res = await radioApi.podcast(want)
    if (want !== id.value) return
    page.value = res.data
    ui.pageTitle.value = res.data.name || ''
  } catch (err) {
    if (want === id.value) error.value = !err || !err.response ? 'offline' : 'failed'
  } finally {
    if (want === id.value) busy.value = false
  }
}
watch(
  id,
  () => {
    page.value = null
    load()
  },
  { immediate: true }
)

// Each episode knows its show, so "Continue listening" can lead back here.
const episodes = computed(() => ((page.value && page.value.tracks) || []).map((e) => ({ ...e, podcast: true, podcast_id: id.value })))
const subscribed = computed(() => {
  void subscriptions.value
  return isSubscribed(id.value)
})
function progress(e) {
  return progressOf(e.video_id)
}
// The newest episode begun and not finished, to go on with.
const resumeIndex = computed(() => episodes.value.findIndex((e) => {
  const p = progress(e)
  return p && p.at > 0 && !p.done
}))
function isCurrent(e) {
  const cur = player.currentTrack.value
  return !!cur && cur.video_id === e.video_id
}
function lengthOf(seconds) {
  const m = Math.round(seconds / 60)
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.max(1, m)} min`
}

// An episode plays, and the ones after it in the list follow it.
function play(i) {
  haptic('tap')
  const e = episodes.value[i]
  if (isCurrent(e)) {
    player.toggle()
    return
  }
  player.setPlaylist(episodes.value.slice(i).map(songToTrack), {
    startIndex: 0,
    from: { kind: 'playlist', name: page.value.name || '', path: route.fullPath },
  })
}
function playFirst() {
  play(resumeIndex.value >= 0 ? resumeIndex.value : 0)
}
function toggle() {
  haptic('tap')
  toggleSubscription({ id: id.value, name: page.value.name, cover: page.value.cover_url, author: page.value.author })
}
function onMenu(ev, e, i) {
  const p = progress(e)
  openContextMenu(
    ev,
    [
      { sheetHead: { title: e.name, sub: page.value.name, cover: e.cover_url || page.value.cover_url } },
      { label: p && p.at && !p.done ? t('podcasts.resume') : t('actions.play'), icon: 'ph:play', action: () => play(i) },
      p && p.done
        ? { label: t('podcasts.markUnplayed'), icon: 'ph:arrow-counter-clockwise', action: () => markPlayed(e.video_id, false) }
        : { label: t('podcasts.markPlayed'), icon: 'ph:check-circle', action: () => markEpisode(e) },
      { label: t('actions.playNext'), icon: 'ph:queue', action: () => player.enqueue([songToTrack(e)], { next: true }) },
    ],
    { anchor: true }
  )
}
// Marked played before it was ever started: a place is made for it first.
function markEpisode(e) {
  if (!progress(e)) {
    const length = e.duration > 60 ? e.duration : 3600
    notePlace(songToTrack(e), length - 1, length)
  }
  markPlayed(e.video_id, true)
}
</script>

<style scoped>
.sh-head {
  display: flex;
  align-items: flex-end;
  gap: 20px;
  padding-top: 24px;
  padding-bottom: 14px;
}
.sh-art {
  flex-shrink: 0;
  width: 168px;
  height: 168px;
  box-shadow: 0 10px 28px rgb(0 0 0 / 0.3);
}
.sh-words {
  min-width: 0;
}
.sh-kind {
  font-size: 12px;
  font-weight: 650;
  color: rgb(var(--c-fg) / 0.7);
}
.sh-title {
  margin-top: 4px;
  font-size: 30px;
  font-weight: 750;
  line-height: 1.15;
  letter-spacing: -0.02em;
  color: rgb(var(--c-fg));
}
.sh-author,
.sh-count {
  margin-top: 4px;
  font-size: 13.5px;
  color: rgb(var(--c-fg) / 0.65);
}
.sh-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  padding-bottom: 10px;
}
.sh-play,
.sh-sub {
  min-height: 48px;
  padding: 0 22px;
  gap: 8px;
  font-size: 15px;
}
.sh-sub.is-on {
  color: rgb(var(--c-accent));
}
.sh-about {
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  margin-bottom: 8px;
  font-size: 13.5px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / 0.7);
  cursor: pointer;
  white-space: pre-line;
}
.sh-about.is-open {
  -webkit-line-clamp: unset;
}
.sh-eps {
  display: flex;
  flex-direction: column;
}
.sh-ep {
  display: flex;
  align-items: center;
  gap: 4px;
  border-bottom: 1px solid rgb(var(--c-tint) / 0.07);
}
.sh-ep-main {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  min-height: 68px;
  justify-content: center;
  padding: 10px 6px;
  border-radius: 12px;
  text-align: start;
}
.sh-ep-main:active,
.sh-ep-main:hover {
  background: rgb(var(--c-tint) / 0.05);
}
.sh-ep-title {
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  font-size: 14.5px;
  font-weight: 600;
  line-height: 1.35;
  color: rgb(var(--c-fg));
}
.is-current .sh-ep-title {
  color: rgb(var(--c-accent));
}
.is-done .sh-ep-title {
  color: rgb(var(--c-fg) / 0.6);
}
.sh-ep-sub {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.6);
}
.sh-bar {
  display: block;
  max-width: 220px;
  height: 4px;
  overflow: hidden;
  border-radius: 99px;
  background: rgb(var(--c-fg) / 0.12);
}
.sh-bar i {
  display: block;
  height: 100%;
  border-radius: 99px;
  background: rgb(var(--c-accent));
}
.sh-more {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 48px;
  height: 48px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.6);
}
.sh-failed {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding-top: 48px;
  text-align: center;
}
.sh-ghost {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-top: 24px;
}
.sh-ghost-art {
  width: 168px;
  height: 168px;
  border-radius: 16px;
}
.sh-ghost-line {
  width: 60%;
  height: 28px;
}
.sh-ghost-row {
  height: 56px;
}
@media (max-width: 600px) {
  .sh-head {
    flex-direction: column;
    align-items: flex-start;
  }
  .sh-art {
    width: 148px;
    height: 148px;
  }
  .sh-title {
    font-size: 24px;
  }
}
</style>
