<template>
  <!-- The lyrics are out: a round of applause, then the song they are for,
       its words up, after a few seconds or at once with the button. -->
  <div class="pc" role="status" aria-live="polite">
    <Particles v-if="!still" :look="CONFETTI" :count="80" contain />
    <div class="pc-body">
      <div class="pc-hands" aria-hidden="true">
        <span class="pc-ring" />
        <span class="pc-ring is-late" />
        <Icon icon="ph:hands-clapping-fill" class="pc-icon" />
      </div>
      <h2 class="pc-title">{{ t('publish.celebrate.title') }}</h2>
      <p class="pc-text" dir="auto">{{ t('publish.celebrate.text', { song }) }}</p>
      <button class="btn-accent btn-pill press pc-go" @click="emit('back')">
        <span class="pc-fill" :style="{ animationDuration: `${WAIT}ms` }" />
        <Icon icon="ph:music-notes-fill" class="h-4 w-4" />
        {{ t('publish.celebrate.back') }}
      </button>
      <button class="pc-stay press" @click="emit('stay')">{{ t('publish.celebrate.stay') }}</button>
    </div>
  </div>
</template>

<script setup>
import { computed, inject, onMounted, onBeforeUnmount } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { haptic } from '/src/desktop/bridge'
import { prefersStill } from '/src/model/occasions'
import { LYRICS_EDITOR } from '/src/model/lyrics/useLyricsSubmit'
import Particles from '/src/components/ui/Particles.vue'

const emit = defineEmits(['back', 'stay'])

// Long enough to read the thanks, short enough not to wait on it.
const WAIT = 5500
const CONFETTI = { shape: 'ribbon', motion: 'burst', palette: ['#1ed760', '#ff8fab', '#ffd166', '#7aa2ff', '#c084fc'] }

const { t } = useI18n()
const { s } = inject(LYRICS_EDITOR)
const still = prefersStill()
const song = computed(() => s.song.value.title || s.form.value.track || '')

let timer = 0
onMounted(() => {
  haptic('confirm')
  timer = setTimeout(() => emit('back'), WAIT)
})
onBeforeUnmount(() => clearTimeout(timer))
</script>

<style scoped>
.pc {
  position: absolute;
  inset: 0;
  z-index: 30;
  display: grid;
  place-items: center;
  overflow: hidden;
  padding: 24px;
  background:
    radial-gradient(circle at 50% 38%, rgb(var(--c-accent) / 0.22), transparent 55%),
    rgb(var(--c-elev));
  text-align: center;
  animation: pc-in 0.3s ease both;
}
:global(.ed-backdrop.is-phone .pc) {
  background:
    radial-gradient(circle at 50% 38%, rgb(var(--c-accent) / 0.22), transparent 55%),
    rgb(var(--c-panel));
}
.pc-body {
  position: relative;
  display: grid;
  justify-items: center;
  gap: 12px;
  max-width: 420px;
}
.pc-hands {
  position: relative;
  display: grid;
  place-items: center;
  width: 112px;
  height: 112px;
  margin-bottom: 8px;
  border-radius: 999px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
  box-shadow: 0 16px 48px rgb(var(--c-accent) / 0.35);
}
.pc-icon {
  width: 56px;
  height: 56px;
  animation: pc-clap 0.5s ease-in-out 0.2s 6 alternate;
  transform-origin: 50% 80%;
}
.pc-ring {
  position: absolute;
  inset: 0;
  border-radius: 999px;
  border: 2px solid rgb(var(--c-accent) / 0.7);
  animation: pc-ring 1.6s ease-out 0.15s 2 both;
}
.pc-ring.is-late {
  animation-delay: 0.7s;
}
.pc-title {
  font-size: 26px;
  font-weight: 800;
  letter-spacing: -0.02em;
}
.pc-text {
  font-size: 15px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / 0.75);
}
.pc-go {
  position: relative;
  overflow: hidden;
  height: 48px;
  min-width: 220px;
  margin-top: 10px;
  justify-content: center;
  font-size: 15px;
}
/* The few seconds before it goes back by itself, filling the button. */
.pc-fill {
  position: absolute;
  inset: 0;
  background: rgb(255 255 255 / 0.18);
  transform-origin: left;
  animation: pc-fill linear both;
  pointer-events: none;
}
.pc-stay {
  height: 40px;
  padding: 0 16px;
  border-radius: 999px;
  font-size: 13.5px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.65);
}
.pc-stay:hover {
  color: rgb(var(--c-fg));
}
@keyframes pc-in {
  from {
    opacity: 0;
  }
}
@keyframes pc-clap {
  from {
    transform: scale(1) rotate(-6deg);
  }
  to {
    transform: scale(1.14) rotate(6deg);
  }
}
@keyframes pc-ring {
  from {
    transform: scale(1);
    opacity: 0.8;
  }
  to {
    transform: scale(1.9);
    opacity: 0;
  }
}
@keyframes pc-fill {
  from {
    transform: scaleX(0);
  }
  to {
    transform: scaleX(1);
  }
}
@media (prefers-reduced-motion: reduce) {
  .pc-icon,
  .pc-ring,
  .pc-fill {
    animation: none;
  }
}
</style>
