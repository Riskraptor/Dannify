<template>
  <transition name="bar">
    <div
      v-if="ui.lyricsSyncOpen.value"
      class="offset-card"
      role="group"
      :aria-label="t('lyrics.sync')"
      @keydown.esc.stop.prevent="ui.lyricsSyncOpen.value = false"
    >
      <!-- The quick way first: the line being heard, clicked, and the words
           line up to it. Working out "early or late, and by how much" by ear
           is the hard way, kept below for the last tenth of a second. -->
      <div class="oc-head">
        <span class="oc-icon"><Icon icon="ph:hand-pointing-bold" class="h-4 w-4" /></span>
        <div class="min-w-0 flex-1">
          <p class="oc-title">{{ ui.isTouch.value ? t('lyrics.syncTapTouch') : t('lyrics.syncTap') }}</p>
          <p class="oc-sub">{{ t('lyrics.syncTapSub') }}</p>
        </div>
        <button
          class="icon-btn is-round press oc-close shrink-0"
          :title="t('common.close')"
          :aria-label="t('common.close')"
          @click="ui.lyricsSyncOpen.value = false"
        >
          <Icon icon="ph:x-bold" class="h-3.5 w-3.5" />
        </button>
      </div>

      <!-- A tenth of a second at a press, a whole second at the outer ones,
           and held down, again and again: three seconds out was thirty
           presses. -->
      <div class="oc-row">
        <button class="oc-step is-big press" :title="t('lyrics.syncEarlierSecond')" :aria-label="t('lyrics.syncEarlierSecond')" v-bind="hold(-1)">−1s</button>
        <button class="oc-step press" :title="t('lyrics.syncEarlier')" :aria-label="t('lyrics.syncEarlier')" v-bind="hold(-0.1)">
          <Icon icon="ph:caret-left-bold" class="h-3.5 w-3.5" />
          <span class="oc-word">{{ t('lyrics.syncEarlierShort') }}</span>
        </button>
        <span class="oc-val" :class="{ zero: tools.offset.value === 0 }" aria-live="polite">
          {{ tools.offset.value > 0 ? '+' : '' }}{{ tools.offset.value.toFixed(1) }}s
          <!-- Kept by itself a moment after the last change: a tick on the
               value, which moves nothing about. -->
          <Icon icon="ph:check-circle-fill" class="oc-kept" :class="{ on: tools.saved.value }" aria-hidden="true" />
          <span class="sr-only">{{ tools.saved.value ? t('lyrics.syncKept') : '' }}</span>
        </span>
        <button class="oc-step press" :title="t('lyrics.syncLater')" :aria-label="t('lyrics.syncLater')" v-bind="hold(0.1)">
          <span class="oc-word">{{ t('lyrics.syncLaterShort') }}</span>
          <Icon icon="ph:caret-right-bold" class="h-3.5 w-3.5" />
        </button>
        <button class="oc-step is-big press" :title="t('lyrics.syncLaterSecond')" :aria-label="t('lyrics.syncLaterSecond')" v-bind="hold(1)">+1s</button>
        <button
          class="icon-btn is-round press oc-reset"
          :title="t('lyrics.syncReset')"
          :aria-label="t('lyrics.syncReset')"
          :disabled="tools.offset.value === 0"
          @click="tools.resetOffset()"
        >
          <Icon icon="ph:arrow-counter-clockwise" class="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  </transition>
</template>

<script setup>
import { onBeforeUnmount } from 'vue'
import { Icon } from '@iconify/vue'
import { useUi } from '/src/model/ui'
import { useI18n } from '/src/i18n'
import { haptic } from '/src/desktop/bridge'
import { useLyricsTools } from '/src/model/lyrics/useLyricsTools'

// Lining this song's words up with it as it plays, kept by itself.
const { t } = useI18n()
const ui = useUi()
const tools = useLyricsTools()

// A step at a press; held, it goes on by itself after a moment, a little
// faster than a finger could.
const HOLD_DELAY = 400
const HOLD_EVERY = 90
let wait = 0
let again = 0
function stop() {
  clearTimeout(wait)
  clearInterval(again)
}
function step(delta) {
  tools.nudge(delta)
  haptic('tick')
}
function hold(delta) {
  return {
    onPointerdown(e) {
      if (e.button) return
      stop()
      step(delta)
      wait = setTimeout(() => (again = setInterval(() => step(delta), HOLD_EVERY)), HOLD_DELAY)
    },
    onPointerup: stop,
    onPointerleave: stop,
    onPointercancel: stop,
    // A keyboard's Enter or Space: one step, as a click.
    onClick(e) {
      if (e.detail === 0) step(delta)
    },
  }
}
onBeforeUnmount(stop)
</script>

