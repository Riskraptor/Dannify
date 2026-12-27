<template>
  <div class="pods pb-12">
    <ViewHeader :title="t('podcasts.title')" :subtitle="t('podcasts.intro')" />

    <div class="pd-top view-pad">
      <label class="pd-search">
        <Icon icon="ph:magnifying-glass" class="h-5 w-5 shrink-0 text-fg/50" />
        <input
          v-model="query"
          type="search"
          enterkeyhint="search"
          autocomplete="off"
          :placeholder="t('podcasts.search')"
          :aria-label="t('podcasts.search')"
        />
        <button v-if="query" class="pd-clear" :aria-label="t('search.clear')" @click="query = ''">
          <Icon icon="ph:x" class="h-4 w-4" />
        </button>
      </label>
    </div>

    <!-- Searching: shows by name. -->
    <section v-if="searching" class="view-pad pd-section">
      <div v-if="busy && !shows.length" class="pd-grid">
        <div v-for="n in 6" :key="n" class="skeleton pd-ghost" />
      </div>
      <OfflineCard v-else-if="error === 'offline'" compact :text="t('podcasts.failed')" />
      <div v-else-if="error" class="pd-failed">
        <p>{{ t('podcasts.failed') }}</p>
        <button class="btn btn-pill" @click="run">{{ t('radio.tryAgain') }}</button>
      </div>
      <EmptyState v-else-if="!shows.length && !busy" icon="ph:microphone" :title="t('podcasts.noResults')" compact />
      <div v-else class="pd-grid">
        <ShowCard v-for="s in shows" :key="s.browse_id" :show="{ id: s.browse_id, name: s.name, cover: s.cover_url, author: s.author }" />
      </div>
    </section>

    <template v-else>
      <!-- Part-heard episodes, the latest first, each where it was left. -->
      <section v-if="continueListening.length" class="view-pad pd-section">
        <h2 class="section-title">{{ t('podcasts.continue') }}</h2>
        <ul class="pd-eps" role="list">
          <li v-for="p in continueListening" :key="p.ep.v" class="pd-ep">
            <button class="pd-ep-main" @click="playKept(p)">
              <span class="pd-ep-art">
                <CoverImage :src="p.ep.c" :size="56" radius="sm" />
                <span class="pd-ep-play"><Icon icon="ph:play-fill" class="h-5 w-5 text-white" /></span>
              </span>
              <span class="pd-ep-words">
                <span class="pd-ep-title">{{ p.ep.t }}</span>
                <span class="pd-ep-sub">{{ p.ep.s }} · {{ t('podcasts.left', { minutes: minutesLeft(p) }) }}</span>
                <span class="pd-bar" aria-hidden="true"><i :style="{ width: `${heardShare(p) * 100}%` }" /></span>
              </span>
            </button>
            <button class="pd-more press" :aria-label="t('actions.more')" @click="onKeptMenu($event, p)">
              <Icon icon="ph:dots-three-vertical-bold" class="h-5 w-5" />
            </button>
          </li>
        </ul>
      </section>

      <section class="view-pad pd-section">
        <h2 class="section-title">{{ t('podcasts.yours') }}</h2>
        <div v-if="subscriptions.length" class="pd-grid">
          <ShowCard v-for="s in subscriptions" :key="s.id" :show="s" />
        </div>
        <EmptyState v-else icon="ph:microphone" :title="t('podcasts.none')" :text="t('podcasts.noneHint')" compact />
      </section>

      <section class="view-pad pd-section">
        <h2 class="section-title">{{ t('podcasts.topics') }}</h2>
        <div class="pd-topics">
          <button v-for="id in TOPICS" :key="id" class="chip pd-topic" @click="query = t(`podcasts.topic.${id}`)">
            {{ t(`podcasts.topic.${id}`) }}
          </button>
        </div>
      </section>
    </template>
  </div>
</template>

<script setup>
import { computed, defineComponent, h, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Icon } from '@iconify/vue'
import ViewHeader from '/src/components/ui/ViewHeader.vue'
import EmptyState from '/src/components/ui/EmptyState.vue'
import OfflineCard from '/src/components/ui/OfflineCard.vue'
import CoverImage from '/src/components/ui/CoverImage.vue'
import { radioApi } from '/src/model/radio/api'
import { usePlayer, songToTrack } from '/src/model/player'
import { markPlayed } from '/src/model/player/places'
import { TOPICS, continueListening, episodeSong, heardShare, minutesLeft, subscriptions } from '/src/model/podcasts'
import { openContextMenu } from '/src/model/contextMenu'
import { haptic } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const router = useRouter()
const player = usePlayer()

const query = ref('')
const searching = computed(() => query.value.trim().length >= 2)
const shows = ref([])
const busy = ref(false)
const error = ref('')
let asked = 0
let typing = 0

