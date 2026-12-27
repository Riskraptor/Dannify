<template>
  <!-- The screen that stands in front of everything when Dannify cannot be
       used for now: paused by its owner (PausedScreen.vue) or too old to go
       on (UpdateRequired.vue), behind the one gate (model/gate.js), which
       keeps every other layer out of sight and every key away from them.
       Few words, the state at a glance, one thing to do. The window's own
       bar stays, so it can still be moved, minimised and closed. -->
  <div class="gate" :class="[`is-${tone}`, { 'has-bar': hasBar }]" role="alertdialog" aria-modal="true" :aria-labelledby="titleId">
    <WindowBar />
    <div class="gate-sky decor" aria-hidden="true">
      <span class="gate-blob is-a" />
      <span class="gate-blob is-b" />
      <span class="gate-blob is-c" />
    </div>

    <div class="gate-card">
      <div class="gate-emblem">
        <!-- A ring round the mark: how far along the wait is, or turning
             while it looks, or a slow light going round while it listens. -->
        <svg class="gate-ring" :class="{ 'is-busy': busy, 'is-orbit': orbit && !busy }" viewBox="0 0 120 120" aria-hidden="true">
          <circle class="gate-ring-track" cx="60" cy="60" r="54" />
          <circle
            class="gate-ring-fill"
            cx="60"
            cy="60"
            r="54"
            :stroke-dasharray="CIRCLE"
            :stroke-dashoffset="busy ? CIRCLE * 0.72 : orbit ? CIRCLE * 0.86 : CIRCLE * (1 - ring)"
          />
        </svg>
        <img src="../../assets/dannify.svg" alt="" class="gate-mark drag-none" />
        <span class="gate-badge" aria-hidden="true"><Icon :icon="badge" class="h-4 w-4" /></span>
      </div>

      <p class="gate-eyebrow"><span class="gate-dot" aria-hidden="true" />{{ eyebrow }}</p>
      <h2 :id="titleId" class="gate-title">{{ title }}</h2>
      <p v-if="line" class="gate-line">{{ line }}</p>

      <slot />

      <div class="gate-acts"><slot name="actions" /></div>

      <ul v-if="$slots.chips" class="gate-chips" aria-live="polite"><slot name="chips" /></ul>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Icon } from '@iconify/vue'
import { desktop, platform } from '/src/desktop/bridge'
import WindowBar from './WindowBar.vue'

defineProps({
  // 'pause' (amber), 'update' (accent) or 'offline' (blue)
  tone: { type: String, default: 'pause' },
  badge: { type: String, default: 'ph:pause-fill' },
  eyebrow: { type: String, default: '' },
  title: { type: String, required: true },
  line: { type: String, default: '' },
  // 0..1: how far round the ring is
  ring: { type: Number, default: 0 },
  busy: { type: Boolean, default: false },
  // No end to count down to: a light going slowly round instead.
  orbit: { type: Boolean, default: false },
})

// As WindowBar.vue shows itself.
const hasBar = computed(() => desktop.isDesktop && (platform.value === 'macos' || !desktop.state.nativeFrame))

const titleId = 'gate-title'
const CIRCLE = 2 * Math.PI * 54
</script>

<style scoped>
.gate {
  --gate-tone: 245 166 35;
  position: fixed;
  inset: 0;
  /* Over everything the app shows, under its dialogs: an installer's
     question has to be seen. */
  z-index: 1085;
  display: grid;
  place-items: center;
  overflow-y: auto;
  padding: max(28px, var(--inset-top, env(safe-area-inset-top))) 20px
    max(28px, var(--inset-bottom, env(safe-area-inset-bottom)));
  background: rgb(7 8 10);
  color: #fff;
  isolation: isolate;
}
/* The window's bar over the top: the card keeps clear of it. */
.gate.has-bar {
  padding-top: calc(var(--titlebar-h, 44px) + 16px);
}
.gate.is-update {
  --gate-tone: var(--c-accent);
}
.gate.is-offline {
  --gate-tone: 96 165 250;
}

/* Slow colour behind it all: alive, never busy. */
.gate-sky {
  position: fixed;
  inset: 0;
  z-index: -1;
  overflow: hidden;
  pointer-events: none;
}
.gate-blob {
  position: absolute;
  width: 60vmax;
  height: 60vmax;
  border-radius: 50%;
  filter: blur(90px);
  opacity: 0.32;
  will-change: transform;
}
.gate-blob.is-a {
  top: -24vmax;
  left: -16vmax;
  background: rgb(var(--gate-tone));
  animation: gate-drift 26s ease-in-out infinite alternate;
}
.gate-blob.is-b {
  right: -22vmax;
  bottom: -26vmax;
  background: rgb(var(--c-accent));
  opacity: 0.22;
  animation: gate-drift 32s ease-in-out infinite alternate-reverse;
}
.gate-blob.is-c {
  top: 30%;
  left: 40%;
  width: 34vmax;
  height: 34vmax;
  background: rgb(120 90 255);
  opacity: 0.12;
  animation: gate-drift 40s ease-in-out infinite alternate;
}
@keyframes gate-drift {
  from { transform: translate3d(0, 0, 0) scale(1); }
  to { transform: translate3d(8vmax, 6vmax, 0) scale(1.12); }
}

.gate-card {
  display: flex;
  width: min(460px, 100%);
  flex-direction: column;
  align-items: center;
  gap: 10px;
  text-align: center;
  animation: gate-rise 0.6s cubic-bezier(0.2, 0.8, 0.2, 1) both;
}
@keyframes gate-rise {
  from { opacity: 0; transform: translateY(14px) scale(0.985); }
}

