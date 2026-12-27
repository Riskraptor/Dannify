<template>
  <div
    class="lyrics-lines"
    :class="[`style-${lyricsStyle}`, { 'is-large': large, 'is-aligning': ui.lyricsSyncOpen.value, 'is-reading': follow.suspended.value }]"
  >
    <div
      ref="scroll"
      class="synced-scroll"
      @scroll.passive="follow.hold"
      @wheel.passive="follow.hold"
    >
      <div class="spacer-top" aria-hidden="true" />
      <!-- One tab stop for the whole song: the arrow keys walk the lines,
           Enter plays from the one with the focus. A tab stop per line made
           the rest of the window a few hundred presses away. -->
      <ol
        class="lines"
        :aria-label="t('lyrics.linesLabel')"
        @keydown="onKey"
        @focusout="onFocusOut"
      >
        <!-- Before the first words, a long intro breathes. -->
        <li v-if="intro" class="lyric-line lyric-break lyric-intro" :class="{ active: active < 0 }" aria-hidden="true">
          <LyricBreak :from="0" :to="intro" :on="active < 0" />
        </li>
        <li
          v-for="(line, idx) in lines"
          :key="idx"
          :ref="(el) => follow.setLineEl(el, idx)"
          class="lyric-line"
          :class="{ active: idx === active, past: idx < active, 'has-words': idx === active && byWord, 'lyric-break': !!breaks[idx] }"
          :style="{ '--d': Math.min(6, Math.abs(idx - active)) }"
          :tabindex="idx === tabStop ? 0 : -1"
          :aria-current="idx === active ? 'true' : undefined"
          dir="auto"
          @click="onLine(idx)"
          @focus="focused = idx"
        >
          <span class="lyric-stamp" aria-hidden="true">{{ formatShort(line.time) }}</span>
          <LyricBreak v-if="breaks[idx]" :from="line.time" :to="breaks[idx]" :on="idx === active" />
          <span v-else-if="idx === active && byWord" class="lyric-text">
            <LyricWords :line="line" :next="nextTime" />
          </span>
          <span v-else class="lyric-text">{{ line.text || '♪' }}</span>
          <!-- The line in Latin letters, when it is written in another
               script (model/lyrics/roman.js). -->
          <span v-if="!breaks[idx] && romanOf.get(line.text)" class="lyric-roman">{{ romanOf.get(line.text) }}</span>
        </li>
      </ol>
      <p v-if="credit" class="lyrics-credit">{{ credit }}</p>
      <div class="spacer-bottom" aria-hidden="true" />
    </div>

    <!-- Back to the line playing, while the user reads elsewhere. It goes on
         its own once following resumes; the hairline shows when. -->
    <transition name="jump">
      <button v-if="follow.suspended.value" class="lyrics-jump press" @click="follow.jumpToCurrent">
        <Icon icon="ph:crosshair-simple" class="h-3.5 w-3.5" />
        {{ t('lyrics.jump') }}
        <span :key="follow.suspendTick.value" class="jump-countdown" />
      </button>
    </transition>
  </div>
</template>

<script setup>
import { ref, shallowRef, computed, nextTick } from 'vue'
import { Icon } from '@iconify/vue'
import { usePlayer } from '/src/model/player'
import { useI18n } from '/src/i18n'
import { formatShort } from '/src/model/lyrics/lrc'
import { useLyricsFollow } from '/src/model/lyrics/useLyricsFollow'
import LyricWords from '/src/components/lyrics/LyricWords.vue'
import LyricBreak from '/src/components/lyrics/LyricBreak.vue'
import { lyricsStyle } from '/src/model/lyrics/style'
import { lyricsElsewhere } from '/src/model/player/state'
import { useUi } from '/src/model/ui'
import { useLyricsTools, lyricsCredit } from '/src/model/lyrics/useLyricsTools'

const props = defineProps({ large: { type: Boolean, default: false } })