<style scoped>
/* Dark glass in every theme, like the toasts: it sits over the lyrics, and
   over the cover in Now Playing, where the theme's own surfaces lose their
   contrast. On a light palette its accent is white: the palette's is dark,
   and dark on this glass all but vanished. */
.offset-card {
  --c-fg: 255 255 255;
  --c-tint: 255 255 255;
  position: absolute;
  bottom: 0.75rem;
  left: 50%;
  z-index: 7;
  display: flex;
  width: min(400px, calc(100% - 1rem));
  flex-direction: column;
  gap: 10px;
  padding: 12px 10px 10px 14px;
  border-radius: 20px;
  border: 1px solid rgb(255 255 255 / 0.12);
  background: rgb(18 18 22 / 0.72);
  -webkit-backdrop-filter: blur(24px) saturate(1.5);
  backdrop-filter: blur(24px) saturate(1.5);
  box-shadow: var(--shadow-pop);
  color: rgb(var(--c-fg));
  transform: translateX(-50%);
}
:global([data-mode='light'] .offset-card) {
  --lx: 255 255 255;
  --lx-fg: 20 22 26;
}
:global(html[data-glass='off'] .offset-card),
:global(html[data-ram='low'] .offset-card) {
  background: rgb(28 28 32 / 0.97);
}
.oc-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.oc-icon {
  display: grid;
  width: 30px;
  height: 30px;
  flex: none;
  place-items: center;
  border-radius: 10px;
  background: rgb(var(--lx, var(--c-accent)) / 0.18);
  color: rgb(var(--lx, var(--c-accent)));
}
.oc-title {
  font-size: 13.5px;
  font-weight: 700;
  line-height: 1.3;
}
.oc-sub {
  margin-top: 2px;
  font-size: 12px;
  line-height: 1.4;
  color: rgb(var(--c-fg) / 0.68);
}
.oc-close {
  width: 30px;
  height: 30px;
  margin: -2px -2px 0 0;
}
.oc-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}
.oc-step {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  height: 32px;
  padding: 0 11px;
  border-radius: 999px;
  background: rgb(255 255 255 / 0.1);
  font-size: 12.5px;
  font-weight: 600;
  transition: background-color 0.12s ease;
}
.oc-step:hover {
  background: rgb(255 255 255 / 0.16);
}
.oc-step.is-big {
  padding: 0 9px;
  font-variant-numeric: tabular-nums;
}
.oc-reset {
  width: 32px;
  height: 32px;
}
/* By finger: steps a thumb can find and hold, spread across the card. */
html.is-touch .oc-step {
  height: 44px;
  padding: 0 12px;
  touch-action: manipulation;
  user-select: none;
}
html.is-touch .oc-step.is-big {
  padding: 0 10px;
}
html.is-touch .oc-reset,
html.is-touch .oc-close {
  width: 40px;
  height: 40px;
}
html.is-touch .oc-row {
  justify-content: space-between;
}
.oc-val {
  min-width: 3.4rem;
  text-align: center;
  font-size: 14px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--lx, var(--c-accent)));
}
.oc-val.zero {
  color: rgb(var(--c-fg) / 0.6);
}
.oc-val {
  position: relative;
}
.oc-kept {
  position: absolute;
  top: -7px;
  right: -2px;
  width: 15px;
  height: 15px;
  color: rgb(var(--lx, var(--c-accent)));
  opacity: 0;
  transform: scale(0.6);
  transition:
    opacity 0.2s ease,
    transform 0.25s cubic-bezier(0.3, 1.5, 0.5, 1);
}
.oc-kept.on {
  opacity: 1;
  transform: none;
}
/* Narrow panes keep the controls on one row: the words of the two steps
   go first (their arrows and names stay), then the explanation. */
@container lyricsbar (max-width: 370px) {
  .oc-word {
    display: none;
  }
  .oc-step:not(.is-big) {
    padding: 0 10px;
  }
}
@container lyricsbar (max-width: 300px) {
  .oc-sub {
    display: none;
  }
}
.bar-enter-active,
.bar-leave-active {
  transition:
    opacity 0.2s ease,
    transform 0.2s ease;
}
.bar-enter-from,
.bar-leave-to {
  opacity: 0;
  transform: translate(-50%, 10px);
}
</style>