.gate-emblem {
  position: relative;
  width: 132px;
  height: 132px;
  margin-bottom: 14px;
  display: grid;
  place-items: center;
}
.gate-ring {
  position: absolute;
  inset: 0;
  transform: rotate(-90deg);
}
.gate-ring.is-busy {
  animation: gate-spin 1.1s linear infinite;
}
.gate-ring.is-orbit {
  animation: gate-spin 9s linear infinite;
}
.gate-ring.is-orbit .gate-ring-fill {
  transition: none;
}
@keyframes gate-spin {
  to { transform: rotate(270deg); }
}
.gate-ring-track {
  fill: none;
  stroke: rgb(255 255 255 / 0.08);
  stroke-width: 4;
}
.gate-ring-fill {
  fill: none;
  stroke: rgb(var(--gate-tone));
  stroke-width: 4;
  stroke-linecap: round;
  transition: stroke-dashoffset 1s linear;
  filter: drop-shadow(0 0 6px rgb(var(--gate-tone) / 0.6));
}
.gate-mark {
  width: 84px;
  height: 84px;
  filter: drop-shadow(0 16px 36px rgb(var(--gate-tone) / 0.35));
  /* Breathing, slowly: waiting, not stuck. */
  animation: gate-breathe 5.5s ease-in-out infinite;
}
@keyframes gate-breathe {
  50% { transform: scale(1.04); filter: drop-shadow(0 18px 44px rgb(var(--gate-tone) / 0.5)); }
}
.gate-badge {
  position: absolute;
  right: 18px;
  bottom: 18px;
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: 3px solid rgb(7 8 10);
  background: rgb(var(--gate-tone));
  color: rgb(10 10 12);
  box-shadow: 0 6px 18px rgb(var(--gate-tone) / 0.5);
}

.gate-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px 5px 10px;
  border-radius: 999px;
  background: rgb(var(--gate-tone) / 0.14);
  color: rgb(var(--gate-tone));
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.gate-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
  animation: gate-pulse 1.8s ease-in-out infinite;
}
@keyframes gate-pulse {
  50% { opacity: 0.25; transform: scale(0.75); }
}
.gate-title {
  margin-top: 4px;
  font-size: clamp(26px, 7vw, 34px);
  font-weight: 850;
  line-height: 1.12;
  letter-spacing: -0.025em;
}
.gate-line {
  max-width: 360px;
  font-size: 15.5px;
  line-height: 1.5;
  color: rgb(255 255 255 / 0.72);
}
.gate-acts {
  display: flex;
  width: 100%;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
}
.gate-acts:empty {
  display: none;
}
.gate-chips {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 14px;
}

/* Shared by what goes in the slots. */
.gate :deep(.gate-panel) {
  display: flex;
  width: 100%;
  align-items: flex-start;
  gap: 12px;
  margin-top: 8px;
  padding: 14px 16px;
  border-radius: 18px;
  border: 1px solid rgb(255 255 255 / 0.08);
  background: rgb(255 255 255 / 0.05);
  text-align: start;
  backdrop-filter: blur(12px);
}
.gate :deep(.gate-panel-icon) {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 12px;
  background: rgb(var(--gate-tone) / 0.16);
  color: rgb(var(--gate-tone));
}
.gate :deep(.gate-panel-text) {
  min-width: 0;
  flex: 1;
  font-size: 14.5px;
  line-height: 1.5;
  color: rgb(255 255 255 / 0.9);
  white-space: pre-line;
}
.gate :deep(.gate-panel-title) {
  display: block;
  font-weight: 750;
  color: #fff;
}
.gate :deep(.gate-big) {
  font-size: 28px;
  font-weight: 800;
  letter-spacing: -0.01em;
  font-variant-numeric: tabular-nums;
  color: #fff;
}
.gate :deep(.gate-go) {
  min-width: 220px;
  min-height: 52px;
  padding: 0 28px;
  justify-content: center;
  gap: 10px;
  font-size: 16px;
}
.gate :deep(.gate-ghost) {
  min-height: 44px;
  padding: 0 18px;
  border-radius: 999px;
  font-size: 14.5px;
  font-weight: 650;
  color: rgb(255 255 255 / 0.85);
  background: rgb(255 255 255 / 0.07);
}
.gate :deep(.gate-ghost:hover) {
  background: rgb(255 255 255 / 0.12);
}
.gate :deep(.gate-chip) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 11px;
  border-radius: 999px;
  border: 1px solid rgb(255 255 255 / 0.08);
  background: rgb(255 255 255 / 0.04);
  font-size: 12.5px;
  font-weight: 600;
  color: rgb(255 255 255 / 0.7);
  font-variant-numeric: tabular-nums;
}
.gate :deep(.gate-chip.is-good) {
  color: rgb(134 239 172);
}
.gate :deep(.gate-chip.is-bad) {
  color: rgb(252 165 165);
}
.gate :deep(.gate-progress) {
  width: 100%;
  height: 6px;
  margin-top: 4px;
  overflow: hidden;
  border-radius: 999px;
  background: rgb(255 255 255 / 0.12);
}
.gate :deep(.gate-fill) {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: rgb(var(--gate-tone));
  transition: width 0.3s ease;
}

@media (prefers-reduced-motion: reduce) {
  .gate-card,
  .gate-blob,
  .gate-mark,
  .gate-ring.is-busy,
  .gate-ring.is-orbit,
  .gate-dot {
    animation: none;
  }
}
/* The window put away: nothing moves (model/power.js). Written as a plain
   descendant rule: Vue keeps the html part and scopes the class, where
   ":global(html[data-away]) .x" would have dropped the class and paused
   nothing. */
html[data-away] .gate-blob,
html[data-away] .gate-mark,
html[data-away] .gate-ring,
html[data-away] .gate-dot {
  animation-play-state: paused;
}
</style>
