<template>
  <section class="pr" tabindex="-1" :aria-label="t('publish.step.review')">
    <div ref="scrollEl" class="pr-scroll" @pointerdown="hold">
      <div v-if="s.status.value === 'done'" class="pr-banner is-ok" role="status">
        <Icon icon="ph:check-circle-fill" class="h-6 w-6 shrink-0" />
        <div>
          <p class="pr-banner-title">{{ t('publish.doneTitle') }}</p>
          <p>{{ t('publish.success') }}</p>
        </div>
      </div>

      <!-- In a line: how much there is, and whether it is in time. -->
      <p class="pr-summary">
        <Icon :icon="s.syncedOutput.value ? 'ph:clock-countdown-fill' : 'ph:text-align-left-bold'" class="h-5 w-5 shrink-0" />
        <span>
          {{ t('publish.linesTotal') }}: <b>{{ s.editor.lines.value.length }}</b> ·
          {{ s.syncedOutput.value ? t('publish.inTime') : t('publish.wordsOnly') }}
        </span>
      </p>

      <!-- What people will see, as the lyrics screen shows it; played back,
           the line being sung lights up. -->
      <div class="pr-head">
        <p class="pr-eyebrow">{{ t('publish.previewTitle') }}</p>
        <button v-if="s.syncedOutput.value" class="pr-play press" @click="playBack">
          <Icon :icon="playing ? 'ph:pause-fill' : 'ph:play-fill'" class="h-4 w-4" />
          {{ playing ? t('player.pause') : t('player.play') }}
        </button>
      </div>
      <ol ref="listEl" class="pr-lines">
        <li v-for="(ln, i) in s.previewLines.value" :key="i" :class="{ 'is-sung': i === sung, 'is-break': !ln.text }">
          <span class="pr-time" data-time>{{ ln.time != null ? formatShort(ln.time) : '' }}</span>
          <span class="pr-text" dir="auto">{{ ln.text || '♪' }}</span>
        </li>
      </ol>

      <div v-if="s.blockedByOrder.value" class="pr-banner is-error">
        <Icon icon="ph:warning-fill" class="h-5 w-5 shrink-0" />
        <p class="flex-1">{{ t('publish.outOfOrder', { count: s.editor.issues.value.length }) }}</p>
        <button class="btn btn-pill press" @click="s.fixOrder">{{ t('publish.fixTiming') }}</button>
      </div>
      <div v-else-if="offline && s.status.value !== 'done'" class="pr-banner is-warn" role="status">
        <Icon icon="ph:wifi-slash" class="h-5 w-5 shrink-0" />
        <p>{{ t('publish.offline') }}</p>
      </div>
      <div v-if="s.status.value === 'failed'" class="pr-banner is-error" role="alert">
        <Icon icon="ph:warning-circle-fill" class="h-5 w-5 shrink-0" />
        <p>{{ failureText }}</p>
      </div>
    </div>

    <div class="pr-dock">
      <div v-if="s.status.value === 'sending'" class="pr-sending" role="status">
        <span class="spinner h-5 w-5 shrink-0 text-accent"></span>
        <div class="min-w-0 flex-1">
          <p class="pr-sending-title">{{ t('publish.solving') }}</p>
          <p class="pr-sending-text">{{ t('publish.powSlow') }}</p>
        </div>
      </div>
      <p v-else-if="s.status.value !== 'done'" class="pr-who">{{ t('publish.stepWhy.review') }}</p>
      <button v-if="s.status.value === 'done'" class="btn-accent btn-pill press pr-go" @click="close">
        <Icon icon="ph:check-bold" class="h-4 w-4" />
        {{ t('common.close') }}
      </button>
      <button v-else class="btn-accent btn-pill press pr-go" :disabled="!s.canSubmit.value || offline || s.status.value === 'sending'" @click="s.submit">
        <Icon icon="ph:paper-plane-tilt-fill" class="h-4 w-4" />
        {{ s.status.value === 'failed' ? t('publish.retry') : t('publish.submit') }}
      </button>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, inject, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { useConnectivity } from '/src/model/connectivity'
