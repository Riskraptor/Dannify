<template>
  <!-- Stations, one to a row: its picture, its name, where it is and how it
       sounds, and a heart to keep it. A row is a finger's height. Scrolled to
       its end, the next ones are asked for (more). -->
  <ul class="sl" role="list">
    <li
      v-for="(s, i) in stations"
      :key="s.uuid"
      class="sl-row"
      :class="{ 'is-current': isCurrent(s) }"
      @contextmenu.prevent="onMenu($event, s)"
    >
      <button
        class="sl-main"
        :aria-label="s.name"
        @pointerdown="warm(s)"
        @pointerenter="rest($event, s)"
        @pointerleave="unrest"
        @click="play(i)"
      >
        <!-- Its initials on its colour at once; its picture over them once it
             has come (the first screen's asked for at once, the rest as they
             near). A small icon is shown whole, not blown up. -->
        <span class="sl-logo" :style="{ '--hue': stationHue(s.uuid) }">
          <span v-if="!shown[s.uuid]" class="sl-initials">{{ initials(s.name) }}</span>
          <img
            v-if="!broken[s.uuid]"
            :src="logoURL(s)"
            alt=""
            :loading="i < FIRST_SCREEN ? 'eager' : 'lazy'"
            decoding="async"
            :class="{ 'is-in': shown[s.uuid], 'is-small': small[s.uuid] }"
            @load="arrived($event, s)"
            @error="broken[s.uuid] = true"
          />
          <span v-if="isCurrent(s)" class="sl-now">
            <span v-if="player.isBuffering.value" class="spinner h-4 w-4 text-white" />
            <span v-else-if="player.isPlaying.value" class="sl-bars" aria-hidden="true"><i /><i /><i /></span>
            <Icon v-else icon="ph:play-fill" class="h-4 w-4 text-white" />
          </span>
        </span>
        <span class="sl-words">
          <span class="sl-name">{{ s.name }}</span>
          <span class="sl-sub">{{ lineOf(s) }}</span>
        </span>
      </button>
      <button
        class="sl-heart press"
        :class="{ 'is-on': isFavourite(s.uuid) }"
        :aria-pressed="isFavourite(s.uuid)"
        :aria-label="isFavourite(s.uuid) ? t('radio.removeFavourite') : t('radio.addFavourite')"
        :title="isFavourite(s.uuid) ? t('radio.removeFavourite') : t('radio.addFavourite')"
        @click="fav(s)"
      >
        <Icon :icon="isFavourite(s.uuid) ? 'ph:heart-fill' : 'ph:heart'" class="h-[22px] w-[22px]" />
      </button>
    </li>
    <li v-if="more" ref="end" class="sl-end" aria-hidden="true">
      <span v-if="loadingMore" class="spinner h-5 w-5" />
    </li>
  </ul>
</template>

