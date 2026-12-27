<template>
  <div
    ref="root"
    class="tt"
    :class="{ 'is-dense': !showCover, 'has-bar': barShown, 'is-keyed': focused && byKeys && cursor >= 0, 'is-narrow': narrow }"
    :style="{ '--tt-cols': gridCols, '--tt-sticky': `${stickyOffset}px` }"
    tabindex="0"
    role="grid"
    :aria-rowcount="shown.length"
    :aria-multiselectable="true"
    :aria-activedescendant="focused && cursor >= 0 && cursor < shown.length ? rowId(cursor) : undefined"
    @keydown="onKey"
    @focus="onGridFocus"
    @focusin="focused = true"
    @focusout="onFocusOut"
    @dragleave="onTableDragLeave"
  >
    <div v-if="header" class="tt-head" role="row">
      <div v-if="boxes" class="tt-cell tt-c-check">
        <input
          type="checkbox"
          class="check"
          tabindex="-1"
          :checked="picking && allSelected"
          :indeterminate.prop="picking && someSelected"
          :aria-label="t('table.selectAll')"
          @change="tickAll"
        />
      </div>
      <div v-if="indexShown" class="tt-cell tt-c-index">#</div>
      <button
        class="tt-cell tt-sort"
        :class="sortClass('title')"
        :disabled="!sortable"
        @click="emit('sort', 'title')"
      >
        {{ t('table.title') }}<SortArrow v-if="sortKey === 'title'" :dir="sortDir" />
      </button>
      <button
        v-if="cols.album"
        class="tt-cell tt-sort"
        :class="sortClass('album')"
        :disabled="!sortable"
        @click="emit('sort', 'album')"
      >
        {{ t('table.album') }}<SortArrow v-if="sortKey === 'album'" :dir="sortDir" />
      </button>
      <button
        v-if="cols.added"
        class="tt-cell tt-sort"
        :class="sortClass('added')"
        :disabled="!sortable"
        @click="emit('sort', 'added')"
      >
        {{ addedLabel || t('table.dateAdded') }}<SortArrow v-if="sortKey === 'added'" :dir="sortDir" />
      </button>
      <button
        class="tt-cell tt-sort tt-c-duration"
        :class="sortClass('duration')"
        :disabled="!sortable"
        :title="t('table.duration')"
        :aria-label="t('table.duration')"
        @click="emit('sort', 'duration')"
      >
        <SortArrow v-if="sortKey === 'duration'" :dir="sortDir" />
        <Icon icon="ph:clock" class="h-4 w-4" />
      </button>
    </div>

    <VirtualList
      ref="list"
      :items="shown"
      :item-height="rowHeight"
      :scroller="scroller"
      :item-key="(r) => r.key"
    >
      <template #default="{ item: row, index }">
        <div
          :id="rowId(index)"
          class="tt-row"
          role="row"
          :aria-rowindex="index + (header ? 2 : 1)"
          :aria-label="row.artistText ? `${row.title}, ${row.artistText}` : row.title"
          :aria-selected="selected.has(row.key)"
          :class="{
            'is-selected': selected.has(row.key),
            'is-current': isRowCurrent(row),
            'is-cursor': focused && byKeys && cursor === index,
            'is-broken': !!row.problem,
            'is-gone': !!row.gone,
            'is-drop-before': dropAt && dropAt.index === index && !dropAt.after,
            'is-drop-after': dropAt && dropAt.index === index && dropAt.after,
          }"
          :title="row.gone ? t('playlists.gone') : undefined"
          draggable="true"
          @dragstart="onDragStart($event, index)"
          @dragover="onDragOver($event, index)"
          @drop="onDrop($event)"
          @dragend="onDragEnd"
          @mousedown="onRowDown($event, index)"
          @click="onRowClick($event, index)"
          @dblclick="onRowDblClick($event, index)"
          @contextmenu="onRowMenu($event, index)"
          @mouseenter="warmOnHover(row.raw)"
          @pointerdown="warmOnPress($event, row.raw)"
          @mouseleave="cancelHoverWarm()"
        >
          <div v-if="boxes" class="tt-cell tt-c-check">
            <input
              type="checkbox"
              class="check"
              tabindex="-1"
              :checked="picking && selected.has(row.key)"
              :aria-label="t('table.selectRow', { title: row.title })"
              @mousedown.stop
              @click.stop="tick(index)"
            />
          </div>
          <div v-if="indexShown" class="tt-cell tt-c-index">
            <span
              v-if="isRowCurrent(row) && player.isSounding.value"
              class="equalizer tt-eq"
              aria-hidden="true"
              ><span /><span /><span
            /></span>
            <span v-else class="tt-num">{{ useTrackNumbers && row.raw && row.raw.track_number ? row.raw.track_number : index + 1 }}</span>
            <button
              class="tt-play"
              tabindex="-1"
              :title="isRowCurrent(row) && player.isPlaying.value ? t('player.pause') : t('player.play')"
              :aria-label="isRowCurrent(row) && player.isPlaying.value ? t('player.pause') : t('player.play')"
              @mousedown.stop
              @click.stop="play(index)"
            >
              <Icon
                :icon="isRowCurrent(row) && player.isPlaying.value ? 'ph:pause-fill' : 'ph:play-fill'"
                class="h-4 w-4"
              />
            </button>
          </div>
          <div class="tt-cell tt-c-title">
            <!-- With no index column the artwork becomes the play button, so
                 the row still has a visible way to start. Where there IS an
                 index the number already does that job, and a second glyph
                 on the cover would just be a duplicate. -->
            <div v-if="showCover" class="tt-art">
              <CoverImage :src="row.cover" radius="sm" :size="40" class="tt-cover" />
              <button
                v-if="!indexShown"
                class="tt-art-play"
                :class="{ 'is-on': isRowCurrent(row) }"
                tabindex="-1"
                :title="isRowCurrent(row) && player.isPlaying.value ? t('player.pause') : t('player.play')"
                :aria-label="isRowCurrent(row) && player.isPlaying.value ? t('player.pause') : t('player.play')"
                @mousedown.stop
                @click.stop="play(index)"
              >
                <span
                  v-if="isRowCurrent(row) && player.isSounding.value"
                  class="equalizer"
                  aria-hidden="true"
                ><span /><span /><span /></span>
                <Icon v-else icon="ph:play-fill" class="h-4 w-4" />
              </button>
            </div>
            <div class="min-w-0">
              <div class="tt-title" :title="row.title">{{ row.title }}</div>
              <div class="tt-sub">
                <span v-if="row.explicit" class="explicit" :title="t('table.explicit')">E</span>
                <ArtistLinks :artists="row.artists" :plain="ui.isTouch.value" class="truncate" />
              </div>
            </div>
          </div>
          <div v-if="cols.album" class="tt-cell tt-c-album">
            <a
              v-if="row.album"
              class="link truncate"
              @mousedown.stop
              @click.stop="goToAlbum(row)"
              @dblclick.stop
            >{{ row.album }}</a>
          </div>
          <div v-if="cols.added" class="tt-cell tt-c-added">{{ (addedFormat || formatAdded)(row.added) }}</div>
          <div class="tt-cell tt-c-duration">
            <button
              v-if="videoIdOf(row)"
              class="icon-btn h-7 w-7 press"
              :class="account.isLiked(videoIdOf(row)) ? 'tt-liked' : 'tt-hover'"
              tabindex="-1"
              :title="account.isLiked(videoIdOf(row)) ? t('account.removeFromLiked') : t('account.addToLiked')"
              :aria-label="account.isLiked(videoIdOf(row)) ? t('account.removeFromLiked') : t('account.addToLiked')"
              @mousedown.stop
              @click.stop="account.toggleLike(row.raw)"
            >
              <Icon
                :icon="account.isLiked(videoIdOf(row)) ? 'ph:heart-fill' : 'ph:heart'"
                class="h-4 w-4"
              />
            </button>
            <span class="tt-status">
              <!-- A saved track that will not play: how its repair is going,
                   or the button that starts one. -->
              <span
                v-if="fixState(row) === 'working'"
                class="spinner h-3.5 w-3.5 border-[1.5px] text-accent"
                :title="t('repair.working')"
              />
              <Icon
                v-else-if="fixState(row) === 'queued'"
                icon="ph:clock"
                class="h-4 w-4 tt-waiting"
                :title="t('repair.queued')"
              />
              <button
                v-else-if="fixState(row) === 'broken'"
                class="icon-btn h-7 w-7 text-danger hover:text-danger"
                tabindex="-1"
                :title="fixTitle(row)"
                :aria-label="t('repair.track')"
                @mousedown.stop
                @click.stop="repairRows([row])"
              >
                <Icon icon="ph:wrench" class="h-4 w-4" />
              </button>
              <span
                v-else-if="dlState(row) === 'active'"
                class="spinner h-3.5 w-3.5 border-[1.5px] text-accent"
                :title="t('downloads.statusDownloading')"
              />
              <Icon
                v-else-if="dlState(row) === 'done'"
                icon="ph:arrow-circle-down-fill"
                class="h-4 w-4 text-accent"
                :title="t('search.downloaded')"
              />
              <button
                v-else-if="dlState(row) === 'error'"
                class="icon-btn h-7 w-7 text-danger hover:text-danger"
                tabindex="-1"
                :title="t('downloads.failedRetry')"
                :aria-label="t('downloads.failedRetry')"
                @mousedown.stop
                @click.stop="retryDownload(row)"
              >
                <Icon icon="ph:warning-circle" class="h-4 w-4" />
              </button>
              <button
                v-else-if="row.kind === 'song'"
                class="tt-hover icon-btn h-7 w-7"
                tabindex="-1"
                :title="t('actions.download')"
                :aria-label="t('actions.download')"
                @mousedown.stop
                @click.stop="downloadRows([row])"
              >
                <!-- The same arrow as the play bar's: outlined to save, filled
                     once saved. A tick here meant a different thing from a
                     tick anywhere else. -->
                <Icon icon="ph:arrow-circle-down" class="h-4 w-4" />
              </button>
            </span>
            <span class="tt-time">{{ row.duration ? formatTime(row.duration) : '' }}</span>
            <button
              class="tt-hover tt-more icon-btn h-7 w-7"
              tabindex="-1"
              :title="t('actions.more')"
              :aria-label="t('actions.more')"
              @mousedown.stop
              @click.stop="onMore($event, index)"
            >
              <Icon icon="ph:dots-three-bold" class="h-4 w-4" />
            </button>
          </div>
        </div>
      </template>
    </VirtualList>

    <!-- What can be done with the ticked songs. It used to take a right-click
         on a selection nobody could see how to make; now ticking a box brings
         this up, and it stays in view while the list scrolls. -->
    <transition name="selbar">
      <div v-if="barShown" class="selbar" role="toolbar" @mousedown.stop>
        <span class="selbar-count">{{ t('selection.count', { count: selectedRows.length }) }}</span>
        <button class="selbar-btn" @click="playRows(selectedRows, 0, { toggle: false })">
          <Icon icon="ph:play-fill" class="h-4 w-4" />
          <span>{{ t('actions.play') }}</span>
        </button>
        <button class="selbar-btn" @click="addToQueue(selectedRows)">
          <Icon icon="ph:list-plus" class="h-4 w-4" />
          <span>{{ t('actions.addToQueue') }}</span>
        </button>
        <button class="selbar-btn" @click="playlists.pickPlaylist(selectedRows.filter((r) => !r.gone), $event)">
          <Icon icon="ph:playlist" class="h-4 w-4" />
          <span>{{ t('playlists.addTo') }}</span>
        </button>
        <button v-if="onRemove" class="selbar-btn" @click="removeSelected">
          <Icon icon="ph:minus-circle" class="h-4 w-4" />
          <span>{{ t('playlists.remove') }}</span>
        </button>
        <button
          v-if="selectedLocals.length"
          class="selbar-btn"
          :disabled="detailsRunning"
          @click="refreshRowDetails(selectedLocals)"
        >
          <Icon icon="ph:arrows-clockwise" class="h-4 w-4" :class="{ 'animate-spin': detailsRunning }" />
          <span>{{
            detailsRunning
              ? t('details.progress', { done: detailsDone, total: detailsTotal })
              : t('details.refresh')
          }}</span>
        </button>
        <button
          v-if="deletable && selectedLocals.length"
          class="selbar-btn is-danger"
          @click="deleteSelected"
        >
          <Icon icon="ph:trash" class="h-4 w-4" />
          <span>{{ t('common.delete') }}</span>
        </button>
        <button class="selbar-close" :title="t('selection.clear')" :aria-label="t('selection.clear')" @click="clearSelection">
          <Icon icon="ph:x-bold" class="h-4 w-4" />
        </button>
      </div>
    </transition>
  </div>
