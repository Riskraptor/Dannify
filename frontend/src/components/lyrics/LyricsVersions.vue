<template>
  <transition name="bar">
    <div
      v-if="tools.versionsOpen.value"
      class="versions-card"
      role="dialog"
      :aria-label="t('lyrics.versionsTitle')"
      @keydown.esc.stop.prevent="tools.versionsOpen.value = false"
    >
      <div class="vc-head">
        <div class="min-w-0 flex-1">
          <p class="vc-title">{{ t('lyrics.versionsTitle') }}</p>
          <p class="vc-sub">{{ t('lyrics.versionsHint') }}</p>
        </div>
        <button
          class="icon-btn is-round press vc-close shrink-0"
          :title="t('common.close')"
          :aria-label="t('common.close')"
          @click="tools.versionsOpen.value = false"
        >
          <Icon icon="ph:x-bold" class="h-3.5 w-3.5" />
        </button>
      </div>

      <div v-if="tools.versionsLoading.value" class="vc-loading"><span class="spinner h-5 w-5" /></div>
      <!-- Each version said for what it is, so the choice is not a blind
           "next": how it is timed, its length beside the song's, its size,
           and how it starts. Picking one keeps it for this song. -->
      <ul v-else class="vc-list" role="listbox" :aria-label="t('lyrics.versionsTitle')">
        <li v-for="v in tools.versions.value" :key="v.index">
          <button
            class="vc-item press"
            :class="{ 'is-on': v.index === current }"
            role="option"
            :aria-selected="v.index === current ? 'true' : 'false'"
            :disabled="tools.switching.value"
            @click="tools.chooseVersion(v.index)"
          >
            <span class="vc-radio" aria-hidden="true" />
            <span class="min-w-0 flex-1">
              <span class="vc-name">
                {{ t('lyrics.versionName', { n: v.index + 1 }) }}
                <span v-if="v.index === 0" class="vc-best">{{ t('lyrics.versionBest') }}</span>
              </span>
              <span class="vc-meta">{{ meta(v.about) }}</span>
              <span v-if="v.preview.length" class="vc-preview" dir="auto">{{ v.preview.join(' / ') }}</span>
            </span>
          </button>
        </li>
      </ul>
      <!-- Only the one: said, rather than a list that looks unfinished. -->
      <p v-if="!tools.versionsLoading.value && tools.versions.value.length < 2" class="vc-only">
        {{ t('lyrics.versionOnly') }}
      </p>
      <!-- None of them right: look for others by hand. -->
      <button class="vc-search press" @click="searchOthers">
        <Icon icon="ph:magnifying-glass-bold" class="h-4 w-4" />
        {{ t('lyricsSearch.others') }}
      </button>
    </div>
  </transition>
</template>

<script setup>
import { computed } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { usePlayer } from '/src/model/player'
import { useLyricsTools } from '/src/model/lyrics/useLyricsTools'

const { t } = useI18n()
const player = usePlayer()
const tools = useLyricsTools()
const current = computed(() => player.lyricVersionIndex.value || 0)

