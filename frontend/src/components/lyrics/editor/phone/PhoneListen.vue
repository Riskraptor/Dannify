<template>
  <!-- The song while the words are written, in one row a thumb reaches:
       play, five seconds back and on, where it is, and how fast. The line
       under it moves the song when dragged. -->
  <div class="pl" role="group" :aria-label="t('publish.listenLabel')">
    <div class="pl-row">
      <button class="pl-play press" :aria-label="playing ? t('player.pause') : t('player.play')" @mousedown.prevent @click="listen.toggle()">
        <Icon :icon="playing ? 'ph:pause-fill' : 'ph:play-fill'" class="h-5 w-5" />
      </button>
      <button class="pl-skip press" :aria-label="t('publish.back5')" @mousedown.prevent @click="listen.back()">
        <Icon icon="ph:arrow-counter-clockwise-bold" class="h-5 w-5" />
      </button>
      <button class="pl-skip press" :aria-label="t('publish.fwd5')" @mousedown.prevent @click="listen.forward()">
        <Icon icon="ph:arrow-clockwise-bold" class="h-5 w-5" />
      </button>
      <span class="pl-clock" data-time>{{ formatShort(now) }} / {{ formatShort(duration) }}</span>
      <button class="pl-rate press" :aria-label="t('publish.playbackSpeed')" @mousedown.prevent @click="nextRate">{{ rateLabel }}</button>
    </div>
    <div
      ref="scrubEl"
      class="pl-scrub"
      role="slider"
      tabindex="-1"
      :aria-label="t('publish.position')"
      aria-valuemin="0"
      :aria-valuemax="Math.round(duration)"
      :aria-valuenow="Math.round(now)"
      @mousedown.prevent
      @pointerdown="onScrubDown"
    >
      <div class="pl-track"><div class="pl-fill" :style="{ width: progress + '%' }" /></div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, inject, onBeforeUnmount } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { LYRICS_EDITOR } from '/src/model/lyrics/useLyricsSubmit'
import { formatShort } from '/src/model/lyrics/lrc'

// Slower, not faster: fast words are what need catching.
const RATES = [1, 0.75, 0.5]

const { t } = useI18n()
const { session, player, listen } = inject(LYRICS_EDITOR)

const scrubEl = ref(null)
const playing = computed(() => player.isPlaying.value)
const now = computed(() => player.currentTime.value || 0)
const duration = computed(() => player.duration.value || 0)
const rate = computed(() => player.playbackRate.value || 1)
const rateLabel = computed(() => `${Math.round(rate.value * 100) / 100}×`)
const progress = computed(() => (duration.value ? Math.min(100, Math.max(0, (now.value / duration.value) * 100)) : 0))

function nextRate() {
  const at = RATES.findIndex((r) => Math.abs(r - rate.value) < 0.01)
  session.setRate(RATES[(at + 1) % RATES.length])
}

function scrubAt(clientX) {
  const rect = scrubEl.value?.getBoundingClientRect()
  if (!rect || !rect.width || !duration.value) return
  session.seekTo(duration.value * Math.max(0, Math.min(1, (clientX - rect.left) / rect.width)))
}
let stopDrag = null
function onScrubDown(e) {
  scrubAt(e.clientX)
  const move = (ev) => scrubAt(ev.clientX)
  const up = () => stopDrag?.()
  stopDrag = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', up)
    stopDrag = null
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', up)
}
onBeforeUnmount(() => stopDrag?.())
</script>

<style scoped>
.pl {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.pl-row {
  display: flex;
  align-items: center;
  gap: 4px;
}
.pl-play {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  flex-shrink: 0;
  border-radius: 999px;
  background: rgb(var(--c-fg));
  color: rgb(var(--c-panel));
}
.pl-skip {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  flex-shrink: 0;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.85);
}
.pl-skip:active {
  background: rgb(var(--c-tint) / 0.1);
}
.pl-clock {
  flex: 1;
  min-width: 0;
  padding-left: 6px;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.7);
}
.pl-rate::before {
  content: '';
  position: absolute;
  inset: -5px 0;
}
.pl-rate {
  position: relative;
  height: 34px;
  min-width: 52px;
  padding: 0 12px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.08);
  font-size: 13px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
/* A thin line, with a finger's height to catch it by. */
.pl-scrub {
  position: relative;
  display: flex;
  align-items: center;
  height: 22px;
  touch-action: none;
}
/* A finger's height to land on, with the bar and what is around it as they are. */
.pl-scrub::before {
  content: '';
  position: absolute;
  inset: -11px 0;
}
.pl-track {
  width: 100%;
  height: 4px;
  overflow: hidden;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.14);
}
.pl-fill {
  height: 100%;
  background: rgb(var(--c-fg));
}
</style>