import { LYRICS_EDITOR } from '/src/model/lyrics/useLyricsSubmit'
import { formatShort } from '/src/model/lyrics/lrc'
import { sungLine } from '/src/model/lyrics/timing'

const { t } = useI18n()
const { s, session, player, close } = inject(LYRICS_EDITOR)
const { isOffline } = useConnectivity()

const scrollEl = ref(null)
const listEl = ref(null)
const offline = computed(() => isOffline.value)
const playing = computed(() => player.isPlaying.value)
// The line the song is on, in the preview as it is shown: in time order.
// (The timing step's own count of it stops when that step is left.)
const sung = computed(() => (s.syncedOutput.value ? sungLine(s.previewLines.value, player.currentTime.value || 0) : -1))

// Played back, the line being sung stays in view, unless a finger has just
// moved the list: then it waits a moment.
const HOLD_MS = 4000
let heldUntil = 0
function hold() {
  heldUntil = Date.now() + HOLD_MS
}
watch(sung, (i) => {
  const box = scrollEl.value
  const row = listEl.value?.children[i]
  if (!playing.value || !box || !row || Date.now() < heldUntil) return
  const off = row.getBoundingClientRect().top - box.getBoundingClientRect().top
  box.scrollTo({ top: box.scrollTop + off - box.clientHeight / 2 + row.offsetHeight / 2, behavior: 'smooth' })
})

const FAILURE_TEXT = {
  offline: 'publish.offline',
  timeout: 'publish.timeout',
  busy: 'publish.busy',
  slow: 'publish.slow',
  refused: 'publish.refused',
  invalid: 'publish.needDetails',
}
const failureText = computed(() => {
  const f = s.failure.value
  return f ? t(FAILURE_TEXT[f.reason] || 'publish.failed') : ''
})

// From the first line, to watch the words follow the song.
function playBack() {
  if (playing.value) player.toggle()
  else session.playFromStart()
}
</script>

<style scoped>
.pr {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  outline: none;
}
.pr-scroll {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  gap: 12px;
  padding: 4px 16px 12px;
  overflow-y: auto;
}
.pr-summary {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 14px;
  color: rgb(var(--c-fg) / 0.8);
}
.pr-summary svg {
  color: rgb(var(--c-accent));
}
.pr-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 6px;
}
.pr-eyebrow {
  font-size: 17px;
  font-weight: 800;
  letter-spacing: -0.01em;
}
.pr-play {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 14px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.08);
  font-size: 13px;
  font-weight: 700;
}
.pr-lines {
  margin: 0;
  padding: 0;
  list-style: none;
}
.pr-lines li {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr);
  align-items: baseline;
  gap: 4px;
  padding: 6px 0;
  font-size: 17px;
  font-weight: 700;
  line-height: 1.35;
  color: rgb(var(--c-fg) / 0.85);
}
.pr-lines li.is-break {
  color: rgb(var(--c-fg) / 0.35);
}
.pr-lines li.is-sung .pr-text {
  color: rgb(var(--c-accent));
}
.pr-time {
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.45);
}
.pr-text {
  overflow-wrap: anywhere;
}
.pr-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px;
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.06);
  font-size: 13.5px;
  line-height: 1.45;
}
.pr-banner.is-ok {
  background: rgb(var(--c-accent) / 0.12);
}
.pr-banner.is-ok svg {
  color: rgb(var(--c-accent));
}
.pr-banner.is-error svg {
  color: rgb(var(--c-danger));
}
.pr-banner-title {
  font-weight: 700;
}
.pr-dock {
  display: flex;
  flex-shrink: 0;
  flex-direction: column;
  gap: 10px;
  padding: 12px 16px;
  border-top: 1px solid rgb(var(--c-tint) / 0.08);
}
.pr-who {
  font-size: 12.5px;
  line-height: 1.45;
  color: rgb(var(--c-fg) / 0.6);
}
.pr-sending {
  display: flex;
  align-items: center;
  gap: 10px;
}
.pr-sending-title {
  font-size: 14px;
  font-weight: 700;
}
.pr-sending-text {
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.6);
}
.pr-go {
  height: 48px;
  justify-content: center;
  font-size: 15px;
}
</style>