function clock(seconds) {
  const s = Math.round(seconds)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

function meta(about = {}) {
  const parts = [about.words ? t('lyrics.versionWords') : t('lyrics.versionLines')]
  if (typeof about.diff === 'number') {
    const d = Math.abs(about.diff)
    const fit =
      d <= 2
        ? t('lyrics.versionSame')
        : about.diff > 0
          ? t('lyrics.versionLonger', { count: d })
          : t('lyrics.versionShorter', { count: d })
    parts.push(about.length ? `${clock(about.length)} · ${fit}` : fit)
  } else if (about.length) {
    parts.push(clock(about.length))
  }
  if (about.lines) parts.push(t('lyrics.versionLineCount', { count: about.lines }))
  // Who wrote the words down, when a publisher did; never where they were found.
  if (about.credit) parts.push(about.credit)
  return parts.join(' · ')
}

function searchOthers() {
  tools.versionsOpen.value = false
  tools.search()
}
</script>

<style scoped>
.vc-search {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  height: 40px;
  margin: 2px 6px 0 0;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.1);
  font-size: 13px;
  font-weight: 600;
}
.vc-search:hover {
  background: rgb(var(--c-tint) / 0.16);
}
/* Dark glass in every theme, as the timing card (LyricsOffsetBar.vue). */
.versions-card {
  --c-fg: 255 255 255;
  --c-tint: 255 255 255;
  position: absolute;
  bottom: 0.75rem;
  left: 50%;
  z-index: 8;
  display: flex;
  width: min(420px, calc(100% - 1rem));
  max-height: calc(100% - 1.5rem);
  flex-direction: column;
  gap: 8px;
  padding: 12px 8px 8px 14px;
  border-radius: 20px;
  border: 1px solid rgb(255 255 255 / 0.12);
  background: rgb(18 18 22 / 0.74);
  -webkit-backdrop-filter: blur(24px) saturate(1.5);
  backdrop-filter: blur(24px) saturate(1.5);
  box-shadow: var(--shadow-pop);
  color: rgb(var(--c-fg));
  transform: translateX(-50%);
}
:global([data-mode='light'] .versions-card) {
  --lx: 255 255 255;
  --lx-fg: 20 22 26;
}
:global(html[data-glass='off'] .versions-card),
:global(html[data-ram='low'] .versions-card) {
  background: rgb(28 28 32 / 0.97);
}
.vc-close {
  width: 30px;
  height: 30px;
}
html.is-touch .vc-close {
  width: 40px;
  height: 40px;
}
.vc-only {
  padding: 2px 10px 4px 0;
  font-size: 12.5px;
  line-height: 1.45;
  color: rgb(var(--c-fg) / 0.7);
}
.vc-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding-right: 4px;
}
.vc-title {
  font-size: 13px;
  font-weight: 700;
}
.vc-sub {
  margin-top: 2px;
  font-size: 11.5px;
  color: rgb(var(--c-fg) / 0.6);
}
.vc-loading {
  display: grid;
  place-items: center;
  padding: 18px 0;
  color: rgb(var(--c-fg) / 0.7);
}
.vc-list {
  display: flex;
  min-height: 0;
  flex-direction: column;
  gap: 2px;
  overflow-y: auto;
  padding-right: 4px;
}
.vc-item {
  display: flex;
  width: 100%;
  align-items: flex-start;
  gap: 10px;
  padding: 8px 10px 8px 6px;
  border-radius: 10px;
  text-align: left;
  transition: background-color 0.12s ease;
}
.vc-item:hover {
  background: rgb(255 255 255 / 0.07);
}
html.is-touch .vc-item {
  padding: 12px 12px 12px 8px;
}
html.is-touch .vc-search {
  height: 46px;
}
.vc-item.is-on {
  background: rgb(var(--lx, var(--c-accent)) / 0.14);
}
.vc-radio {
  width: 14px;
  height: 14px;
  flex: none;
  margin-top: 2px;
  border-radius: 50%;
  border: 2px solid rgb(var(--c-fg) / 0.4);
}
.vc-item.is-on .vc-radio {
  border: 4px solid rgb(var(--lx, var(--c-accent)));
}
.vc-name {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
}
.vc-best {
  padding: 1px 7px;
  border-radius: 999px;
  background: rgb(var(--lx, var(--c-accent)) / 0.12);
  font-size: 10.5px;
  font-weight: 700;
  color: rgb(var(--lx, var(--c-accent)));
}
.vc-meta,
.vc-preview {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.vc-meta {
  margin-top: 2px;
  font-size: 11.5px;
  color: rgb(var(--c-fg) / 0.65);
}
.vc-preview {
  margin-top: 2px;
  font-size: 11.5px;
  color: rgb(var(--c-fg) / 0.6);
}
.bar-enter-active,
.bar-leave-active {
  transition:
    opacity 0.2s ease,
    transform 0.2s ease;
}
.bar-enter-from,
.bar-leave-to {
  opacity: 0;
  transform: translate(-50%, 10px);
}
</style>
