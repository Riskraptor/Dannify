<template>
  <div class="pb-12">
    <div v-if="state === 'loading'" class="view-pad space-y-2 pt-10">
      <div class="skeleton mb-8 h-48 w-48" />
      <div v-for="n in 6" :key="n" class="skeleton h-14" />
    </div>

    <EmptyState
      v-else-if="state === 'missing'"
      icon="ph:playlist"
      :title="t('playlists.notFound')"
      :text="t('playlists.notFoundHint')"
    >
      <router-link :to="{ name: 'Library' }" class="btn btn-pill">{{ t('nav.songs') }}</router-link>
    </EmptyState>

    <EmptyState
      v-else-if="state === 'error'"
      icon="ph:warning"
      :title="t('playlists.couldNotLoad')"
    >
      <button class="btn btn-pill" @click="load">{{ t('common.retry') }}</button>
    </EmptyState>

    <template v-else>
      <CollectionHero
        :title="data.name"
        :label="t('playlists.playlist')"
        :cover="heroCover"
        kind="playlist"
        :playable="rows.length > 0"
        :playing="playingHere"
        @play="playAll"
      >
        <template #cover>
          <!-- Tapped to change the picture: straight to the picker while it
               has none of its own, else a choice of a new one or none. -->
          <button class="pl-cover" :title="t('playlists.changeCover')" :aria-label="t('playlists.changeCover')" @click="onCover">
            <PlaylistArt :covers="data.covers" :cover="data.cover || ''" :size="232" eager class="h-full w-full" />
            <span class="pl-cover-edit" aria-hidden="true">
              <Icon icon="ph:pencil-simple" class="h-4 w-4" />
            </span>
          </button>
        </template>
        <template #meta>
          <span>{{ t('playlists.songsCount', { count: rows.length }) }}</span>
          <template v-if="totalDuration">
            <span class="opacity-50">•</span>
            <span class="text-fg/60">{{ totalDuration }}</span>
          </template>
        </template>
        <template #actions>
          <button class="play-fab act-play" :disabled="!rows.length" :title="t('explore.play')" :aria-label="t('explore.play')" @click="playAll">
            <Icon :icon="playingHere ? 'ph:pause-fill' : 'ph:play-fill'" class="h-5 w-5" />
          </button>
          <button
            class="icon-btn is-round act-shuffle h-10 w-10"
            :disabled="!rows.length"
            :title="t('actions.shuffle')"
            :aria-label="t('actions.shuffle')"
            @click="shuffleRows(rows)"
          >
            <Icon icon="ph:shuffle" class="h-6 w-6" />
          </button>
          <button v-if="pendingCount > 0" class="btn btn-pill" @click="downloadRows(rows)">
            <Icon icon="ph:download-simple" class="h-4 w-4" />
            {{ t('explore.downloadRemaining', { count: pendingCount }) }}
          </button>
          <span v-else-if="rows.length" class="pill-accent h-7 px-3 text-xs">
            <Icon icon="ph:arrow-circle-down-fill" class="h-4 w-4" />
            {{ t('explore.allInLibrary') }}
          </span>
          <button class="icon-btn is-round h-10 w-10" :title="t('actions.more')" :aria-label="t('actions.more')" @click="onMore">
            <Icon icon="ph:dots-three-bold" class="h-6 w-6" />
          </button>
        </template>
      </CollectionHero>

      <EmptyState
        v-if="!rows.length"
        icon="ph:music-notes-plus"
        :title="t('playlists.empty')"
        :text="t('playlists.emptyHint')"
      >
        <button class="btn-accent btn-pill" @click="ui.focusSearch()">
          <Icon icon="ph:magnifying-glass" class="h-4 w-4" />
          {{ t('playlists.findSongs') }}
        </button>
      </EmptyState>
      <div v-else class="view-pad">
        <div v-if="rows.length > 1" class="pl-tools">
          <!-- Dragging is the listener's own order; sorted another way,
               there is no place to drag a song to. -->
          <p v-if="sort === 'custom'" class="pl-hint">
            <Icon icon="ph:dots-six-vertical" class="h-3.5 w-3.5" />
            {{ t('playlists.dragToReorder') }}
          </p>
          <button class="pl-sort" :title="t('playlists.sortBy')" :aria-label="t('playlists.sortBy')" @click="onSort">
            <Icon icon="ph:sort-ascending" class="h-4 w-4" />
            <span>{{ sortLabel(sort) }}</span>
          </button>
        </div>
        <TrackTable
          :rows="rows"
          :sticky-offset="56"
          selectable
          selection-bar
          :reorderable="sort === 'custom'"
          :on-play="(i) => playRows(rows, i)"
          :on-remove="removeRows"
          :menu-context="{ playlist: { remove: removeRows } }"
          @reorder="reorder"
        />
      </div>
    </template>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Icon } from '@iconify/vue'
