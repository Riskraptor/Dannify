<template>
  <!-- Compact bar that sticks to the top once the hero scrolls away -->
  <div class="hero-sticky" :class="{ 'is-shown': compact }" aria-hidden="true">
    <div class="hero-sticky-bar">
      <div v-if="cover" class="hero-sticky-bg" :style="{ backgroundImage: `url('${cover}')` }" />
      <button
        v-if="playable"
        class="play-fab relative h-9 w-9"
        tabindex="-1"
        :title="t('actions.play')"
        :aria-label="t('actions.play')"
        @click="$emit('play')"
      >
        <Icon :icon="playing ? 'ph:pause-fill' : 'ph:play-fill'" class="h-4 w-4" />
      </button>
      <span class="relative truncate text-[17px] font-bold">{{ title }}</span>
    </div>
  </div>

  <section class="hero" :class="{ 'is-round': round && !bleeding, 'is-bleed': bleeding }">
    <div v-if="cover" class="hero-bg" :style="{ backgroundImage: `url('${cover}')` }" aria-hidden="true" />
    <div class="hero-fade" aria-hidden="true" />
    <div class="hero-inner view-pad">
      <div class="hero-cover">
        <slot name="cover">
          <CoverImage
            :src="cover"
            :fallback="coverFallback"
            :kind="kind"
            :round="round && !bleeding"
            :radius="bleeding ? 'none' : 'md'"
            :size="bleeding ? 540 : 0"
            class="h-full w-full"
            eager
          />
        </slot>
      </div>
      <div class="min-w-0 flex-1">
        <p class="hero-label">{{ label }}</p>
        <h1 ref="heading" class="hero-title" :class="titleSize" :title="title">{{ title }}</h1>
        <div class="hero-meta"><slot name="meta" /></div>
        <div v-if="$slots.sub" class="hero-sub"><slot name="sub" /></div>
      </div>
    </div>
  </section>

  <div ref="actions" class="hero-actions view-pad">
    <slot name="actions" />
  </div>

  <!-- A phone: once the page's own play button has scrolled away, one rides
       the foot of the top bar, at the right, as Spotify has it. -->
  <Teleport to="body">
    <Transition name="hero-float">
      <button
        v-if="floatPlay"
        class="play-fab hero-float-play"
        :title="playing ? t('player.pause') : t('actions.play')"
        :aria-label="playing ? t('player.pause') : t('actions.play')"
        @click="$emit('play')"
      >
        <Icon :icon="playing ? 'ph:pause-fill' : 'ph:play-fill'" class="h-5 w-5" />
      </button>
    </Transition>
  </Teleport>
</template>

<script setup>
import { ref, computed, inject, watch, onMounted, onBeforeUnmount, onActivated, onDeactivated } from 'vue'
import { Icon } from '@iconify/vue'
import CoverImage from './CoverImage.vue'
import { useI18n } from '/src/i18n'
import { useUi } from '/src/model/ui'
import { pictureTone } from '/src/model/artAccent'
import { useTitleUnderBar } from '/src/model/titleUnderBar'

const props = defineProps({
  title: { type: String, required: true },
  label: { type: String, default: '' },
  cover: { type: String, default: '' },
  // Drawn instead when `cover` cannot be loaded (an artist's web photo, offline).
  coverFallback: { type: String, default: '' },
  kind: { type: String, default: 'album' },
  round: { type: Boolean, default: false },
  playable: { type: Boolean, default: true },
  playing: { type: Boolean, default: false },
  // On a phone, the picture runs the screen's width from its top edge, with
  // the name over its foot: an artist's page.
  bleed: { type: Boolean, default: false },
})
defineEmits(['play'])

const { t } = useI18n()
const ui = useUi()
const scroller = inject('viewScroller', ref(null))
const bleeding = computed(() => props.bleed && ui.isCompact.value)
const heading = ref(null)
useTitleUnderBar(heading)

// A phone's top bar names the page once this title has scrolled by, and is
// coloured like its picture.
const tone = ref('')
function sayTitle() {
  ui.pageTitle.value = props.title
  ui.pageTone.value = tone.value
  ui.pagePicture.value = bleeding.value
}
async function readTone() {
  const url = props.cover
  const found = ui.isCompact.value && url ? await pictureTone(url) : ''
  if (url !== props.cover) return // another picture came while this one was read
  tone.value = found
  sayTitle()
}
watch(() => props.title, sayTitle)
watch(bleeding, sayTitle)
watch(() => props.cover, readTone)
onMounted(() => {
  sayTitle()
  readTone()
})
onActivated(sayTitle)
const actions = ref(null)
const compact = ref(false)
// Shown while this page is: a page kept for coming back to is not.
const active = ref(true)
const floatPlay = computed(() => ui.isCompact.value && props.playable && compact.value && active.value)