async function run() {
  const mine = ++asked
  busy.value = true
  error.value = ''
  try {
    const res = await radioApi.podcasts(query.value.trim())
    if (mine === asked) shows.value = res.data.shows || []
  } catch (err) {
    if (mine === asked) error.value = !err || !err.response ? 'offline' : 'failed'
  } finally {
    if (mine === asked) busy.value = false
  }
}
watch(query, () => {
  clearTimeout(typing)
  shows.value = []
  if (!searching.value) return
  busy.value = true
  typing = setTimeout(run, 400)
})

function playKept(p) {
  haptic('tap')
  const song = episodeSong(p)
  player.setPlaylist([songToTrack(song)], { startIndex: 0, from: { kind: 'playlist', name: p.ep.s, path: p.ep.p ? `/podcast/${p.ep.p}` : '/podcasts' } })
}
function onKeptMenu(e, p) {
  openContextMenu(
    e,
    [
      { sheetHead: { title: p.ep.t, sub: p.ep.s, cover: p.ep.c } },
      { label: t('podcasts.resume'), icon: 'ph:play', action: () => playKept(p) },
      { label: t('podcasts.markPlayed'), icon: 'ph:check-circle', action: () => markPlayed(p.ep.v, true) },
      p.ep.p && { label: t('podcasts.goToShow'), icon: 'ph:microphone', action: () => router.push({ name: 'PodcastShow', params: { id: p.ep.p } }) },
    ],
    { anchor: true }
  )
}

// A show: its picture and name, opening its page.
const ShowCard = defineComponent({
  props: { show: Object },
  setup(props) {
    return () =>
      h('button', { class: 'pd-show press', onClick: () => router.push({ name: 'PodcastShow', params: { id: props.show.id } }) }, [
        h(CoverImage, { src: props.show.cover, radius: 'md', class: 'pd-show-art' }),
        h('span', { class: 'pd-show-name' }, props.show.name),
        props.show.author ? h('span', { class: 'pd-show-by' }, props.show.author) : null,
      ])
  },
})
</script>

<style scoped>
.pd-top {
  position: sticky;
  top: var(--sticky-top, 0px);
  z-index: 3;
  padding-top: 4px;
  padding-bottom: 10px;
  background: rgb(var(--c-panel));
}
.pd-search {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 48px;
  padding: 0 8px 0 14px;
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.07);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.06);
}
.pd-search:focus-within {
  box-shadow: inset 0 0 0 2px rgb(var(--c-accent) / 0.6);
}
.pd-search input {
  flex: 1;
  min-width: 0;
  height: 100%;
  background: transparent;
  font-size: 15px;
  color: rgb(var(--c-fg));
  outline: none;
}
.pd-search input::-webkit-search-cancel-button {
  display: none;
}
.pd-clear {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.6);
}
.pd-section {
  padding-top: 10px;
  padding-bottom: 8px;
}
.pd-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 14px;
}
html.is-compact .pd-grid {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.pd-ghost {
  aspect-ratio: 1;
  border-radius: 14px;
}
.pd-grid :deep(.pd-show) {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  text-align: start;
}
.pd-grid :deep(.pd-show-art) {
  width: 100%;
  aspect-ratio: 1;
}
.pd-grid :deep(.pd-show-name) {
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  font-size: 14px;
  font-weight: 650;
  line-height: 1.3;
  color: rgb(var(--c-fg));
}
.pd-grid :deep(.pd-show-by) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.6);
}
.pd-eps {
  display: flex;
  flex-direction: column;
}
.pd-ep {
  display: flex;
  align-items: center;
  gap: 4px;
  min-height: 72px;
}
.pd-ep-main {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 14px;
  min-width: 0;
  padding: 6px 8px;
  border-radius: 16px;
  text-align: start;
}
.pd-ep-main:active,
.pd-ep-main:hover {
  background: rgb(var(--c-tint) / 0.06);
}
.pd-ep-art {
  position: relative;
  flex-shrink: 0;
  width: 56px;
  height: 56px;
}
.pd-ep-play {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: rgb(0 0 0 / 0.35);
}
.pd-ep-words {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.pd-ep-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14.5px;
  font-weight: 650;
  color: rgb(var(--c-fg));
}
.pd-ep-sub {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.62);
}
.pd-bar {
  display: block;
  height: 4px;
  margin-top: 4px;
  overflow: hidden;
  border-radius: 99px;
  background: rgb(var(--c-fg) / 0.12);
}
.pd-bar i {
  display: block;
  height: 100%;
  border-radius: 99px;
  background: rgb(var(--c-accent));
}
.pd-more {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 48px;
  height: 48px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.6);
}
.pd-topics {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.pd-topic {
  height: 40px;
  padding: 0 16px;
  font-size: 14px;
}
.pd-failed {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 32px 16px;
  text-align: center;
  color: rgb(var(--c-fg) / 0.75);
}
</style>