import API from '/src/model/api'
import { usePlayer } from '/src/model/player'
import { useUi } from '/src/model/ui'
import { useLibrary } from '/src/model/library'
import { useLibraryIndex } from '/src/model/libraryIndex'
import { usePlaylists, entryRow, coverURL } from '/src/model/playlists'
import { SORTS, sortOf, sortPlaylistRows } from '/src/model/playlistSort'
import { setSort as keepSort, changeCover } from '/src/model/playlistEdit'
import { openContextMenu } from '/src/model/contextMenu'
import { toast } from '/src/model/toast'
import {
  playRows,
  shuffleRows,
  downloadRows,
  isRowCurrent,
  isRowDownloaded,
  isRowDownloading,
  addToQueue,
} from '/src/model/tracks'
import { onRefresh } from '/src/model/useRefresh'
import { useI18n } from '/src/i18n'
import CollectionHero from '/src/components/ui/CollectionHero.vue'
import TrackTable from '/src/components/ui/TrackTable.vue'
import EmptyState from '/src/components/ui/EmptyState.vue'
import PlaylistArt from '/src/components/ui/PlaylistArt.vue'

const { t } = useI18n()
const route = useRoute()
const player = usePlayer()
const ui = useUi()
const lib = useLibrary()
const libIndex = useLibraryIndex()
const playlists = usePlaylists()

lib.ensureLoaded()
libIndex.load()

const pid = computed(() => String(route.params.id || ''))
const state = ref('loading')
const data = ref({ name: '', covers: [], tracks: [] })

async function load() {
  const id = pid.value
  if (!id) return
  if (!data.value.tracks.length) state.value = 'loading'
  try {
    const res = await API.getPlaylist(id)
    if (id !== pid.value) return
    data.value = res.data
    playlists.remember(res.data)
    state.value = 'ready'
  } catch (err) {
    if (id !== pid.value) return
    state.value = err && err.response && err.response.status === 404 ? 'missing' : 'error'
  }
}

watch(pid, () => {
  data.value = { name: '', covers: [], tracks: [] }
  load()
}, { immediate: true })

// Songs added from somewhere else (a menu, a drop on the side bar) while
// this page is open: its summary moves on, and the page follows.
watch(
  () => {
    const p = playlists.list.value.find((x) => x.id === pid.value)
    return p ? p.updated : null
  },
  (updated) => {
    if (state.value === 'ready' && updated && updated > (data.value.updated || 0)) load()
  }
)
onRefresh(load)

// How the songs are shown, kept with the playlist (model/playlistSort.js).
const sort = computed(() => sortOf(data.value))

// Rebuilt when the library changes: a song saved since it was added plays
// from disk, and one deleted plays from YouTube again. Each row is made in
// the playlist's own order, so it keeps its place in it (playlistIndex)
// whatever order it is then shown in; playing goes the way it is shown.
const rows = computed(() => {
  void lib.tracks.value
  void libIndex.byVideoId.value
  return sortPlaylistRows((data.value.tracks || []).map(entryRow), sort.value)
})

const heroCover = computed(() => data.value.cover || coverURL((data.value.covers || [])[0] || ''))

const pendingCount = computed(() => {
  void libIndex.byVideoId.value
  return rows.value.filter((r) => !r.gone && !isRowDownloaded(r) && !isRowDownloading(r)).length
})

const totalDuration = computed(() => {
  const secs = rows.value.reduce((s, r) => s + (r.duration || 0), 0)
  if (!secs) return ''
  const h = Math.floor(secs / 3600)
  const m = Math.round((secs % 3600) / 60)
  return h ? t('common.hoursMinutes', { h, m }) : t('common.minutes', { m })
})

const currentHere = computed(() => rows.value.some((r) => isRowCurrent(r)))
const playingHere = computed(() => currentHere.value && player.isPlaying.value)

function playAll() {
  if (currentHere.value) return player.toggle()
  playRows(rows.value, 0)
}

async function save(entries) {
  const saved = await playlists.setEntries(pid.value, entries)
  if (saved) data.value = saved
  return saved
}

async function removeRows(chosen) {
  const drop = new Set(chosen.map((r) => r.playlistIndex).filter((i) => i != null))
  if (!drop.size) return
  const before = data.value.tracks
  const kept = before.filter((_, i) => !drop.has(i))
  // Gone from the page at once; the server catches up.
  data.value = { ...data.value, tracks: kept }
  const saved = await save(kept)
  if (!saved) {
    data.value = { ...data.value, tracks: before }
    return
  }
  toast(t('playlists.removed', { name: saved.name }), {
    icon: 'ph:minus-circle',
    action: { label: t('actions.undo'), run: () => save(before) },
  })
}

