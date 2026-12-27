<template>
  <div class="plain-scroll" :class="{ 'is-large': large }" tabindex="0" :aria-label="t('lyrics.title')">
    <p class="plain-note">
      <Icon icon="ph:info" class="h-4 w-4 shrink-0" />
      <span class="min-w-0 flex-1">{{ t('lyrics.plainOnly') }}</span>
      <button v-if="tools.canWrite" class="plain-link press" @click="tools.contribute">{{ t('lyrics.addTiming') }}</button>
    </p>
    <!-- One paragraph per line, each finding its own direction: a song can
         go from Arabic to English and back. Set as the timed lines are, big
         and bold, only still. -->
    <div class="plain-text selectable">
      <p v-for="(line, i) in rows" :key="i" dir="auto" :class="{ 'is-gap': !line }">
        {{ line }}<span v-if="romanOf.get(line)" class="plain-roman">{{ romanOf.get(line) }}</span>
      </p>
    </div>
    <p v-if="credit" class="plain-credit">{{ credit }}</p>
  </div>
</template>

<script setup>
import { computed, shallowRef } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { usePlayer } from '/src/model/player'
import { useLyricsTools, lyricsCredit } from '/src/model/lyrics/useLyricsTools'

const props = defineProps({
  text: { type: String, required: true },
  large: { type: Boolean, default: false },
})

const { t } = useI18n()
const tools = useLyricsTools()
const player = usePlayer()
const credit = computed(() => lyricsCredit(player.lyricsSource.value, t))
// The romanised lines (model/lyrics/roman.js), as under the timed lines.
const roman = shallowRef(null)
import('/src/model/lyrics/roman').then((m) => (roman.value = m.useRoman()))
const NONE = new Map()
const romanOf = computed(() => (roman.value ? roman.value.romanOf.value : NONE))

// Runs of blank lines are one gap between verses.
const rows = computed(() =>
  props.text
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l, i, all) => l || (i > 0 && all[i - 1]))
)
</script>

<style scoped>
.plain-scroll {
  height: 100%;
  overflow-y: auto;
  overflow-x: hidden;
  scrollbar-width: none;
  padding: 0.75rem 0.75rem 2.5rem 0.6rem;
  overflow-anchor: none;
  -webkit-mask-image: linear-gradient(to bottom, #000 0, #000 88%, transparent 100%);
  mask-image: linear-gradient(to bottom, #000 0, #000 88%, transparent 100%);
}
.plain-scroll::-webkit-scrollbar {
  display: none;
}
.plain-scroll:focus-visible {
  outline-offset: -2px;
  border-radius: 10px;
}
/* What these lyrics are, and the way to time them: a calm glass strip. */
.plain-note {
  position: sticky;
  top: 0;
  z-index: 2;
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 18px;
  padding: 8px 8px 8px 12px;
  border-radius: 14px;
  border: 1px solid rgb(var(--c-tint) / 0.1);
  background: rgb(var(--c-tint) / 0.07);
  -webkit-backdrop-filter: blur(16px) saturate(1.3);
  backdrop-filter: blur(16px) saturate(1.3);
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.4;
  color: rgb(var(--c-fg) / 0.8);
}
/* The action is the point of the note, so it looks like one. */
.plain-link {
  flex: none;
  height: 30px;
  padding: 0 13px;
  border-radius: 999px;
  font-weight: 700;
  font-size: 12.5px;
  color: rgb(var(--lx-fg, var(--c-accent-fg)));
  background: rgb(var(--lx, var(--c-accent)));
  transition: filter 0.15s ease;
}
.plain-link:hover {
  filter: brightness(1.08);
}
html.is-touch .plain-link {
  height: 36px;
  padding: 0 16px;
  font-size: 13.5px;
}
.plain-text {
  font-family: var(--font-display, theme('fontFamily.display'));
  font-size: 1.12rem;
  font-weight: 700;
  line-height: 1.42;
  letter-spacing: -0.01em;
  color: rgb(var(--c-fg) / 0.88);
}
.plain-text p {
  overflow-wrap: anywhere;
  text-align: start;
  padding: 0.12em 0;
}
.plain-text p.is-gap {
  height: 0.9em;
}
.plain-roman {
  display: block;
  font-family: var(--font-body, theme('fontFamily.sans'));
  font-size: 0.62em;
  font-weight: 600;
  line-height: 1.35;
  letter-spacing: 0;
  opacity: 0.7;
}
.plain-credit {
  padding: 28px 0 8px;
  font-size: 12px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.6);
}
/* The full Now Playing: the timed lines' size and left edge. */
.is-large {
  padding-left: 3.4rem;
}
.is-large .plain-text {
  font-size: clamp(1.35rem, 2vw, 1.85rem);
  line-height: 1.34;
}
.is-large .plain-text p {
  padding: 0.18em 0;
}
html.is-compact .is-large {
  padding-left: 0.6rem;
}
html.is-touch .is-large .plain-text,
html.is-compact .is-large .plain-text {
  font-size: 1.6rem;
  font-weight: 800;
  line-height: 1.3;
  letter-spacing: -0.015em;
}
</style>
