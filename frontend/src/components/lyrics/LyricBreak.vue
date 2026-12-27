<template>
  <!-- A pause in the words: three dots that breathe, each lighting over its
       third of the pause, so the eye can see when the singing comes back. -->
  <span class="lyric-dots" :class="{ 'is-on': on, 'is-paused': !playing }" :style="{ '--len': `${len}s`, '--into': `${-into}s` }">
    <i /><i /><i />
  </span>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { usePlayer } from '/src/model/player'
import { lyricsElsewhere } from '/src/model/player/state'

const props = defineProps({
  // When the pause starts and when the words come back (the song's seconds).
  from: { type: Number, required: true },
  to: { type: Number, required: true },
  // The pause is now.
  on: { type: Boolean, default: false },
})

const player = usePlayer()
const playing = computed(() => (lyricsElsewhere.value ? lyricsElsewhere.value.playing : player.isPlaying.value))
const len = computed(() => Math.max(0.5, props.to - props.from))
// Joined part way through the pause: the dots start where it has got to.
const into = ref(0)
watch(
  () => props.on,
  (on) => {
    if (!on) return
    const now = lyricsElsewhere.value ? lyricsElsewhere.value.at : player.currentTime.value
    into.value = Math.max(0, Math.min(len.value, now - props.from))
  },
  { immediate: true }
)
</script>

<style scoped>
.lyric-dots {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  height: 1.2em;
  vertical-align: middle;
}
.lyric-dots i {
  width: 14px;
  height: 14px;
  border-radius: 999px;
  background: rgb(var(--c-fg) / 0.3);
}
/* The pause now: each dot fills in its third, and all three breathe. */
.lyric-dots.is-on {
  animation: dots-breathe 1.2s ease-in-out infinite alternate;
}
.lyric-dots.is-on i {
  animation: dot-fill calc(var(--len) / 3) linear both;
}
.lyric-dots.is-on i:nth-child(1) {
  animation-delay: var(--into);
}
.lyric-dots.is-on i:nth-child(2) {
  animation-delay: calc(var(--into) + var(--len) / 3);
}
.lyric-dots.is-on i:nth-child(3) {
  animation-delay: calc(var(--into) + var(--len) * 2 / 3);
}
.lyric-dots.is-paused,
.lyric-dots.is-paused i {
  animation-play-state: paused;
}
@keyframes dots-breathe {
  from {
    transform: scale(0.92);
  }
  to {
    transform: scale(1.08);
  }
}
@keyframes dot-fill {
  to {
    background: rgb(var(--c-fg));
  }
}
@media (prefers-reduced-motion: reduce) {
  .lyric-dots.is-on {
    animation: none;
  }
}
</style>