// Rows dragged to a new place. `to` is where they go in the list as it was
// shown, before they were taken out.
async function reorder({ rows: moved, to }) {
  const picked = new Set(moved.map((r) => r.playlistIndex))
  const before = data.value.tracks
  const taken = before.filter((_, i) => picked.has(i))
  const rest = before.filter((_, i) => !picked.has(i))
  const at = to - [...picked].filter((i) => i < to).length
  const next = [...rest.slice(0, at), ...taken, ...rest.slice(at)]
  if (next.every((e, i) => e === before[i])) return
  data.value = { ...data.value, tracks: next }
  if (!(await save(next))) data.value = { ...data.value, tracks: before }
}

async function rename() {
  const saved = await playlists.renamePlaylist(pid.value)
  if (saved) data.value = { ...data.value, name: saved.name }
}

// The picture changed or taken away: the page shows the playlist as saved.
function coverSaved(saved) {
  if (saved && saved.id === pid.value) {
    data.value = { ...data.value, cover: saved.cover, covers: saved.covers, updated: saved.updated }
  }
}

function coverItems() {
  return playlists.coverItems({ id: pid.value, cover: data.value.cover }, coverSaved)
}

async function onCover(e) {
  if (data.value.cover) openContextMenu(e, coverItems(), { anchor: true })
  else coverSaved(await changeCover(pid.value))
}

function sortLabel(s) {
  if (s === 'title') return t('playlists.sortTitle')
  if (s === 'artist') return t('playlists.sortArtist')
  if (s === 'added') return t('playlists.sortAdded')
  if (s === 'length') return t('playlists.sortLength')
  return t('playlists.sortCustom')
}

// Only a way of looking: shown at once, kept with the playlist, and put
// back if it could not be kept.
async function setSort(s) {
  const before = sort.value
  if (s === before) return
  data.value = { ...data.value, sort: s }
  const saved = await keepSort(pid.value, s)
  if (!saved && sort.value === s) data.value = { ...data.value, sort: before }
}

function onSort(e) {
  openContextMenu(
    e,
    [
      { header: t('playlists.sortBy') },
      ...SORTS.map((s) => ({ label: sortLabel(s), checked: sort.value === s, action: () => setSort(s) })),
    ],
    { anchor: true }
  )
}

function onMore(e) {
  openContextMenu(
    e,
    [
      { label: t('playlists.rename'), icon: 'ph:pencil-simple', action: rename },
      ...coverItems(),
      rows.value.length && {
        label: t('actions.addToQueue'),
        icon: 'ph:list-plus',
        action: () => addToQueue(rows.value),
      },
      { divider: true },
      {
        label: t('playlists.delete'),
        icon: 'ph:trash',
        danger: true,
        action: () => playlists.deletePlaylist(pid.value),
      },
    ],
    { anchor: true }
  )
}
</script>

<style scoped>
.pl-cover {
  position: relative;
  display: block;
  width: 100%;
  height: 100%;
  border-radius: 6px;
  overflow: hidden;
  box-shadow: 0 8px 24px rgb(0 0 0 / 0.35);
}
.pl-cover:focus-visible {
  outline: 2px solid rgb(var(--c-accent));
  outline-offset: 2px;
}
/* The mark that says the picture can be changed: shown when a mouse is
   over it, and always where there is only a finger to find it with. */
.pl-cover-edit {
  position: absolute;
  right: 8px;
  bottom: 8px;
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 999px;
  background: rgb(0 0 0 / 0.55);
  color: #fff;
  opacity: 0;
  transition: opacity 0.15s ease;
}
.pl-cover:hover .pl-cover-edit,
.pl-cover:focus-visible .pl-cover-edit {
  opacity: 1;
}
@media (hover: none) {
  .pl-cover-edit {
    opacity: 1;
  }
}
.pl-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 6px;
  min-height: 32px;
}
/* Dragging is the mouse's: a finger was told to drag and could not. */
html.is-touch .pl-hint {
  display: none;
}
.pl-hint {
  display: flex;
  align-items: center;
  gap: 4px;
  margin: 0;
  min-width: 0;
  font-size: 11.5px;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.pl-sort {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
  margin-left: auto;
  height: 32px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.85);
  background: rgb(var(--c-tint) / 0.08);
}
.pl-sort:hover {
  background: rgb(var(--c-tint) / 0.14);
}
.pl-sort:focus-visible {
  outline: 2px solid rgb(var(--c-accent));
  outline-offset: 2px;
}
</style>
