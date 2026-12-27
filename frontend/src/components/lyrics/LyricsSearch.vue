<template>
  <Teleport to="body">
    <transition name="ls-modal">
      <!-- Lyrics found by hand: the song's title and artist, to change and
           ask again; every candidate found, as one list, the surest first
           (model/lyrics/rank.js), readable before one is picked. Where each
           was found is not the listener's concern. A page on a phone, a
           window on a computer. -->
      <div v-if="open" class="ls-backdrop" :class="{ 'is-phone': phone }" @mousedown.self="close">
        <div ref="shell" class="ls-shell" role="dialog" aria-modal="true" aria-labelledby="ls-title" tabindex="-1">
          <header class="ls-head">
            <button v-if="phone" class="ls-back press" :aria-label="t('common.close')" @click="close">
              <Icon icon="ph:arrow-left-bold" class="h-[22px] w-[22px]" />
            </button>
            <div class="ls-titles">
              <h2 id="ls-title" class="ls-title">{{ t('lyricsSearch.title') }}</h2>
              <p class="ls-sub" dir="auto">{{ songLine }}</p>
            </div>
            <button v-if="!phone" class="icon-btn is-round press" :title="t('common.close')" :aria-label="t('common.close')" @click="close">
              <Icon icon="ph:x-bold" class="h-4 w-4" />
            </button>
          </header>

          <form class="ls-form" @submit.prevent="search">
            <label class="ls-field">
              <span class="ls-label">{{ t('lyricsSearch.song') }}</span>
              <input v-model="title" class="field" type="text" dir="auto" enterkeyhint="search" spellcheck="false" />
            </label>
            <label class="ls-field">
              <span class="ls-label">{{ t('lyricsSearch.artist') }}</span>
              <input v-model="artist" class="field" type="text" dir="auto" enterkeyhint="search" spellcheck="false" />
            </label>
            <button class="btn-accent btn-pill press ls-go" type="submit" :disabled="!title.trim() || busy">
              <Icon icon="ph:magnifying-glass-bold" class="h-4 w-4" />
              {{ t('lyricsSearch.go') }}
            </button>
          </form>

          <div class="ls-list">
            <!-- Still looking: what has come is shown already, and the rest
                 takes its place in the list as it comes. -->
            <p v-if="searching" class="ls-searching" aria-live="polite">
              <span class="spinner h-3.5 w-3.5" />{{ t('lyricsSearch.searching') }}
            </p>

            <article
              v-for="(r, i) in results"
              :key="r.id"
              class="ls-item"
              :class="{ 'is-open': openId === r.id, 'is-showing': isShowing(r) }"
            >
              <button class="ls-item-head press" :aria-expanded="openId === r.id ? 'true' : 'false'" @click="toggle(r.id)">
                <span class="ls-item-top">
                  <span class="ls-item-name" dir="auto">{{ r.title }}</span>
                  <span class="ls-item-by" dir="auto">{{ r.artist }}</span>
                </span>
                <span class="ls-tags">
                  <span v-if="isShowing(r)" class="ls-tag is-showing">
                    <Icon icon="ph:check-circle-fill" class="h-3.5 w-3.5" />{{ t('lyricsSearch.showing') }}
                  </span>
                  <span v-else-if="r.this" class="ls-tag is-this">{{ t('lyricsSearch.thisRecording') }}</span>
                  <span v-else-if="i === 0 && r.sure >= 80" class="ls-tag is-this">{{ t('lyricsSearch.bestMatch') }}</span>
                  <span class="ls-tag" :class="{ 'is-timed': r.synced.length }">
                    <Icon :icon="r.words ? 'ph:text-aa-bold' : r.synced.length ? 'ph:clock-bold' : 'ph:text-align-left-bold'" class="h-3.5 w-3.5" />
                    {{ r.words ? t('lyricsSearch.wordByWord') : r.synced.length ? t('lyricsSearch.timed') : t('lyricsSearch.wordsOnly') }}
                  </span>
                  <span v-if="lengthWord(r)" class="ls-tag">{{ lengthWord(r) }}</span>
                </span>
                <span class="ls-preview" dir="auto">{{ preview(r) }}</span>
              </button>
              <div v-if="openId === r.id" class="ls-full">
                <ol class="ls-lines">
                  <li v-for="(line, i) in fullLines(r)" :key="i" :class="{ 'is-gap': !line.text }">
                    <span v-if="line.time != null" class="ls-time">{{ formatShort(line.time) }}</span>
                    <span dir="auto">{{ line.text || '♪' }}</span>
                  </li>
                </ol>
                <button class="btn-accent btn-pill press ls-use" :disabled="busy || isShowing(r)" @click="use(r)">
                  <span v-if="picking === r.id" class="spinner h-4 w-4" />
                  <Icon v-else icon="ph:check-bold" class="h-4 w-4" />
                  {{ isShowing(r) ? t('lyricsSearch.showing') : t('lyricsSearch.use') }}
                </button>
              </div>
            </article>

            <div v-if="asked && !busy && !results.length" class="ls-none">
              <Icon icon="ph:magnifying-glass" class="h-7 w-7" />
              <p class="ls-none-title">{{ t('lyricsSearch.none') }}</p>
              <p class="ls-none-text">{{ t('lyricsSearch.noneText') }}</p>
            </div>
          </div>

          <footer class="ls-foot">
            <button v-if="picked" class="btn btn-pill press" @click="automatic">
              <Icon icon="ph:arrow-counter-clockwise-bold" class="h-4 w-4" />
              {{ t('lyricsSearch.automatic') }}
            </button>
            <button v-if="!tv" class="btn btn-pill press" @click="searchWeb">
              <Icon icon="ph:globe-bold" class="h-4 w-4" />
              {{ t('lyricsSearch.web') }}
            </button>
            <button v-if="tools.canWrite" class="btn btn-pill press" @click="write">
              <Icon icon="ph:pencil-simple-bold" class="h-4 w-4" />
              {{ t('lyricsSearch.write') }}
            </button>
          </footer>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<script setup>