const titleSize = computed(() => {
  const n = props.title.length
  if (n > 42) return 'is-sm'
  if (n > 22) return 'is-md'
  return 'is-lg'
})

let io = null
function observe() {
  disconnect()
  if (!scroller.value || !actions.value) return
  // A phone's top bar is taller by the status bar it sits under.
  const inset = ui.isCompact.value ? parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--inset-top')) || 0 : 0
  const top = 56 + inset
  io = new IntersectionObserver(
    ([entry]) => {
      compact.value = !entry.isIntersecting && entry.boundingClientRect.top < (entry.rootBounds ? entry.rootBounds.top + 4 : top + 4)
    },
    { root: scroller.value, rootMargin: `-${top}px 0px 0px 0px`, threshold: 0 }
  )
  io.observe(actions.value)
}
function disconnect() {
  if (io) io.disconnect()
  io = null
}
onMounted(observe)
onActivated(() => {
  active.value = true
  observe()
})
onDeactivated(() => {
  active.value = false
  disconnect()
})
onBeforeUnmount(disconnect)
</script>

<style scoped>
.hero-sticky {
  position: sticky;
  top: 0;
  z-index: 20;
  height: 0;
}
.hero-sticky-bar {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  display: flex;
  align-items: center;
  gap: 12px;
  height: 56px;
  padding: 0 24px;
  overflow: hidden;
  background: rgb(var(--c-raised));
  box-shadow: 0 6px 20px rgb(0 0 0 / 0.25);
  opacity: 0;
  transform: translateY(-8px);
  pointer-events: none;
  transition:
    opacity 0.18s ease,
    transform 0.2s var(--ease-out);
}
.hero-sticky-bg {
  position: absolute;
  inset: -60px;
  background-size: cover;
  background-position: center;
  filter: blur(40px) saturate(1.2) brightness(0.55);
  opacity: 0.9;
  /* A layer of its own: blurred once and then moved, instead of blurred
     again on every repaint while the page scrolls. */
  will-change: transform;
}
[data-mode='light'] .hero-sticky-bg {
  filter: blur(40px) saturate(1.1) brightness(1.1);
  opacity: 0.45;
}
.hero-sticky.is-shown .hero-sticky-bar {
  opacity: 1;
  transform: none;
  pointer-events: auto;
}
.hero {
  position: relative;
  overflow: hidden;
  padding-top: 40px;
}
.hero-bg {
  position: absolute;
  inset: -80px;
  background-size: cover;
  background-position: center;
  filter: blur(70px) saturate(1.35);
  opacity: 0.5;
  transform: scale(1.1);
  /* A layer of its own: blurred once and then moved, instead of blurred
     again on every repaint while the page scrolls. */
  will-change: transform;
}
[data-mode='light'] .hero-bg {
  opacity: 0.35;
}
.hero-fade {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    to bottom,
    rgb(var(--c-panel) / 0.15) 0%,
    rgb(var(--c-panel) / 0.55) 55%,
    rgb(var(--c-panel)) 100%
  );
}
.hero-inner {
  position: relative;
  display: flex;
  align-items: flex-end;
  gap: 24px;
  padding-bottom: 24px;
}
.hero-cover {
  flex-shrink: 0;
  width: clamp(140px, 17vw, 220px);
  height: clamp(140px, 17vw, 220px);
  border-radius: 6px;
  box-shadow: 0 12px 40px rgb(0 0 0 / 0.45);
}
/* An artist's round photo: the shadow is round too, not a square behind it. */
.hero.is-round .hero-cover {
  border-radius: 50%;
}
.hero-label {
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.85);
}
.hero-title {
  font-weight: 800;
  line-height: 1.02;
  letter-spacing: -0.03em;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  padding-bottom: 0.08em;
}
.hero-title.is-lg {
  font-size: clamp(36px, 5.4vw, 72px);
}
.hero-title.is-md {
  font-size: clamp(30px, 3.8vw, 52px);
}
.hero-title.is-sm {
  font-size: clamp(24px, 2.6vw, 36px);
}
.hero-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 6px;
  margin-top: 12px;
  font-size: 13px;
  color: rgb(var(--c-fg) / 0.75);
}
.hero-sub {
  max-width: 720px;
  margin-top: 8px;
  font-size: 12.5px;
  line-height: 1.55;
  color: rgb(var(--c-fg) / var(--fg-62));
}
.hero-actions {
  position: relative;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  padding-top: 8px;
  padding-bottom: 20px;
}
@media (max-width: 700px) {
  .hero-inner {
    flex-direction: column;
    align-items: flex-start;
  }
}

