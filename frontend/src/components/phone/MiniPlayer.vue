<template>
  <!-- The song playing, on a pane of glass tinted by its cover, floating
       above the places: tapped or swiped up it opens Now Playing, swiped
       sideways it changes song. Play sits inside the song's progress. -->
  <div
    v-if="cur"
    ref="card"
    class="mini"
    :class="{ 'is-tinted': !!tone, 'is-sliding': slide.on }"
    :style="tone ? { '--mini-tone': tone.bar } : null"
    data-tour="player"
    @pointerdown="down"
    @pointermove="move"
    @pointerup="up"
    @pointercancel="cancel"
    @click="onTap"
    @contextmenu="onMenu"
  >
    <div class="mini-song" :style="slideStyle">
      <span class="mini-art-wrap" style="view-transition-name: np-cover" data-tour="np-cover">
        <CoverImage :key="songKey" :src="cur.cover" :size="44" radius="sm" class="mini-art" eager />
        <span v-if="player.isBuffering.value" class="mini-busy"><span class="spinner h-4 w-4 text-white" /></span>
      </span>
      <div :key="songKey" class="mini-words">
        <p class="mini-title">{{ cur.title }}</p>
        <p class="mini-artist">{{ row ? row.artistText : '' }}</p>
      </div>
    </div>
    <button
      class="mini-btn mini-play"
      :aria-label="player.isPlaying.value ? t('player.pause') : t('player.play')"
      @click.stop="toggle"
    >
      <!-- How far the song has got, round the button. -->
      <svg class="mini-ring" :class="{ 'is-busy': player.isBuffering.value }" viewBox="0 0 46 46" aria-hidden="true">
        <circle class="mini-ring-track" cx="23" cy="23" r="21" />
        <circle
          v-if="!(cur && cur.type === 'radio') || player.isBuffering.value"
          class="mini-ring-done"
          cx="23"
          cy="23"
          r="21"
          :style="{ strokeDashoffset: ringOffset }"
        />
      </svg>
      <PlayPauseIcon :playing="player.isPlaying.value" class="mini-play-icon" />
    </button>
    <button
      class="mini-btn mini-next"
      :disabled="!hasNext"
      :aria-label="t('player.next')"
      @click.stop="player.next()"
    >
      <Icon icon="ph:skip-forward-fill" class="h-[26px] w-[26px]" />
    </button>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import { Icon } from '@iconify/vue'
import { useShownPlayer } from '/src/model/devices/view'
import { queueRow, trackMenu } from '/src/model/tracks'
import { openContextMenu } from '/src/model/contextMenu'
import { openNowPlaying } from '/src/model/nowPlaying'
import { coverTone } from '/src/model/artAccent'
import { haptic } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'
import CoverImage from '/src/components/ui/CoverImage.vue'
import PlayPauseIcon from '/src/components/ui/PlayPauseIcon.vue'

const { t } = useI18n()
// The player as shown: another device's, while this one controls it.
const player = useShownPlayer()

const cur = computed(() => player.currentTrack.value)
const songKey = computed(() => {
  const c = cur.value
  return c ? c.video_id || c.file || c.url || c.title || '' : ''
})
const row = computed(() => (cur.value ? queueRow(cur.value, player.currentIndex.value) : null))
const tone = computed(() => coverTone.value)
// The ring: its length, less what is still to play.
const RING = 2 * Math.PI * 21
const ringOffset = computed(() => RING * (1 - Math.min(1, Math.max(0, (player.progressPct.value || 0) / 100))))
const hasNext = computed(() => player.remote.value || player.upcoming.value.length > 0 || player.repeatMode.value === 'all')

function toggle() {
  haptic(player.isPlaying.value ? 'pause' : 'play')
  player.toggle()
}

function onMenu(e) {
  if (row.value) openContextMenu(e, trackMenu([row.value], { queue: true, playing: true }))
}

// --- Fingers ------------------------------------------------------------------
// Sideways past a third of the card (or flicked) changes song; up opens Now
// Playing; a touch that starts in the system's back-gesture strip at either
// edge is the system's, not ours.
const card = ref(null)
const EDGE = 24
const slide = reactive({ on: false, dx: 0 })
let start = null
let moved = false
const slideStyle = computed(() =>
  slide.dx ? { transform: `translateX(${slide.dx}px)`, opacity: String(1 - Math.min(0.6, Math.abs(slide.dx) / 300)) } : null
)