import { ref, reactive, computed, watch, nextTick, onBeforeUnmount } from 'vue'
import { Icon } from '@iconify/vue'
import API from '/src/model/api'
import { usePlayer } from '/src/model/player'
import { useUi } from '/src/model/ui'
import { useI18n } from '/src/i18n'
import { toast } from '/src/model/toast'
import { formatShort } from '/src/model/lyrics/lrc'
import { useLyricsTools } from '/src/model/lyrics/useLyricsTools'
import { openLyricsEditor } from '/src/model/lyrics/publish'
import { rankResults } from '/src/model/lyrics/rank'
import { desktop, isTv } from '/src/desktop/bridge'

const props = defineProps({ open: { type: Boolean, default: false } })
const emit = defineEmits(['close'])

const SOURCES = ['lrclib', 'ytm']

const { t } = useI18n()
const player = usePlayer()
const ui = useUi()
const tools = useLyricsTools()
const phone = computed(() => ui.isCompact.value)
const tv = isTv

const shell = ref(null)
const title = ref('')
const artist = ref('')
const asked = ref(false)
const state = reactive({ lrclib: 'idle', ytm: 'idle' })
const found = reactive({ lrclib: [], ytm: [] })
const openId = ref('')
const picking = ref('')
let query = null
let round = 0

const searching = computed(() => SOURCES.some((s) => state[s] === 'busy'))
const busy = computed(() => searching.value || !!picking.value)
const picked = computed(() => !!(player.lyricsSource.value && player.lyricsSource.value.picked))
const songLine = computed(() => [query && query.title, query && query.artist].filter(Boolean).join(' · '))

// Everything found, as one list: the same words once, the surest first.
const results = computed(() => rankResults(SOURCES.map((src) => found[src])))
function lengthWord(r) {
  if (r.diff == null) return ''
  if (Math.abs(r.diff) <= 1) return t('lyricsSearch.sameLength')
  return r.diff > 0 ? t('lyricsSearch.longer', { n: r.diff }) : t('lyricsSearch.shorter', { n: -r.diff })
}
function preview(r) {
  const words = r.synced.length ? r.synced.map((l) => l.text) : String(r.plain || '').split('\n')
  return words.filter(Boolean).slice(0, 2).join(' / ')
}
function fullLines(r) {
  if (r.synced.length) return r.synced
  return String(r.plain || '')
    .split('\n')
    .map((text) => ({ time: null, text }))
}

// The lyrics on screen, to mark among the results.
function isShowing(r) {
  const now = player.lyricsLines.value
  if (r.synced.length && now.length) {
    const a = r.synced.filter((l) => l.text).slice(0, 4)
    const b = now.filter((l) => l.text).slice(0, 4)
    return a.length === b.length && a.every((l, i) => l.text === b[i].text && Math.abs(l.time - b[i].time) < 0.06)
  }
  if (!r.synced.length && !now.length && player.lyricsPlain.value) {
    return String(r.plain || '').trim() === String(player.lyricsPlain.value).trim()
  }
  return false
}

function toggle(id) {
  openId.value = openId.value === id ? '' : id
}