</template>

<script setup>
import { isTv } from '/src/desktop/bridge'
import { listKeeps } from '/src/model/tvNav'
import { ref, computed, watch, inject, onMounted, onBeforeUnmount, onActivated, onDeactivated, h, useId } from 'vue'
import { Icon } from '@iconify/vue'
import VirtualList from './VirtualList.vue'
import CoverImage from './CoverImage.vue'
import ArtistLinks from './ArtistLinks.vue'
import { usePlayer, formatTime } from '/src/model/player'
import { useAccount } from '/src/model/account'
import { useLibraryIndex } from '/src/model/libraryIndex'
import { useProgressTracker, useDownloadManager } from '/src/model/download'
import { openContextMenu } from '/src/model/contextMenu'
import { cancelHoverWarm, warmOnHover, warmOnPress } from '/src/model/prefetch'
import {
  trackMenu,
  playRows,
  isRowCurrent,
  downloadRows,
  deleteRows,
  goToAlbum,
  songVideoId,
  needsRepair,
  offerRepair,
  repairRows,
  addToQueue,
  refreshRowDetails,
} from '/src/model/tracks'
import { repairItemOf, reasonText } from '/src/model/repair'
import { detailsRunning, detailsDone, detailsTotal } from '/src/model/details'
import { usePlaylists } from '/src/model/playlists'
import { useI18n, currentLocale } from '/src/i18n'
import { useUi } from '/src/model/ui'

