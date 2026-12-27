<template>
  <transition name="brb" appear>
    <div v-if="restarting" class="brb" role="alertdialog" aria-live="assertive" :aria-label="t('brb.title')">
      <!-- The window's own bar stays, so it can still be moved and closed. -->
      <WindowBar />
      <!-- The app's mark, and a ring turning round it while the new version
           goes on: calm, like an app updating itself, nothing more. -->
      <div class="brb-mark" aria-hidden="true">
        <svg class="brb-ring" viewBox="0 0 100 100">
          <circle class="brb-track" cx="50" cy="50" r="46" />
          <circle class="brb-arc" cx="50" cy="50" r="46" />
        </svg>
        <span class="brb-tile"><img src="../../assets/dannify.svg" alt="" class="drag-none" /></span>
      </div>
      <h2 class="brb-title">{{ t('brb.title') }}</h2>
      <p class="brb-text">
        {{ restarting.playing && restarting.title ? t('brb.textPlaying', { title: restarting.title }) : t('brb.text') }}
      </p>
    </div>
  </transition>
</template>

<script setup>
import { restarting } from '/src/model/restart'
import WindowBar from './WindowBar.vue'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
</script>

<style scoped>
.brb {
  position: fixed;
  inset: 0;
  z-index: 9000;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 24px;
  text-align: center;
  color: #fff;
  background:
    radial-gradient(55% 40% at 50% 42%, rgb(var(--c-accent) / 0.16), transparent 70%),
    rgb(9 12 10 / 0.96);
  backdrop-filter: blur(14px);
}
.brb-mark {
  position: relative;
  display: grid;
  place-items: center;
  width: 128px;
  height: 128px;
  margin-bottom: 18px;
}
.brb-ring {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  animation: brb-turn 1.4s linear infinite;
}
.brb-track,
.brb-arc {
  fill: none;
  stroke-width: 3;
}
.brb-track {
  stroke: rgb(255 255 255 / 0.08);
}
.brb-arc {
  stroke: rgb(var(--c-accent));
  stroke-linecap: round;
  /* A quarter of the way round, and the rest a gap. */
  stroke-dasharray: 72 217;
}
/* The icon as on the home screen: its own tile, and the mark on it. */
.brb-tile {
  display: block;
  width: 92px;
  height: 92px;
  filter: drop-shadow(0 16px 32px rgb(0 0 0 / 0.5));
}
.brb-tile img {
  width: 100%;
  height: 100%;
  border-radius: 26px;
}
.brb-title {
  font-size: 24px;
  font-weight: 800;
  letter-spacing: -0.02em;
}
.brb-text {
  max-width: 400px;
  font-size: 15px;
  line-height: 1.5;
  color: rgb(255 255 255 / 0.72);
}
@keyframes brb-turn {
  to {
    transform: rotate(360deg);
  }
}
.brb-enter-active {
  transition: opacity 0.3s ease;
}
.brb-enter-from {
  opacity: 0;
}
@media (prefers-reduced-motion: reduce) {
  .brb-ring {
    animation-duration: 4s;
  }
}
</style>