async function ask(src, params, mine) {
  state[src] = 'busy'
  found[src] = []
  try {
    const res = await API.searchLyrics({ ...params, source: src })
    if (mine !== round) return
    found[src] = (res.data && res.data.results) || []
    state[src] = 'done'
  } catch {
    if (mine !== round) return
    state[src] = 'failed'
  }
}

function search() {
  if (!query || !title.value.trim()) return
  const mine = ++round
  asked.value = true
  openId.value = ''
  const params = {
    title: title.value.trim(),
    artist: artist.value.trim(),
    album: query.album || '',
    duration: query.duration || 0,
  }
  // The recording's own lyrics only while the search is for it.
  const same = params.title === query.title && params.artist === query.artist
  if (same && query.video_id) params.video_id = query.video_id
  SOURCES.forEach((src) => ask(src, params, mine))
}

async function use(r) {
  picking.value = r.id
  try {
    await player.pickLyrics(r)
    toast(t('lyricsSearch.used'), { icon: 'ph:check-circle-fill' })
    close()
  } catch {
    toast(t('lyricsSearch.useFailed'), { icon: 'ph:warning-circle' })
  } finally {
    picking.value = ''
  }
}

async function automatic() {
  close()
  await player.useAutomaticLyrics()
  toast(t('lyricsSearch.backToAutomatic'), { icon: 'ph:arrow-counter-clockwise' })
}

function searchWeb() {
  const words = [artist.value.trim(), title.value.trim(), t('lyricsSearch.webWord')].filter(Boolean).join(' ')
  desktop.openExternal(`https://www.google.com/search?q=${encodeURIComponent(words)}`)
}

function write() {
  close()
  openLyricsEditor()
}

function close() {
  emit('close')
}

// Escape, and a phone's back: closed, as any window of the app.
function onKey(e) {
  if (e.key !== 'Escape' || document.querySelector('.cm-layer')) return
  e.preventDefault()
  e.stopPropagation()
  close()
}

watch(
  () => props.open,
  async (on) => {
    window.removeEventListener('keydown', onKey, true)
    if (!on) return
    window.addEventListener('keydown', onKey, true)
    query = player.lyricsQuery()
    if (!query) {
      close()
      return
    }
    title.value = query.title
    artist.value = query.artist
    found.lrclib = []
    found.ytm = []
    state.lrclib = 'idle'
    state.ytm = 'idle'
    asked.value = false
    await nextTick()
    shell.value?.focus({ preventScroll: true })
    // Asked straight away: what the sources have for the song as it is
    // named is usually what is wanted, and typing comes after if not.
    search()
  },
  { immediate: true }
)
// Another song started: its own search, not the last one's.
watch(
  () => player.currentTrack.value,
  () => {
    if (props.open) close()
  }
)
onBeforeUnmount(() => window.removeEventListener('keydown', onKey, true))
</script>