function down(e) {
  if (e.button > 0 || e.target.closest('button')) return
  if (e.clientX < EDGE || e.clientX > window.innerWidth - EDGE) return
  start = { x: e.clientX, y: e.clientY, t: performance.now(), id: e.pointerId, axis: '' }
  moved = false
}
function move(e) {
  if (!start || e.pointerId !== start.id) return
  const dx = e.clientX - start.x
  const dy = e.clientY - start.y
  if (!start.axis) {
    if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return
    start.axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y'
    moved = true
    card.value && card.value.setPointerCapture && card.value.setPointerCapture(e.pointerId)
  }
  if (start.axis === 'x') {
    slide.on = true
    // Nothing that way: it gives a little, and comes back.
    const blocked = (dx < 0 && !hasNext.value) || (dx > 0 && !cur.value)
    slide.dx = blocked ? dx * 0.3 : dx
  }
}
function up(e) {
  if (!start || e.pointerId !== start.id) return
  const dx = e.clientX - start.x
  const dy = e.clientY - start.y
  const fast = Math.abs(dx) / Math.max(1, performance.now() - start.t) > 0.5
  const width = card.value ? card.value.offsetWidth : 320
  if (start.axis === 'x' && (Math.abs(dx) > width / 3 || (fast && Math.abs(dx) > 30))) {
    haptic('threshold')
    if (dx < 0 && hasNext.value) player.next()
    else if (dx > 0) player.prev()
  } else if (start.axis === 'y' && dy < -30) {
    openNowPlaying()
  }
  cancel()
}
function cancel() {
  start = null
  slide.on = false
  slide.dx = 0
}
function onTap(e) {
  if (moved) {
    moved = false
    return
  }
  if (e.target.closest('button')) return
  openNowPlaying()
}
</script>

<style scoped>
.mini {
  --mini-tone: var(--c-panel);
  /* The card the player grows out of (index.css). */
  view-transition-name: np-card;
  position: relative;
  display: flex;
  align-items: center;
  gap: 2px;
  height: 64px;
  margin: 0 12px;
  padding: 0 6px 0 10px;
  overflow: hidden;
  border-radius: 22px;
  /* Glass: the page shows through, frosted, with the cover's colour in it. */
  background: color-mix(in srgb, rgb(var(--mini-tone)) 38%, rgb(var(--c-panel) / 0.6));
  -webkit-backdrop-filter: blur(22px) saturate(1.7);
  backdrop-filter: blur(22px) saturate(1.7);
  box-shadow:
    0 10px 26px rgb(0 0 0 / 0.3),
    0 2px 6px rgb(0 0 0 / 0.16),
    inset 0 0 0 1px rgb(var(--c-fg) / 0.08),
    inset 0 1px 0 rgb(255 255 255 / 0.1);
  transition: background-color 0.6s ease;
  touch-action: pan-y;
  -webkit-tap-highlight-color: transparent;
  user-select: none;
  -webkit-user-select: none;
}
.mini.is-tinted {
  --c-fg: 255 255 255;
  --c-tint: 255 255 255;
  color: #fff;
  background: color-mix(in srgb, rgb(var(--mini-tone)) 62%, rgb(12 12 14 / 0.55));
}
.mini-song {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 12px;
  min-width: 0;
  transition:
    transform 0.28s cubic-bezier(0.2, 0, 0, 1),
    opacity 0.28s ease;
}
.mini.is-sliding .mini-song {
  transition: none;
}
.mini-art-wrap {
  position: relative;
  flex-shrink: 0;
  width: 44px;
  height: 44px;
  overflow: hidden;
  border-radius: 12px;
}
.mini-art {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  animation: mini-in 0.4s var(--ease-out) both;
}
.mini-busy {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: rgb(0 0 0 / 0.45);
}
.mini-words {
  min-width: 0;
  animation: mini-words-in 0.3s var(--ease-out) both;
}
@keyframes mini-in {
  from {
    opacity: 0;
    transform: scale(0.85);
  }
}
@keyframes mini-words-in {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
}
.mini-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14.5px;
  font-weight: 650;
  line-height: 1.3;
  color: rgb(var(--c-fg));
}
.mini-artist {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  line-height: 1.3;
  color: rgb(var(--c-fg) / 0.7);
}
.mini-btn {
  position: relative;
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 48px;
  height: 52px;
  border-radius: 999px;
  color: rgb(var(--c-fg));
  touch-action: manipulation;
  transition: transform 0.35s cubic-bezier(0.3, 1.5, 0.5, 1);
}
.mini-btn:active {
  transform: scale(0.88);
}
.mini-btn:disabled {
  opacity: 0.35;
}
.mini-play {
  width: 52px;
}
.mini-ring {
  position: absolute;
  left: 3px;
  top: 3px;
  width: 46px;
  height: 46px;
  transform: rotate(-90deg);
  overflow: visible;
}
.mini-ring circle {
  fill: none;
  stroke-width: 2.5;
}
.mini-ring-track {
  stroke: rgb(var(--c-fg) / 0.16);
}
.mini-ring-done {
  stroke: rgb(var(--c-fg));
  stroke-linecap: round;
  stroke-dasharray: 131.95;
  transition: stroke-dashoffset 0.5s linear;
}
/* Loading: a short arc goes round and round. */
.mini-ring.is-busy .mini-ring-done {
  stroke-dashoffset: 100 !important;
  transform-origin: 23px 23px;
  animation: mini-spin 0.9s linear infinite;
}
@keyframes mini-spin {
  to {
    transform: rotate(360deg);
  }
}
.mini-play-icon {
  width: 24px;
  height: 24px;
}
/* Phones under 360 wide: the next button goes, the swipe still changes song. */
@media (max-width: 359px) {
  .mini-next {
    display: none;
  }
}
@media (prefers-reduced-motion: reduce) {
  .mini-art,
  .mini-words {
    animation: none;
  }
}
</style>