<script setup>
import { onBeforeUnmount, reactive, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { usePlayer } from '/src/model/player'
import { favourites, isFavourite as favNow, toggleFavourite } from '/src/model/radio/saved'
import { playStation, stationMenu } from '/src/model/radio/playback'
import { logoURL, playsHls } from '/src/model/radio/station'
import { warmStation } from '/src/model/radio/api'
import { countryName, initials, stationHue, stationLine } from '/src/model/radio/catalog'
import { openContextMenu } from '/src/model/contextMenu'
import { haptic } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'

const props = defineProps({
  stations: { type: Array, required: true },
  // Where they are played from, as Now Playing names it.
  from: { type: Object, default: null },
  // The town near-you is around, for a station listed only for it.
  town: { type: String, default: '' },
  // Whether to name each station's country (a list from many).
  showCountry: { type: Boolean, default: false },
  // There are more to ask for at the end (emits 'more' when it is reached).
  more: { type: Boolean, default: false },
  loadingMore: { type: Boolean, default: false },
})
const emit = defineEmits(['more'])

const { t, locale } = useI18n()
const player = usePlayer()
const broken = reactive({})
const shown = reactive({})
const small = reactive({})
// About a phone's screen of rows: their pictures are asked for at once.
const FIRST_SCREEN = 12

function arrived(e, s) {
  const img = e.target
  // An icon made for a browser tab (16 to 64 dots) is shown whole, in the
  // middle, rather than stretched blurry over the tile.
  if (img && img.naturalWidth && img.naturalWidth < 96) small[s.uuid] = true
  shown[s.uuid] = true
}

function isFavourite(uuid) {
  void favourites.value
  return favNow(uuid)
}
function isCurrent(s) {
  const cur = player.currentTrack.value
  return !!cur && cur.type === 'radio' && cur.station.uuid === s.uuid
}
function lineOf(s) {
  return stationLine(s, {
    under: t('radio.underKm'),
    inTown: props.town ? t('radio.inTown', { place: props.town }) : '',
    country: props.showCountry ? countryName(s.countrycode, locale.value) : '',
  })
}
function play(i) {
  haptic('tap')
  playStation(props.stations, i, props.from)
}
// A station about to be played is started ahead (model/radio/api.js): as a
// finger lands on it, or when the pointer rests on it a moment.
function warm(s) {
  if (!isCurrent(s)) warmStation(s, playsHls())
}
let resting = 0
function rest(e, s) {
  clearTimeout(resting)
  if (e.pointerType === 'mouse') resting = setTimeout(() => warm(s), 250)
}
function unrest() {
  clearTimeout(resting)
}
function fav(s) {
  haptic('tap')
  toggleFavourite(s)
}
function onMenu(e, s) {
  openContextMenu(e, stationMenu(s, { cover: logoURL(s), sub: lineOf(s) }))
}

// The end of the list in sight: the next ones.
const end = ref(null)
let seen = null
watch(
  end,
  (el) => {
    if (seen) seen.disconnect()
    seen = null
    if (!el || typeof IntersectionObserver !== 'function') return
    seen = new IntersectionObserver((entries) => {
      if (entries.some((x) => x.isIntersecting) && !props.loadingMore) emit('more')
    }, { rootMargin: '600px 0px' })
    seen.observe(el)
  },
  { flush: 'post' }
)
onBeforeUnmount(() => seen && seen.disconnect())
</script>

<style scoped>
.sl {
  display: flex;
  flex-direction: column;
}
.sl-row {
  display: flex;
  align-items: center;
  gap: 4px;
  min-height: 68px;
  border-radius: 16px;
  transition: background-color 0.15s ease;
}
.sl-row:hover {
  background: rgb(var(--c-tint) / 0.05);
}
.sl-main {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 14px;
  min-width: 0;
  min-height: 64px;
  padding: 6px 8px;
  border-radius: 16px;
  text-align: start;
  -webkit-tap-highlight-color: transparent;
}
.sl-main:active {
  background: rgb(var(--c-tint) / 0.08);
}
.sl-logo {
  position: relative;
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 52px;
  height: 52px;
  overflow: hidden;
  border-radius: 14px;
  background: linear-gradient(135deg, hsl(var(--hue) 55% 38%), hsl(calc(var(--hue) + 40) 60% 56%));
  box-shadow: inset 0 0 0 1px rgb(var(--c-fg) / 0.06);
}
/* No white behind a picture: one that is mostly see-through (a tab icon)
   showed as a white square. It lies on the station's own colour instead,
   and comes in over the initials as it arrives. */
.sl-logo img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0;
  transition: opacity 0.18s ease;
}
.sl-logo img.is-in {
  opacity: 1;
}
.sl-logo img.is-small {
  padding: 7px;
  object-fit: contain;
}
.sl-initials {
  font-size: 18px;
  font-weight: 750;
  color: #fff;
}
.sl-now {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: rgb(0 0 0 / 0.45);
}
.sl-bars {
  display: flex;
  align-items: flex-end;
  gap: 3px;
  height: 16px;
}
.sl-bars i {
  width: 3px;
  height: 100%;
  border-radius: 2px;
  background: #fff;
  animation: sl-bar 0.9s ease-in-out infinite;
  transform-origin: bottom;
}
.sl-bars i:nth-child(2) {
  animation-delay: -0.3s;
}
.sl-bars i:nth-child(3) {
  animation-delay: -0.6s;
}
@keyframes sl-bar {
  0%,
  100% {
    transform: scaleY(0.35);
  }
  50% {
    transform: scaleY(1);
  }
}
.sl-words {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.sl-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 15px;
  font-weight: 650;
  color: rgb(var(--c-fg));
}
.is-current .sl-name {
  color: rgb(var(--c-accent));
}
.sl-sub {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.62);
}
.sl-heart {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 48px;
  height: 48px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.55);
}
.sl-heart:hover {
  color: rgb(var(--c-fg));
}
.sl-heart.is-on {
  color: rgb(var(--c-accent));
}
.sl-end {
  display: grid;
  place-items: center;
  min-height: 56px;
}
@media (prefers-reduced-motion: reduce) {
  .sl-bars i {
    animation: none;
  }
}
</style>