const { t } = useI18n()
const player = usePlayer()

const ui = useUi()
const tools = useLyricsTools()
// The romanised lines (model/lyrics/roman.js), brought in after the words:
// they are a second line, and not part of every start.
const roman = shallowRef(null)
import('/src/model/lyrics/roman').then((m) => (roman.value = m.useRoman()))
const NONE = new Map()
const romanOf = computed(() => (roman.value ? roman.value.romanOf.value : NONE))

// A line clicked plays from it; while the timing card is open, it is the line
// being heard, and the words line up to it instead.
function onLine(idx) {
  if (ui.lyricsSyncOpen.value) tools.alignTo(idx)
  else player.seekToLyric(idx)
}

const scroll = ref(null)
const lines = computed(() => player.lyricsLines.value)
// Who the words are from, as music apps say under them: the licensed
// lyrics YouTube Music shows, LRCLIB's uploads, or the ones picked by hand.
const credit = computed(() => lyricsCredit(player.lyricsSource.value, t))
const active = computed(() => player.activeLyricIndex.value)
// The line keyboard focus is on, or -1: then Tab lands on the line playing.
const focused = ref(-1)
const tabStop = computed(() => (focused.value >= 0 ? focused.value : Math.max(0, active.value)))

// The song's time as the lines are timed (the frame clock, less the delay
// before the sound is heard and the song's own offset).
const songNow = () =>
  (lyricsElsewhere.value
    ? lyricsElsewhere.value.at
    : Math.max(player.frameTime.value, player.currentTime.value) - (player.heardDelay ? player.heardDelay.value : 0)) -
  player.lyricsOffset.value
const follow = useLyricsFollow({
  container: scroll,
  active,
  lines,
  now: songNow,
  playing: () => (lyricsElsewhere.value ? lyricsElsewhere.value.playing : player.isPlaying.value),
  // A big view (Now Playing) keeps the line sung high, with what is coming
  // below it; a narrow side panel keeps it in the middle.
  anchor: props.large ? 0.22 : 0.5,
})

// A long pause between lines (five seconds or more where the words have
// none) breathes instead of showing a note; so does an intro longer than
// two and a half seconds. Each holds when the next words begin.
const BREAK_MIN = 5
const INTRO_MIN = 2.5
const breaks = computed(() => {
  const out = {}
  const list = lines.value || []
  list.forEach((line, i) => {
    const next = list[i + 1]
    const empty = !line.text || !line.text.replace(/[♪♫\s]/g, '')
    if (empty && next && next.time - line.time >= BREAK_MIN) out[i] = next.time
  })
  return out
})
const intro = computed(() => {
  const first = (lines.value || [])[0]
  return first && first.time > INTRO_MIN ? first.time : 0
})

// Word by word on the line playing, when it has words to sing (a '♪' line
// has none) and the setting is on.
const byWord = computed(() => {
  const line = lines.value[active.value]
  return player.wordByWord.value && !!(line && line.text)
})
const nextTime = computed(() => {
  const line = lines.value[active.value + 1]
  return line ? line.time : null
})

function focusLine(idx) {
  const to = Math.max(0, Math.min(lines.value.length - 1, idx))
  focused.value = to
  follow.hold()
  nextTick(() => {
    const box = scroll.value
    const el = box?.querySelectorAll('.lyric-line:not(.lyric-intro)')[to]
    if (!el) return
    el.focus({ preventScroll: true })
    // Into view inside the lyrics only, clear of the faded edges. The
    // browser's own scrollIntoView also moves every clipped pane around it.
    const pad = box.clientHeight * 0.2
    const top = el.offsetTop
    const bottom = top + el.offsetHeight
    if (top < box.scrollTop + pad) box.scrollTo({ top: top - pad })
    else if (bottom > box.scrollTop + box.clientHeight - pad) box.scrollTo({ top: bottom - box.clientHeight + pad })
  })
}