/* --- Phones ------------------------------------------------------------------ */
html.is-compact .hero-sticky {
  display: none;
}
html.is-compact .hero {
  margin-top: calc(-56px - var(--inset-top, 0px));
  padding-top: calc(56px + var(--inset-top, 0px) + 12px);
}
html.is-compact .hero-inner {
  align-items: stretch;
  gap: 18px;
  padding-bottom: 12px;
}
html.is-compact .hero-cover {
  align-self: center;
  width: min(62vw, 260px, 34vh);
  height: min(62vw, 260px, 34vh);
  box-shadow: 0 16px 44px rgb(0 0 0 / 0.5);
}
html.is-compact .hero-label {
  display: none;
}
html.is-compact .hero-title.is-lg,
html.is-compact .hero-title.is-md,
html.is-compact .hero-title.is-sm {
  font-size: 26px;
  line-height: 1.12;
  letter-spacing: -0.02em;
}
html.is-compact .hero-meta {
  margin-top: 8px;
  font-size: 13.5px;
}
html.is-compact .hero-actions {
  gap: 8px;
  padding-top: 4px;
  padding-bottom: 12px;
}

/* The picture across the screen, under the status bar and the back button,
   and the name in large letters over its foot. It fades as the page scrolls
   up over it. */
html.is-compact .hero.is-bleed {
  padding-top: 0;
}
html.is-compact .hero.is-bleed .hero-bg,
html.is-compact .hero.is-bleed .hero-fade,
html.is-compact .hero.is-bleed .hero-label {
  display: none;
}
html.is-compact .hero.is-bleed .hero-inner {
  display: grid;
  grid-template-areas: 'photo' 'meta' 'sub';
  gap: 0;
  padding: 0 0 4px;
}
html.is-compact .hero.is-bleed .hero-inner > .min-w-0 {
  display: contents;
}
html.is-compact .hero.is-bleed .hero-cover {
  position: relative;
  grid-area: photo;
  width: 100%;
  height: calc(min(74vw, 36vh) + 56px + var(--inset-top, 0px));
  overflow: hidden;
  border-radius: 0;
  box-shadow: none;
}
html.is-compact .hero.is-bleed .hero-cover :deep(img) {
  object-position: center 22%;
  animation: hero-photo-out linear both;
  animation-timeline: scroll(nearest);
  animation-range: 0 calc(min(74vw, 36vh) + 56px);
}
html.is-compact .hero.is-bleed .hero-cover::after {
  content: '';
  position: absolute;
  inset: 0;
  background:
    linear-gradient(to bottom, rgb(0 0 0 / 0.38), transparent 26%),
    linear-gradient(to top, rgb(var(--c-panel) / 0.85), rgb(0 0 0 / 0.12) 38%, transparent 60%);
  pointer-events: none;
}
html.is-compact .hero.is-bleed .hero-title {
  z-index: 1;
  grid-area: photo;
  align-self: end;
  padding: 0 16px 10px;
  color: #fff;
  text-shadow: 0 2px 18px rgb(0 0 0 / 0.35);
}
html.is-compact .hero.is-bleed .hero-title.is-lg {
  font-size: 46px;
  line-height: 1;
}
html.is-compact .hero.is-bleed .hero-title.is-md {
  font-size: 34px;
}
html.is-compact .hero.is-bleed .hero-meta {
  z-index: 1;
  grid-area: meta;
  margin-top: 0;
  padding: 10px 16px 0;
}
html.is-compact .hero.is-bleed .hero-sub {
  grid-area: sub;
  padding: 0 16px;
}
/* Just under the top bar's edge: the bar's own buttons (a download's ring,
   an update) end 8px above it, and half on the bar it sat on them. */
.hero-float-play {
  position: fixed;
  top: calc(56px + var(--inset-top, 0px) - 6px);
  right: 16px;
  z-index: 31;
  width: 52px;
  height: 52px;
  box-shadow: 0 6px 18px rgb(0 0 0 / 0.4);
}
.hero-float-enter-active,
.hero-float-leave-active {
  transition:
    opacity 0.16s ease,
    transform 0.2s var(--ease-out);
}
.hero-float-enter-from,
.hero-float-leave-to {
  opacity: 0;
  transform: scale(0.6);
}
@keyframes hero-photo-out {
  to {
    opacity: 0.3;
    transform: translateY(12%) scale(1.3);
  }
}
</style>