<style scoped>
.ls-backdrop {
  position: fixed;
  inset: 0;
  /* With the lyrics editor: over the app, under its menus, toasts and
     questions. */
  z-index: 990;
  display: grid;
  place-items: center;
  padding: 16px;
  background: rgb(0 0 0 / 0.55);
  backdrop-filter: blur(10px) saturate(0.9);
}
[data-mode='light'] .ls-backdrop {
  background: rgb(210 214 222 / 0.7);
}
.ls-shell {
  display: flex;
  flex-direction: column;
  width: min(640px, 100%);
  height: min(760px, 100%);
  overflow: hidden;
  border-radius: 14px;
  border: 1px solid rgb(var(--c-tint) / 0.1);
  background: rgb(var(--c-elev));
  color: rgb(var(--c-fg));
  box-shadow: var(--shadow-pop);
  outline: none;
}
.ls-backdrop.is-phone {
  padding: 0;
  background: rgb(var(--c-panel));
  backdrop-filter: none;
}
.ls-backdrop.is-phone .ls-shell {
  width: 100%;
  height: 100%;
  border: 0;
  border-radius: 0;
  background: rgb(var(--c-panel));
  box-shadow: none;
  padding-top: var(--inset-top, 0px);
  padding-bottom: var(--inset-bottom, 0px);
}
.ls-head {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: 8px;
  padding: 14px 14px 6px 20px;
}
.is-phone .ls-head {
  height: 56px;
  padding: 0 12px 0 6px;
}
.ls-back {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  flex-shrink: 0;
  border-radius: 999px;
}
.ls-back:active {
  background: rgb(var(--c-tint) / 0.1);
}
.ls-titles {
  min-width: 0;
  flex: 1;
}
.ls-title {
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.01em;
}
.ls-sub {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.55);
}
.ls-form {
  display: grid;
  flex-shrink: 0;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto;
  align-items: end;
  gap: 8px;
  padding: 6px 20px 12px;
}
.is-phone .ls-form {
  grid-template-columns: minmax(0, 1fr);
  padding: 4px 16px 12px;
}
.ls-field {
  display: grid;
  gap: 4px;
  min-width: 0;
}
.ls-label {
  font-size: 11.5px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.6);
}
.ls-field .field {
  height: 40px;
  font-size: 14.5px;
}
html.is-touch .ls-field .field {
  height: 44px;
}
.ls-go {
  height: 40px;
  justify-content: center;
}
.is-phone .ls-go {
  height: 46px;
  font-size: 15px;
}
.ls-list {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  gap: 8px;
  padding: 4px 20px 16px;
  overflow-y: auto;
  border-top: 1px solid rgb(var(--c-tint) / 0.08);
}
.is-phone .ls-list {
  padding: 4px 16px 16px;
}
.ls-searching {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 2px 2px;
  color: rgb(var(--c-fg) / 0.65);
  font-size: 13px;
  font-weight: 600;
}
.ls-item {
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.05);
  transition: background-color 0.12s ease;
}
.ls-item.is-open {
  background: rgb(var(--c-tint) / 0.08);
}
.ls-item.is-showing {
  box-shadow: inset 0 0 0 1.5px rgb(var(--c-accent) / 0.6);
}
.ls-item-head {
  display: grid;
  width: 100%;
  gap: 6px;
  padding: 12px 14px;
  text-align: start;
}
.ls-item-top {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: 8px;
}
.ls-item-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14.5px;
  font-weight: 700;
}
.ls-item-by {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: rgb(var(--c-fg) / 0.6);
}
.ls-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.ls-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 22px;
  padding: 0 8px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.08);
  font-size: 11.5px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.7);
}
.ls-tag.is-timed svg,
.ls-tag.is-showing {
  color: rgb(var(--c-accent));
}
.ls-tag.is-showing {
  background: rgb(var(--c-accent) / 0.14);
}
.ls-tag.is-this {
  background: rgb(var(--c-accent) / 0.14);
  color: rgb(var(--c-fg));
}
.ls-tag.is-src {
  background: transparent;
  padding: 0 2px;
  color: rgb(var(--c-fg) / 0.5);
}
.ls-preview {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: rgb(var(--c-fg) / 0.75);
}
.ls-full {
  display: grid;
  gap: 10px;
  padding: 0 14px 14px;
}
.ls-lines {
  max-height: 260px;
  margin: 0;
  padding: 8px 10px;
  overflow-y: auto;
  border-radius: 10px;
  background: rgb(var(--c-panel) / 0.6);
  list-style: none;
}
.ls-lines li {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr);
  gap: 6px;
  padding: 3px 0;
  font-size: 14px;
  line-height: 1.4;
}
.ls-lines li:not(:has(.ls-time)) {
  grid-template-columns: minmax(0, 1fr);
}
.ls-lines li.is-gap {
  color: rgb(var(--c-fg) / 0.4);
}
.ls-time {
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.45);
  padding-top: 2px;
}
.ls-use {
  height: 42px;
  justify-content: center;
}
.ls-none {
  display: grid;
  justify-items: center;
  gap: 6px;
  padding: 32px 16px;
  text-align: center;
  color: rgb(var(--c-fg) / 0.6);
}
.ls-none-title {
  font-size: 15px;
  font-weight: 700;
  color: rgb(var(--c-fg));
}
.ls-none-text {
  max-width: 34ch;
  font-size: 13px;
}
.ls-foot {
  display: flex;
  flex-shrink: 0;
  flex-wrap: wrap;
  gap: 8px;
  padding: 12px 20px 16px;
  border-top: 1px solid rgb(var(--c-tint) / 0.08);
}
.is-phone .ls-foot {
  padding: 10px 16px 12px;
}
.is-phone .ls-foot .btn {
  flex: 1 1 auto;
  justify-content: center;
  height: 42px;
}
.ls-modal-enter-active,
.ls-modal-leave-active {
  transition: opacity 0.18s ease;
}
.ls-modal-enter-active .ls-shell,
.ls-modal-leave-active .ls-shell {
  transition: transform 0.22s var(--ease-out);
}
.ls-modal-enter-from,
.ls-modal-leave-to {
  opacity: 0;
}
.ls-modal-enter-from .ls-shell,
.ls-modal-leave-to .ls-shell {
  transform: translateY(8px) scale(0.985);
}
@media (prefers-reduced-motion: reduce) {
  .ls-modal-enter-active .ls-shell,
  .ls-modal-leave-active .ls-shell {
    transition: none;
  }
}
</style>