function onKey(e) {
  if (e.altKey || e.ctrlKey || e.metaKey) return
  const at = focused.value >= 0 ? focused.value : Math.max(0, active.value)
  const moves = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: lines.value.length - 1, PageDown: at + 5, PageUp: at - 5 }
  if (e.key in moves) {
    e.preventDefault()
    focusLine(moves[e.key])
  } else if (e.key === 'Enter') {
    e.preventDefault()
    player.seekToLyric(at)
  }
}

function onFocusOut(e) {
  if (!e.currentTarget.contains(e.relatedTarget)) focused.value = -1
}
</script>

<style scoped>
/* Timing open: every line is "this is the one I hear", and looks it. */
.is-aligning .lyric-line {
  cursor: crosshair;
}
.is-aligning .lyric-line:hover {
  border-radius: 10px;
  background: rgb(var(--lx, var(--c-accent)) / 0.1);
  color: rgb(var(--c-fg));
}
.lyrics-lines {
  position: relative;
  height: 100%;
}
.synced-scroll {
  position: relative;
  height: 100%;
  overflow-y: auto;
  /* Never sideways: the line being sung is drawn a touch larger, and each
     line's hover reaches past the text, and together they let the pane be
     dragged left and right. The padding keeps both inside it. */
  overflow-x: hidden;
  scrollbar-width: none;
  padding: 0 0.75rem 0 0.6rem;
  /* WebView2 keeps the scroll anchored to a growing element otherwise, which
     fights our own scrollTo during playback. */
  overflow-anchor: none;
  -webkit-mask-image: linear-gradient(to bottom, transparent 0, #000 14%, #000 86%, transparent 100%);
  mask-image: linear-gradient(to bottom, transparent 0, #000 14%, #000 86%, transparent 100%);
}
/* A big view: the words reach nearly to its top, and fade out lower down. */
.is-large .synced-scroll {
  -webkit-mask-image: linear-gradient(to bottom, transparent 0, #000 18px, #000 calc(100% - 96px), transparent 100%);
  mask-image: linear-gradient(to bottom, transparent 0, #000 18px, #000 calc(100% - 96px), transparent 100%);
}
.synced-scroll::-webkit-scrollbar {
  display: none;
}
.spacer-top {
  height: 38%;
}
.spacer-bottom {
  height: 48%;
}
.is-large .spacer-top {
  height: 20%;
}
.is-large .spacer-bottom {
  height: 60%;
}
.lines {
  margin: 0;
  padding: 0;
  list-style: none;
}

/* Depth of field. Every line carries how far it is from the one playing
   (--d), and that turns into blur, dimming and scale, so attention falls on
   the current line the way it does on a stage. Four steps is as far as it
   goes; past that the lines are only a texture. */
.lyric-line {
  --d: 4;
  position: relative;
  font-family: var(--font-display, theme('fontFamily.display'));
  font-size: 1.4rem;
  line-height: 1.34;
  font-weight: 700;
  letter-spacing: -0.01em;
  text-align: start;
  padding: 0.3rem 0.55rem;
  margin: 0 -0.55rem;
  border-radius: 10px;
  color: rgb(var(--c-fg) / 0.72);
  cursor: pointer;
  transform-origin: left center;
  overflow-wrap: anywhere;
  opacity: calc(1 - var(--d) * 0.08);
  filter: blur(calc(var(--d) * 0.5px));
  transform: scale(calc(1 - var(--d) * 0.008));
  transition:
    color 0.32s ease,
    opacity 0.32s var(--ease-out),
    filter 0.32s var(--ease-out),
    font-size 0.32s var(--ease-out),
    transform 0.32s var(--ease-out);
}
.lyric-line:dir(rtl) {
  transform-origin: right center;
}
/* Lines already sung recede further than lines still to come. */
.lyric-line.past {
  color: rgb(var(--c-fg) / 0.62);
  opacity: calc(0.95 - var(--d) * 0.04);
}
.lyric-line:hover,
.lyric-line:focus-visible {
  color: rgb(var(--c-fg) / 0.85);
  background: rgb(var(--c-tint) / 0.06);
  filter: none;
  opacity: 1;
}
.lyric-line:focus-visible {
  outline-offset: -2px;
}
/* A time gutter on hover, so a line can be used as a cue point. Only where
   there is room for it: the side panel is narrow. */
.is-large .synced-scroll {
  padding-left: 3.4rem;
}
.lyrics-credit {
  padding: 28px 4px 0;
  font-size: 12px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.6);
}
.is-large .lyrics-credit {
  font-size: 13px;
}
.lyric-stamp {
  display: none;
}
.is-large .lyric-stamp {
  display: block;
  position: absolute;
  left: -2.6rem;
  top: 50%;
  transform: translateY(-50%);
  font-family: var(--font-body, theme('fontFamily.sans'));
  font-size: 11px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.4);
  opacity: 0;
  transition: opacity 0.15s ease;
}
.is-large .lyric-line:hover .lyric-stamp,
.is-large .lyric-line:focus-visible .lyric-stamp {
  opacity: 1;
}

/* The line playing. Word by word (LyricWords.vue) it fills in as it is
   sung; with that turned off the whole line lights up as it starts. */
.lyric-line.active {
  color: rgb(var(--c-fg));
  font-size: 1.62rem;
  opacity: 1;
  filter: none;
  transform: scale(1.01);
  text-shadow: 0 0 30px rgb(var(--lx, var(--c-accent)) / 0.22);
}
/* Word by word, the glow follows the words already sung instead. */
.lyrics-lines .lyric-line.active.has-words {
  text-shadow: none;
}
/* A soft pool of light behind the line playing: barely there, but it is
   what makes it findable at a glance in a wall of text. It fades to nothing
   before every edge: brightest at an edge, the side panel cut it off there
   and it showed as a box. */
.lyric-line.active::before {
  content: '';
  position: absolute;
  inset: -0.6rem -0.4rem;
  z-index: -1;
  background: radial-gradient(closest-side, rgb(var(--lx, var(--c-accent)) / 0.16), rgb(var(--lx, var(--c-accent)) / 0.05) 60%, transparent);
  animation: lyric-glow 0.5s var(--ease-out) both;
  pointer-events: none;
}
/* Not behind a pause's dots (the pool sat to the right of them, over
   nothing), and not on a light page, where a soft glow reads as a smudge. */
.lyric-line.lyric-break::before,
:global([data-mode='light'] .lyric-line.active::before) {
  display: none;
}
.lyric-line.active .lyric-text {
  animation: lyric-land 0.42s var(--ease-out) both;
}
/* The line in Latin letters: smaller, lighter, in the body face, a step
   behind its line, and as sharp or soft as the line it belongs to. */
.lyric-roman {
  display: block;
  margin-top: 0.12em;
  font-family: var(--font-body, theme('fontFamily.sans'));
  font-size: 0.56em;
  font-weight: 600;
  line-height: 1.3;
  letter-spacing: 0;
  opacity: 0.7;
}
.lyric-line.active .lyric-roman {
  opacity: 0.82;
}
@keyframes lyric-glow {
  from {
    opacity: 0;
  }
}
@keyframes lyric-land {
  from {
    opacity: 0.45;
    transform: translateY(2px);
  }
}

.is-large .lyric-line {
  font-size: clamp(1.6rem, 2.4vw, 2.3rem);
  line-height: 1.26;
  padding: 0.45rem 0.7rem;
  margin: 0 -0.7rem;
}
.is-large .lyric-line.active {
  font-size: clamp(1.9rem, 2.9vw, 2.75rem);
  text-shadow: 0 0 44px rgb(var(--lx, var(--c-accent)) / 0.28);
}
@media (max-width: 640px) {
  .lyric-line {
    font-size: 1.2rem;
  }
}
@media (prefers-reduced-motion: reduce) {
  .lyric-line {
    transition: none;
    filter: none;
    transform: none;
  }
  .lyric-line.active {
    transform: none;
  }
  .lyric-line.active::before,
  .lyric-line.active .lyric-text {
    animation: none;
  }
}

.lyrics-jump {
  position: absolute;
  bottom: 0.75rem;
  left: 50%;
  transform: translateX(-50%);
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.35rem 0.85rem;
  border-radius: 9999px;
  /* Dark glass in every theme, like the toasts: it floats over cover art
     too, and takes a little of its colour. */
  border: 1px solid rgb(255 255 255 / 0.14);
  background: rgb(18 18 22 / 0.66);
  -webkit-backdrop-filter: blur(18px) saturate(1.4);
  backdrop-filter: blur(18px) saturate(1.4);
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  box-shadow: var(--shadow-pop);
  overflow: hidden;
  z-index: 6;
}
:global(html[data-glass='off'] .lyrics-jump),
:global(html[data-ram='low'] .lyrics-jump) {
  background: rgb(28 28 32 / 0.97);
}
/* By finger: a pill a thumb finds. */
:global(html.is-touch .lyrics-jump) {
  gap: 0.45rem;
  padding: 0.65rem 1.1rem;
  font-size: 13px;
}
/* A hairline that drains as the countdown runs, so the pill explains
   itself instead of vanishing without warning. */
.jump-countdown {
  position: absolute;
  left: 0;
  bottom: 0;
  height: 2px;
  width: 100%;
  background: rgb(255 255 255 / 0.7);
  transform-origin: left center;
  animation: jump-drain 3s linear forwards;
}
@keyframes jump-drain {
  to {
    transform: scaleX(0);
  }
}
.jump-enter-active,
.jump-leave-active {
  transition:
    opacity 0.2s ease,
    transform 0.2s ease;
}
.jump-enter-from,
.jump-leave-to {
  opacity: 0;
  transform: translate(-50%, 10px);
}

/* --- A phone ---------------------------------------------------------------------
   Read at arm's length on a phone: big heavy type, set left, the line sung at
   full size and light, and every other line further back the further it is
   (--d, up to six). The look (model/lyrics/style.js) decides how far back:
   size, shade and blur. The blur is set once as the line changes, never
   animated (animating it stutters), and it goes while the user scrolls. */
html.is-touch .lyric-line,
html.is-compact .lyric-line {
  --fade: max(0.18, calc(0.8 - var(--d) * 0.06));
  --shrink: 0.97;
  --soft: 1.8px;
  opacity: var(--fade);
  filter: none;
  transform: scale(var(--shrink));
  color: rgb(var(--c-fg) / 0.5);
  transition:
    color 0.42s var(--lyric-ease),
    opacity 0.42s var(--lyric-ease),
    transform 0.42s var(--lyric-ease);
}
.lyrics-lines {
  --lyric-ease: cubic-bezier(0.33, 0, 0.1, 1);
}
html.is-touch .lyric-line.past,
html.is-compact .lyric-line.past {
  opacity: max(0.18, calc(var(--fade) - 0.1));
}
html.is-touch .lyric-line:hover {
  background: none;
}
html.is-touch .lyric-line.active,
html.is-compact .lyric-line.active {
  opacity: 1;
  transform: none;
  color: rgb(var(--c-fg));
  text-shadow: none;
}
html.is-compact .is-large .synced-scroll {
  padding-left: 0.6rem;
}
html.is-compact .is-large .lyric-stamp {
  display: none;
}
html.is-compact .lyric-line,
html.is-compact .lyric-line.active {
  font-size: 1.45rem;
}
html.is-compact .is-large .lyric-line,
html.is-compact .is-large .lyric-line.active,
html.is-touch .is-large .lyric-line,
html.is-touch .is-large .lyric-line.active {
  font-size: 2.1rem;
  font-weight: 800;
  line-height: 1.2;
  letter-spacing: -0.018em;
  padding-block: 10px;
}
html.is-touch .lyric-line.active::before,
html.is-compact .lyric-line.active::before {
  display: none;
}
/* A phone draws no blur at all: blurring every line again at each line
   change was what made the lyrics stutter (the GPU missed its frames), and
   it smeared the words to come. Depth is fade and size instead. */
/* Fluid: further lines fade a little faster. */
html.is-touch .style-fluid .lyric-line:not(.active),
html.is-compact .style-fluid .lyric-line:not(.active),
html.is-touch .style-bounce .lyric-line:not(.active),
html.is-compact .style-bounce .lyric-line:not(.active) {
  --fade: max(0.16, calc(0.62 - var(--d) * 0.08));
}
/* Focus: much smaller and further back. */
html.is-touch .style-focus .lyric-line:not(.active),
html.is-compact .style-focus .lyric-line:not(.active) {
  --fade: max(0.14, calc(0.5 - var(--d) * 0.08));
  transform: scale(0.84);
}
/* Karaoke and minimal: every line its own size and sharp. */
html.is-touch .style-karaoke .lyric-line,
html.is-compact .style-karaoke .lyric-line,
html.is-touch .style-minimal .lyric-line,
html.is-compact .style-minimal .lyric-line,
html.is-touch .style-reveal .lyric-line,
html.is-compact .style-reveal .lyric-line {
  transform: none;
}
html.is-touch .style-karaoke .lyric-line:not(.active),
html.is-compact .style-karaoke .lyric-line:not(.active) {
  opacity: 0.55;
}
html.is-touch .style-minimal .lyric-line:not(.active),
html.is-compact .style-minimal .lyric-line:not(.active) {
  opacity: 0.6;
  transition-duration: 0.2s;
}
html.is-touch .style-reveal .lyric-line:not(.active),
html.is-compact .style-reveal .lyric-line:not(.active) {
  --fade: max(0.12, calc(0.45 - var(--d) * 0.08));
}
/* The looks with a mouse too (the rules above are a finger's): the depth of
   field drawn by distance is fluid's and bounce's; karaoke and minimal keep
   every line sharp and its own size, focus pushes the others further back,
   and reveal keeps them sharp-edged but soft. */
.style-karaoke .lyric-line:not(.active):not(:hover),
.style-minimal .lyric-line:not(.active):not(:hover) {
  filter: none;
  transform: none;
}
.style-karaoke .lyric-line:not(.active):not(:hover) {
  opacity: 0.55;
}
.style-minimal .lyric-line:not(.active):not(:hover) {
  opacity: 0.6;
}
.style-focus .lyric-line:not(.active):not(:hover) {
  opacity: calc(0.85 - var(--d) * 0.1);
  filter: blur(calc(var(--d) * 0.9px));
  transform: scale(0.92);
}
.style-reveal .lyric-line:not(.active):not(:hover) {
  transform: none;
  filter: blur(calc(var(--d) * 0.6px));
}
/* Karaoke: what is sung glows. */
.style-karaoke .lyric-line.active {
  text-shadow: 0 0 24px rgb(var(--c-fg) / 0.55);
}
/* Reading on one's own: everything sharp, nothing smaller. */
.is-reading .lyric-line {
  filter: none !important;
}
/* Nor do the mouse's rules below bring blur back on a finger's screen. */
html.is-touch .lyric-line,
html.is-compact .lyric-line {
  filter: none !important;
}
/* Phones with little memory: no blur at all. */
html[data-ram='low'] .lyric-line {
  filter: none !important;
}
/* A pause: three dots, not a line of words. */
.lyric-break {
  cursor: default;
}
</style>
