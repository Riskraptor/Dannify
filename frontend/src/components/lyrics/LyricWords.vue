<template>
  <!-- The line playing, word by word: what has been sung is lit, the word
       being sung fills in as it goes, and what is still to come waits a
       shade dimmer. Only this one line is drawn this way. -->
  <span class="lyric-words" :class="{ 'is-estimate': !exact, 'is-paused': !playing }"
    ><span
      v-for="(w, i) in words"
      :key="i"
      class="w"
      :class="[i < at ? 'w-sung' : i === at ? 'w-singing' : 'w-ahead', { 'is-held': i === at && w.dur >= HELD }]"
      :style="i === at ? { '--wd': `${w.dur}s`, '--wdelay': `${delay}s` } : null"
      >{{ w.text }}</span
    ></span
  >
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { usePlayer } from '/src/model/player'
import { lyricsElsewhere } from '/src/model/player/state'
import { lineWords, wordAt } from '/src/model/lyrics/words'

const props = defineProps({
  line: { type: Object, required: true },
  // When the next line starts, or null for the last one.
  next: { type: Number, default: null },
})

const player = usePlayer()

const timing = computed(() => lineWords(props.line, props.next))
const words = computed(() => timing.value.words)
const exact = computed(() => timing.value.exact)

// A word held this long (s) rises a little while it is sung.
const HELD = 0.75

// A touch early, as the lines are: a word lights as the voice reaches it.
// The frame clock is the finer one; the song's own clock keeps the words
// going when frames stall (a covered window).
const LEAD = 0.08
// Another device's song, controlled from here: where it is there.
const now = () =>
  (lyricsElsewhere.value
    ? lyricsElsewhere.value.at
    : Math.max(player.frameTime.value, player.currentTime.value) - (player.heardDelay ? player.heardDelay.value : 0)) -
  player.lyricsOffset.value +
  LEAD
const playing = computed(() => (lyricsElsewhere.value ? lyricsElsewhere.value.playing : player.isPlaying.value))
// Read every frame, but it only changes when a new word starts.
const at = computed(() => wordAt(words.value, now()))

// Where the word's sweep starts: part way in when the song was joined (or
// sought to) in the middle of it.
const delay = ref(0)
watch(
  at,
  (i) => {
    const w = words.value[i]
    const into = w ? Math.min(w.dur, Math.max(0, now() - w.time)) : 0
    delay.value = -Math.round(into * 1000) / 1000
  },
  { immediate: true }
)
</script>

<style scoped>
/* What is still to come stays readable, a shade back. */
.w-ahead {
  color: rgb(var(--c-fg) / 0.6);
}
.w-sung {
  color: rgb(var(--c-fg));
}
/* The sweep: a soft-edged band of light behind the letters, slid across in
   the word's own time by the compositor, so nothing is redrawn frame by
   frame. Linear: eased, it looked off the singing. */
.w-singing {
  color: transparent;
  background-image: linear-gradient(90deg, rgb(var(--c-fg)) 42%, rgb(var(--c-fg) / 0.6) 58%);
  background-size: 225% 100%;
  background-position: 100% 0;
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-box-decoration-break: clone;
  box-decoration-break: clone;
  animation: word-fill var(--wd, 0.3s) linear var(--wdelay, 0s) both;
}
/* Guessed timings get a softer edge, so being a little off does not show. */
.is-estimate .w-singing {
  background-image: linear-gradient(90deg, rgb(var(--c-fg)) 30%, rgb(var(--c-fg) / 0.6) 70%);
}
/* A long note is not lifted: a word that rose and grew off the line's
   baseline read as a broken line. */
.is-paused .w-singing {
  animation-play-state: paused;
}
@keyframes word-fill {
  to {
    background-position: 0 0;
  }
}
/* Karaoke: a sharp edge, and the words sung glow. */
:global(.style-karaoke .w-singing) {
  background-image: linear-gradient(90deg, rgb(var(--c-fg)) 49%, rgb(var(--c-fg) / 0.55) 51%);
}
:global(.style-karaoke .w-sung) {
  text-shadow: 0 0 18px rgb(var(--c-fg) / 0.6);
}
/* Bounce: each word hops as it starts. */
:global(.style-bounce .w-singing) {
  display: inline-block;
  animation:
    word-fill var(--wd, 0.3s) linear var(--wdelay, 0s) both,
    word-hop 0.5s cubic-bezier(0.3, 1.5, 0.5, 1) both;
}
@keyframes word-hop {
  40% {
    transform: translateY(-6px);
  }
  to {
    transform: none;
  }
}
/* Reveal: the words still to come are barely there, and appear as sung. */
:global(.style-reveal .w-ahead) {
  color: rgb(var(--c-fg) / 0.12);
}
:global(.style-reveal .w-singing) {
  background-image: linear-gradient(90deg, rgb(var(--c-fg)) 45%, rgb(var(--c-fg) / 0.12) 55%);
}
@media (prefers-reduced-motion: reduce) {
  .w-singing {
    animation: none;
    background: none;
    color: rgb(var(--c-fg));
  }
}
</style>