const props = defineProps({
  rows: { type: Array, required: true },
  showIndex: { type: Boolean, default: true },
  // A chart (an artist's popular songs): the numbers stay on a phone too.
  ranked: { type: Boolean, default: false },
  showCover: { type: Boolean, default: true },
  showAlbum: { type: Boolean, default: true },
  showAdded: { type: Boolean, default: false },
  // The date column, when it is not the day a song was saved: its heading,
  // and how its time is written (History shows when each song was played).
  addedLabel: { type: String, default: '' },
  addedFormat: { type: Function, default: null },
  useTrackNumbers: { type: Boolean, default: false },
  header: { type: Boolean, default: true },
  sortable: { type: Boolean, default: false },
  sortKey: { type: String, default: '' },
  sortDir: { type: String, default: 'asc' },
  selectable: { type: Boolean, default: false }, // checkbox column
  // A bar of actions for the ticked rows (play, queue, refresh, delete).
  selectionBar: { type: Boolean, default: false },
  deletable: { type: Boolean, default: false }, // Delete key removes local files
  stickyOffset: { type: Number, default: 0 },
  // Custom play handler(index). Defaults to "replace the queue with rows".
  onPlay: { type: Function, default: null },
  // Takes rows out of the list without touching the files (a playlist's
  // own page): the Delete key and the selection bar use it.
  onRemove: { type: Function, default: null },
  // Rows can be dragged to a new place (emits `reorder`).
  reorderable: { type: Boolean, default: false },
  menuContext: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['sort', 'selection-change', 'reorder'])

const { t } = useI18n()
const player = usePlayer()
const account = useAccount()
const libIndex = useLibraryIndex()
const tracker = useProgressTracker()
const playlists = usePlaylists()
const scroller = inject('viewScroller', ref(null))

const root = ref(null)
// The grid keeps focus itself and points at the row the arrows are on, so a
// screen reader says the row as the cursor moves.
const uid = useId()
const rowId = (i) => `${uid}-row-${i}`
const list = ref(null)
const focused = ref(false)
const width = ref(1000)
// Keys unique within this list. A YouTube playlist can hold the same video
// twice, and two rows sharing a key were selected, highlighted and redrawn as
// one: clicking either lit both, and "Select all" could never be undone.
const shown = computed(() => {
  const seen = new Map()
  return props.rows.map((r) => {
    const n = seen.get(r.key) || 0
    seen.set(r.key, n + 1)
    return n ? { ...r, key: `${r.key}#${n}` } : r
  })
})

const selected = ref(new Set())
const cursor = ref(-1)
let anchor = -1

// A song without its cover (an album's) is as tall as one with on a phone:
// a finger needs the room, and the two lines need the air.
const rowHeight = computed(() => (props.showCover || ui.isCompact.value ? 56 : 44))

const cols = computed(() => ({
  album: props.showAlbum && width.value >= 560,
  added: props.showAdded && width.value >= 760,
}))
// A phone: the song's title gets the room. The number goes (the cover plays
// the song instead), and so do the time and the like and save buttons that
// only show on hover; the menu stays.
const narrow = computed(() => width.value > 0 && width.value < 480)
const indexShown = computed(() => props.showIndex && (!narrow.value || props.ranked))

// A screen with only fingers: no boxes down the side, which belong to a
// mouse, until "Select" from a song's menu starts picking. Then they show,
// and a tap ticks.
const ui = useUi()
const boxes = computed(() => props.selectable && (!ui.isTouch.value || picking.value))

const gridCols = computed(() => {
  const parts = []
  if (boxes.value) parts.push('20px')
  if (indexShown.value) parts.push(narrow.value ? '16px' : '28px')
  parts.push('minmax(0, 4fr)')
  if (cols.value.album) parts.push('minmax(0, 3fr)')
  if (cols.value.added) parts.push('minmax(0, 1.5fr)')
  // like + download state + time + overflow menu; on a phone, a song's like
  // and saved marks and the menu
  parts.push(narrow.value ? '92px' : '144px')
  return parts.join(' ')
})

// ----- selection ------------------------------------------------------------
const selectedRows = computed(() => shown.value.filter((r) => selected.value.has(r.key)))
const selectedLocals = computed(() => selectedRows.value.filter((r) => r.kind === 'local' && r.file))

async function deleteSelected() {
  if (await deleteRows(selectedLocals.value)) clearSelection()
}
async function removeSelected() {
  const rows = selectedRows.value
  clearSelection()
  await props.onRemove(rows)
}
const allSelected = computed(
  () => shown.value.length > 0 && selected.value.size === shown.value.length
)
const someSelected = computed(() => selected.value.size > 0 && !allSelected.value)

function setSelection(keys) {
  selected.value = new Set(keys)
}
function selectOnly(i) {
  ticked.value = false
  anchor = i
  cursor.value = i
  setSelection([shown.value[i].key])
}
function toggleOne(i) {
  ticked.value = true
  const key = shown.value[i].key
  const next = new Set(selected.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  anchor = i
  cursor.value = i
  setSelection(next)
}
function selectRange(i) {
  ticked.value = true
  const from = anchor < 0 ? i : anchor
  const [a, b] = from < i ? [from, i] : [i, from]
  cursor.value = i
  setSelection(shown.value.slice(a, b + 1).map((r) => r.key))
}
// Songs picked on purpose: a box ticked, or chosen with Ctrl or Shift.
// Clicking a song selects it too, and that used to count: the bar came up on
// every single click anywhere in a list, for one song that already has its
// own menu, and an online artist's page offered to download "1 chosen".
// The boxes show only what was picked that way: the song a click highlighted
// is not ticked, and ticking a box starts the picking from that box alone.
const ticked = ref(false)
const picking = computed(() => selectedRows.value.length > 0 && (ticked.value || selectedRows.value.length > 1))
const pickedRows = computed(() => (picking.value ? selectedRows.value : []))
watch(pickedRows, (rows, before) => {
  if (rows.length || (before && before.length)) emit('selection-change', rows)
})
function tick(i) {
  if (picking.value) return toggleOne(i)
  ticked.value = true
  anchor = i
  cursor.value = i
  setSelection([shown.value[i].key])
}
function tickAll() {
  const fresh = !picking.value
  ticked.value = true
  if (fresh) setSelection(shown.value.map((r) => r.key))
  else toggleAll()
}
const barShown = computed(() => props.selectionBar && picking.value)
watch(
  () => selected.value.size,
  (n) => {
    if (!n) ticked.value = false
  }
)
// Notifications sit above the bar rather than on top of it.
function markBar(on) {
  document.documentElement.classList.toggle('has-selbar', !!on)
}
watch(barShown, markBar)
onActivated(() => markBar(barShown.value))
onDeactivated(() => markBar(false))
onBeforeUnmount(() => markBar(false))

function toggleAll() {
  setSelection(allSelected.value ? [] : shown.value.map((r) => r.key))
}
function clearSelection() {
  setSelection([])
}

// Keep the selection sane when the list changes (filtering, sorting…).
watch(
  () => shown.value,
  (rows) => {
    if (!selected.value.size) return
    const keys = new Set(rows.map((r) => r.key))
    const kept = [...selected.value].filter((k) => keys.has(k))
    if (kept.length !== selected.value.size) setSelection(kept)
    if (cursor.value >= rows.length) cursor.value = rows.length - 1
  }
)

// ----- mouse ----------------------------------------------------------------
function isInteractive(target) {
  return !!target.closest('a, button, input')
}

// The outline on the row the keyboard is on is for finding your place with
// the arrows. After a click the row's own highlight says where you are, and a
// frame around it as well looked like a web page's focus box.
const byKeys = ref(false)

function onRowDown(e, i) {
  byKeys.value = false
  if (isInteractive(e.target)) return
  // Picking by finger: the tap ticks (onRowClick), and nothing else moves.
  if (ui.isTouch.value && picking.value) return
  if (e.button === 2) {
    // Right-click keeps an existing multi-selection that includes the row,
    // and songs ticked on purpose stay ticked whatever row it is on.
    if (!selected.value.has(shown.value[i].key) && !picking.value) selectOnly(i)
    return
  }
  if (e.button !== 0) return
  collapseTo = -1
  if (e.shiftKey) {
    e.preventDefault()
    selectRange(i)
  } else if (e.ctrlKey || e.metaKey) {
    toggleOne(i)
  } else if (!selected.value.has(shown.value[i].key)) {
    selectOnly(i)
  } else if (selected.value.size > 1) {
    // One of several: they may be about to be dragged together. A plain
    // click (no drag) still ends up on this row alone, when it is released.
    collapseTo = i
    cursor.value = i
  } else {
    cursor.value = i
    anchor = i
  }
}

// ----- dragging ---------------------------------------------------------------
// Rows can always be dragged out: onto a playlist in the side bar, to add
// them. Where the table is `reorderable`, also to a new place in it.
let collapseTo = -1
let dragRows = null
const dropAt = ref(null) // { index, after } under the pointer while reordering

function dragLabel(rows) {
  const el = document.createElement('div')
  el.textContent =
    rows.length === 1 ? rows[0].title : t('playlists.songsCount', { count: rows.length })
  el.style.cssText =
    'position:fixed;top:-200px;left:0;max-width:320px;overflow:hidden;text-overflow:ellipsis;' +
    'white-space:nowrap;padding:6px 14px;border-radius:999px;background:rgb(var(--c-accent));' +
    'color:#fff;font:600 12.5px/1.4 system-ui,sans-serif;'
  document.body.appendChild(el)
  setTimeout(() => el.remove(), 0)
  return el
}

function onDragStart(e, i) {
  collapseTo = -1
  const row = shown.value[i]
  const together = selected.value.has(row.key) && selected.value.size > 1
  const rows = together ? selectedRows.value : [row]
  dragRows = rows
  playlists.dragging.value = rows.filter((r) => !r.gone)
  e.dataTransfer.effectAllowed = props.reorderable ? 'copyMove' : 'copy'
  e.dataTransfer.setData('text/plain', rows.map((r) => `${r.artistText} - ${r.title}`).join('\n'))
  try {
    e.dataTransfer.setDragImage(dragLabel(rows), -12, -12)
  } catch {
    // the browser's own picture of the row will do
  }
}

function onDragOver(e, i) {
  if (!props.reorderable || !dragRows) return
  e.preventDefault()
  e.dataTransfer.dropEffect = 'move'
  const r = e.currentTarget.getBoundingClientRect()
  const after = e.clientY > r.top + r.height / 2
  if (!dropAt.value || dropAt.value.index !== i || dropAt.value.after !== after) {
    dropAt.value = { index: i, after }
  }
}

function onDrop(e) {
  if (!props.reorderable || !dragRows || !dropAt.value) return
  e.preventDefault()
  const to = dropAt.value.index + (dropAt.value.after ? 1 : 0)
  emit('reorder', { rows: dragRows, to })
  dropAt.value = null
}

function onDragEnd() {
  dragRows = null
  dropAt.value = null
  playlists.dragging.value = null
}

function onTableDragLeave(e) {
  if (dropAt.value && root.value && !root.value.contains(e.relatedTarget)) dropAt.value = null
}

function onRowClick(e, i) {
  if (collapseTo === i && !e.shiftKey && !e.ctrlKey && !e.metaKey) selectOnly(i)
  collapseTo = -1
  // Touch screens (phones on the LAN) have no double-click: tap plays, or,
  // while picking, ticks.
  if (e.pointerType === 'touch' && !isInteractive(e.target)) {
    if (picking.value) toggleOne(i)
    else play(i)
  }
}

function onRowDblClick(e, i) {
  if (isInteractive(e.target)) return
  play(i)
}

function menuItems(rows = selectedRows.value) {
  return trackMenu(rows, { ...props.menuContext, source: shown.value })
}

// The menu of the row it was opened on. A row outside the songs ticked on
// purpose gets a menu of its own, and the ticks are not thrown away for it.
function menuFor(i) {
  if (!selected.value.has(shown.value[i].key)) {
    if (picking.value) return menuItems([shown.value[i]])
    selectOnly(i)
  }
  // By finger, picking starts here: this song ticked, and the rest a tap
  // each.
  if (props.selectable && ui.isTouch.value && !picking.value) {
    return [{ label: t('table.select'), icon: 'ph:check-square', action: () => tick(i) }, { divider: true }, ...menuItems()]
  }
  return menuItems()
}

function onRowMenu(e, i) {
  openContextMenu(e, menuFor(i))
}

function onMore(e, i) {
  openContextMenu(e, menuFor(i), { anchor: true })
}

function play(i) {
  // Playing a track that cannot play would start it, fail, and skip to the
  // next one: say why and offer the fix instead, and leave the queue alone.
  if (needsRepair(shown.value[i])) {
    offerRepair(shown.value[i])
    return
  }
  if (props.onPlay) props.onPlay(i)
  else playRows(shown.value, i)
}

// ----- keyboard ---------------------------------------------------------------
function moveCursor(to, extend) {
  const n = shown.value.length
  if (!n) return
  const i = Math.max(0, Math.min(n - 1, to))
  if (extend) selectRange(i)
  else selectOnly(i)
  list.value && list.value.scrollToIndex(i, { topInset: props.header ? 36 + props.stickyOffset : 0 })
}

function onKey(e) {
  if (/^(Arrow|Page|Home|End)/.test(e.key)) byKeys.value = true
  const n = shown.value.length
  if (!n || e.target !== root.value) return
  // A television's remote: past the ends of the list the focus moves on.
  if (isTv && !listKeeps(e.key, cursor.value, n)) return
  const pageRows = Math.max(1, Math.floor(((scroller.value && scroller.value.clientHeight) || 600) / rowHeight.value) - 2)
  switch (e.key) {
    case 'ArrowDown':
      e.preventDefault()
      moveCursor(cursor.value < 0 ? 0 : cursor.value + 1, e.shiftKey)
      break
    case 'ArrowUp':
      e.preventDefault()
      moveCursor(cursor.value < 0 ? 0 : cursor.value - 1, e.shiftKey)
      break
    case 'PageDown':
      e.preventDefault()
      moveCursor(cursor.value + pageRows, e.shiftKey)
      break
    case 'PageUp':
      e.preventDefault()
      moveCursor(cursor.value - pageRows, e.shiftKey)
      break
    case 'Home':
      e.preventDefault()
      moveCursor(0, e.shiftKey)
      break
    case 'End':
      e.preventDefault()
      moveCursor(n - 1, e.shiftKey)
      break
    case 'Enter':
      if (cursor.value >= 0) {
        e.preventDefault()
        play(cursor.value)
      }
      break
    case 'Escape':
      if (selected.value.size) {
        e.preventDefault()
        clearSelection()
      }
      break
    case 'Delete':
      if (props.onRemove && selected.value.size) {
        e.preventDefault()
        removeSelected()
      } else if (props.deletable && selected.value.size) {
        e.preventDefault()
        deleteRows(selectedRows.value)
      }
      break
    case 'a':
    case 'A':
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault()
        ticked.value = true
        setSelection(shown.value.map((r) => r.key))
      }
      break
    case 'ContextMenu':
    case 'F10':
      if (e.key === 'F10' && !e.shiftKey) break
      e.preventDefault()
      if (cursor.value < 0) selectOnly(0)
      {
        const el = root.value.querySelector('.tt-row.is-cursor') || root.value
        openContextMenu({ currentTarget: el, preventDefault() {}, stopPropagation() {} }, menuItems())
      }
      break
    default:
      break
  }
}

// Reached with Tab: show where the arrows will start from, the row they are
// on or, before there is one, the table itself.
function onGridFocus(e) {
  if (e.target !== root.value) return
  if (root.value.matches(':focus-visible')) byKeys.value = true
  // A remote: the list's own ring is on a row, so there is one straight away,
  // the first that can be seen. With none, the ring had gone for a press.
  if (isTv && cursor.value < 0 && shown.value.length) {
    byKeys.value = true
    const above = scroller.value ? scroller.value.getBoundingClientRect().top - root.value.getBoundingClientRect().top : 0
    cursor.value = Math.min(shown.value.length - 1, Math.max(0, Math.ceil(above / rowHeight.value)))
  }
}

function onFocusOut(e) {
  if (!root.value || !root.value.contains(e.relatedTarget)) focused.value = false
}

// ----- cells ----------------------------------------------------------------
// Only YouTube-backed rows can be liked; a local file with no videoId can't.
const videoIdOf = songVideoId

function dlState(row) {
  if (row.kind !== 'song') return 'none'
  if (libIndex.isDownloaded(row.raw)) return 'done'
  const item = tracker.getBySong(row.raw)
  if (!item) return 'none'
  if (item.isErrored()) return 'error'
  // Finished, and the library has been read since without it: the song was
  // deleted, here or in Explorer. It used to keep its check mark regardless,
  // with no Download button, as if it were still saved.
  if (item.isDownloaded()) {
    return libIndex.loadedAt.value > (item.completedAt || 0) ? 'none' : 'done'
  }
  return 'active'
}

// '' for anything that is fine, or not a saved track at all.
function fixState(row) {
  if (row.kind !== 'local') return ''
  const item = repairItemOf(row.file)
  if (item && (item.state === 'queued' || item.state === 'working')) return item.state
  // Repaired, and the library has not been read again yet: no button for
  // the second it takes, or it would offer to fix what was just fixed.
  if (item && (item.state === 'fixed' || item.state === 'fine')) return ''
  return row.problem ? 'broken' : ''
}

function fixTitle(row) {
  const item = repairItemOf(row.file)
  if (item && item.state === 'failed') {
    return t('repair.failedRow', { why: reasonText(item.reason) })
  }
  return t('repair.needs')
}

// Straight to the download manager, as the Downloads page does. Through
// downloadRows it went nowhere: the row had just been marked as on its way,
// and songs already on their way are not sent again, so the retry was
// dropped and the row spun with nothing behind it.
function retryDownload(row) {
  const item = tracker.getBySong(row.raw)
  if (item) {
    item.setDownloading()
    item.progress = 0
    item.message = ''
  }
  useDownloadManager().downloadSongs([row.raw])
}

const rtf = computed(() => new Intl.RelativeTimeFormat(currentLocale.value, { numeric: 'auto' }))
const dtf = computed(
  () => new Intl.DateTimeFormat(currentLocale.value, { day: 'numeric', month: 'short', year: 'numeric' })
)
function formatAdded(ts) {
  if (!ts) return ''
  const ms = ts * 1000
  const days = Math.round((ms - Date.now()) / 86400000)
  if (days > -1) return rtf.value.format(0, 'day')
  if (days > -30) return rtf.value.format(days, 'day')
  return dtf.value.format(new Date(ms))
}

function sortClass(key) {
  return { 'is-sorted': props.sortKey === key, 'is-sortable': props.sortable }
}

const SortArrow = {
  props: { dir: String },
  setup(p) {
    return () =>
      h(Icon, {
        icon: p.dir === 'desc' ? 'ph:caret-down-fill' : 'ph:caret-up-fill',
        class: 'h-3 w-3 text-accent',
      })
  },
}

// ----- sizing ---------------------------------------------------------------
let ro = null
onMounted(() => {
  ro = new ResizeObserver(([entry]) => {
    width.value = entry.contentRect.width
  })
  ro.observe(root.value)
})
onBeforeUnmount(() => ro && ro.disconnect())

defineExpose({ selectedRows, clearSelection, focus: () => root.value && root.value.focus() })
</script>

<style scoped>
.tt {
  position: relative;
  outline: none;
}
/* Always in the same place, just above the player, so notifications can stack
   clear of it (see ToastHost). It used to sit at the end of a short list, in
   the middle of the screen, right where they appear. */
.selbar {
  position: fixed;
  left: 50%;
  bottom: calc(var(--player-h) + var(--player-band, 0px) + 16px);
  z-index: 1040;
  display: flex;
  align-items: center;
  gap: 4px;
  width: max-content;
  max-width: calc(100vw - 32px);
  transform: translateX(-50%);
  padding: 6px 6px 6px 16px;
  border-radius: 999px;
  background: rgb(var(--c-elev));
  border: 1px solid rgb(var(--c-tint) / 0.1);
  box-shadow: var(--shadow-pop);
}
.selbar-count {
  margin-right: 8px;
  font-size: 13px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.selbar-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  color: rgb(var(--c-fg) / 0.85);
  transition: background-color 0.12s ease, color 0.12s ease;
}
.selbar-btn:hover {
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg));
}
.selbar-btn.is-danger:hover {
  color: rgb(var(--c-danger));
}
.selbar-close {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  margin-left: 2px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.selbar-close:hover {
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg));
}
/* Narrow: icons only, so the bar never runs off the edge. */
@media (max-width: 640px) {
  .selbar-btn span {
    display: none;
  }
}
.selbar-enter-active,
.selbar-leave-active {
  transition: opacity 0.16s ease, transform 0.18s var(--ease-out);
}
.selbar-enter-from,
.selbar-leave-to {
  opacity: 0;
  transform: translate(-50%, 10px);
}
/* Room under the last song, so the bar never hides it. */
.tt.has-bar {
  padding-bottom: 72px;
}
.tt-head,
.tt-row {
  display: grid;
  grid-template-columns: var(--tt-cols);
  column-gap: 16px;
  align-items: center;
  padding: 0 12px;
}
.tt-head {
  position: sticky;
  top: calc(var(--tt-sticky) + var(--sticky-shift, 0px));
  z-index: 3;
  height: 36px;
  margin-bottom: 8px;
  border-bottom: 1px solid rgb(var(--c-tint) / 0.08);
  background: rgb(var(--c-panel));
  font-size: 12px;
  font-weight: 500;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.tt-sort {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  height: 100%;
  text-align: left;
}
.tt-sort.is-sortable:hover,
.tt-sort.is-sorted {
  color: rgb(var(--c-fg));
}
.tt-sort:disabled {
  opacity: 1;
}
.tt-row {
  height: calc(100% - 2px);
  margin: 1px 0;
  border-radius: 6px;
  font-size: 14px;
}
.tt-row:hover {
  background: rgb(var(--c-tint) / 0.06);
}
.tt-row.is-selected {
  background: rgb(var(--c-tint) / 0.11);
}
/* The keyboard's place: drawn in the accent, strong enough to find on any
   palette, light or dark. */
.tt-row.is-cursor {
  box-shadow: inset 0 0 0 2px rgb(var(--c-accent) / 0.85);
}
.tt:focus-visible:not(.is-keyed) {
  outline: 2px solid rgb(var(--c-accent));
  outline-offset: 2px;
  border-radius: 6px;
}
.tt-row.is-gone {
  opacity: 0.45;
}
/* Where dragged rows will land. */
.tt-row.is-drop-before {
  box-shadow: inset 0 2px 0 rgb(var(--c-accent));
}
.tt-row.is-drop-after {
  box-shadow: inset 0 -2px 0 rgb(var(--c-accent));
}
.tt-cell {
  display: flex;
  align-items: center;
  min-width: 0;
}
.tt-c-index {
  position: relative;
  justify-content: center;
  font-size: 14px;
  color: rgb(var(--c-fg) / var(--fg-55));
  font-variant-numeric: tabular-nums;
}
.tt-head .tt-c-index {
  font-size: 12px;
}
.tt-play {
  position: absolute;
  inset: 0;
  display: none;
  place-items: center;
  color: rgb(var(--c-fg));
}
.tt-row:hover .tt-play {
  display: grid;
}
.tt-row:hover .tt-num,
.tt-row:hover .tt-eq {
  visibility: hidden;
}
.tt-row.is-current .tt-num,
.tt-row.is-current .tt-title {
  color: rgb(var(--c-accent));
}
.tt-c-title {
  gap: 12px;
}
.tt-art {
  position: relative;
  flex-shrink: 0;
  width: 40px;
  height: 40px;
}
.tt-cover {
  width: 40px;
  height: 40px;
}
/* The artwork is the play button: a scrim + glyph fades in on row hover,
   and stays put on the playing row so you can always find your place. */
.tt-art-play {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  border-radius: 4px;
  color: #fff;
  background: rgb(0 0 0 / 0.55);
  opacity: 0;
  transition:
    opacity 0.14s ease,
    background-color 0.14s ease;
}
.tt-art-play > .equalizer span {
  background: #fff;
}
.tt-art-play:hover {
  background: rgb(0 0 0 / 0.66);
}
.tt-art-play:active {
  transform: scale(0.94);
}
.tt-row:hover .tt-art-play,
.tt-row:focus-within .tt-art-play,
.tt-art-play.is-on {
  opacity: 1;
}
.tt-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
  color: rgb(var(--c-fg));
}
.tt-sub {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 13px;
  color: rgb(var(--c-fg) / var(--fg-58));
}
.tt-sub :deep(.artist-links) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tt-c-album,
.tt-c-added {
  font-size: 13px;
  color: rgb(var(--c-fg) / var(--fg-58));
}
.tt-c-album .link {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tt-c-added {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.tt-c-duration {
  justify-content: flex-end;
  gap: 4px;
}
.tt-status {
  display: grid;
  place-items: center;
  width: 28px;
}
html.is-touch .tt-status {
  width: 44px;
}
html.is-touch .tt-art-play::before {
  content: '';
  position: absolute;
  inset: -4px -4px -4px -8px;
}
.tt-time {
  width: 40px;
  text-align: right;
  font-size: 13px;
  color: rgb(var(--c-fg) / var(--fg-58));
  font-variant-numeric: tabular-nums;
}
.tt-head .tt-c-duration {
  justify-content: flex-end;
  padding-right: 32px;
}
.tt-hover {
  opacity: 0;
}
.tt-row:hover .tt-hover,
.tt-row:focus-within .tt-hover,
.tt-row.is-selected .tt-hover {
  opacity: 1;
}
/* A touch screen has no hover to show the menu with: it is always there. */
@media (hover: none) {
  .tt-more {
    opacity: 1;
  }
}
.tt.is-narrow .tt-time,
.tt.is-narrow .tt-c-duration > .tt-hover:not(.tt-more),
.tt.is-narrow .tt-status > .tt-hover {
  display: none;
}
.tt.is-narrow .tt-status {
  width: auto;
}
/* Its heading named the time, which is not shown. */
.tt.is-narrow .tt-head .tt-c-duration > * {
  visibility: hidden;
}
.tt-liked {
  color: rgb(var(--c-accent));
}
/* A saved track that will not play: still listed, clearly not ready. */
.tt-row.is-broken .tt-title,
.tt-row.is-broken .tt-sub,
.tt-row.is-broken .tt-art {
  opacity: 0.5;
}
.tt-waiting {
  color: rgb(var(--c-fg) / var(--fg-50));
}
.tt-liked:hover {
  color: rgb(var(--c-accent));
}
.tt-c-check {
  justify-content: center;
}
.is-dense .tt-row {
  font-size: 14px;
}

html.is-compact .tt-head {
  display: none;
}
/* A phone: the selection's bar above the bottom bar and the mini player. */
html.is-compact .selbar {
  bottom: calc(var(--dock-h, 66px) + 10px);
}
</style>
