<template>
  <GateScreen
    :tone="lease ? 'offline' : 'pause'"
    :badge="clock ? 'ph:clock-countdown' : lease ? 'ph:wifi-slash' : 'ph:pause-fill'"
    :eyebrow="clock ? t('control.badgeClock') : lease ? t('control.badgeLease') : t('control.badgePaused')"
    :title="clock ? t('control.clockTitle') : lease ? t('control.leaseTitle') : t('control.pausedTitle')"
    :line="clock ? t('control.clockLine') : lease ? t('control.leaseLine', { days: stop.days || 0 }) : t('control.pausedLine')"
    :ring="ring"
    :orbit="!until"
    :busy="busy"
  >
    <!-- Ends by itself: how long is left, live, and the time it ends here. -->
    <div v-if="until" class="ps-time">
      <span class="ps-label">{{ left > 0 ? t('control.backIn') : t('ownerPause.lifting') }}</span>
      <transition name="ps-tick" mode="out-in">
        <span v-if="left > 0" :key="minuteKey" class="gate-big ps-left">{{ leftText }}</span>
      </transition>
      <div v-if="since" class="ps-line" aria-hidden="true">
        <span class="ps-end">{{ sinceAt }}</span>
        <span class="ps-track"><span class="ps-done" :style="{ width: `${Math.round(ring * 100)}%` }" /></span>
        <span class="ps-end">{{ untilAt }}</span>
      </div>
      <span class="ps-at">{{ backText }}</span>
    </div>
    <!-- No end set: since when, and that it opens by itself. -->
    <p v-else-if="!lease && since" class="ps-since">{{ t('ownerPause.since', { time: sinceAt }) }}</p>

    <div v-if="words" class="gate-panel">
      <span class="gate-panel-icon"><Icon icon="ph:megaphone-simple" class="h-5 w-5" /></span>
      <p class="gate-panel-text" dir="auto">{{ words }}</p>
    </div>

    <!-- A fix sent with the pause: the way back. -->
    <div v-if="fix" class="gate-panel is-fix">
      <span class="gate-panel-icon"><Icon icon="ph:first-aid-kit" class="h-5 w-5" /></span>
      <div class="gate-panel-text">
        <span class="gate-panel-title">{{ t('control.fixTitle') }}</span>
        {{ versionLabel(updates.info.value.version) }}
        <div v-if="updates.downloading.value" class="gate-progress" role="progressbar"
             :aria-valuenow="Math.round(updates.progress.value)" aria-valuemin="0" aria-valuemax="100">
          <span class="gate-fill" :style="{ width: `${Math.max(3, updates.progress.value)}%` }" />
        </div>
      </div>
    </div>

    <template #actions>
      <button v-if="fix" ref="fixBtn" class="btn-accent btn-pill press gate-go" :disabled="updates.downloading.value" @click="update">
        <span v-if="updates.downloading.value" class="spinner h-4 w-4" />
        <Icon v-else :icon="updates.manual.value ? 'ph:arrow-square-out' : 'ph:download-simple-bold'" class="h-5 w-5" />
        {{ updateLabel }}
      </button>
      <button
        ref="checkBtn"
        class="press"
        :class="fix ? 'gate-ghost' : 'btn-accent btn-pill gate-go'"
        :disabled="busy"
        @click="again"
      >
        <span v-if="busy" class="spinner h-4 w-4" />
        <Icon v-else icon="ph:arrow-clockwise-bold" class="h-5 w-5" />
        {{ busy ? t('control.looking') : t('control.checkNow') }}
      </button>
      <p class="ps-said" :class="{ 'is-shown': !!said }" aria-live="polite">{{ said || t('ownerPause.checksItself') }}</p>
    </template>

    <template #chips>
      <li class="gate-chip is-good"><Icon icon="ph:shield-check" class="h-4 w-4" />{{ t('control.chipSafe') }}</li>
      <li class="gate-chip" :class="online ? 'is-good' : 'is-bad'">
        <Icon :icon="online ? 'ph:wifi-high' : 'ph:wifi-slash'" class="h-4 w-4" />
        {{ online ? t('control.online') : t('control.offline') }}
      </li>
      <li v-if="heardAt" class="gate-chip">
        <Icon icon="ph:clock-clockwise-bold" class="h-4 w-4" />
        {{ t('control.checkedAgo', { ago: ago(heardAt) }) }}
      </li>
    </template>
  </GateScreen>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { Icon } from '@iconify/vue'
import GateScreen from './GateScreen.vue'
import { useUpdates, versionLabel } from '/src/model/updates'
import {
  paused,
  ownerWords,
  checkNow,
  checking,
  heardAt,
  serverNow,
  pausedSince,
  timeLeft,
  backAt,
  clockTime,
} from '/src/model/control'
import { useUi } from '/src/model/ui'
import { useConnectivity } from '/src/model/connectivity'
import { isTv } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'

// Dannify paused by its owner (Backend/dannify/control.py). The server
// refuses everything else meanwhile, so this is not the lock, only what it
// looks like (and the one gate, model/gate.js, keeps the rest of the window
// out of sight and reach): the owner's words, how long is left when it ends
// by itself, counted to the second and lifted on time without waiting for
// anyone, since when it has been paused, whether this device is online and
// when Dannify last heard from the owner. It keeps checking by itself
// (model/control.js); "Check now" looks this moment. When a fix was sent
// with the pause it offers it: that is the way back.

const { t, locale } = useI18n()
const updates = useUpdates()
const ui = useUi()
const { online } = useConnectivity()
const fixBtn = ref(null)
const checkBtn = ref(null)
const now = ref(serverNow())
const said = ref('')
// Looking now, by this button or by itself.
const looking = ref(false)
const busy = computed(() => looking.value || checking.value)
// First seen here, for a pause that says neither when it began nor was
// marked on an earlier run.
const seen = Date.now()

const stop = computed(() => paused.value || { id: 'paused', text: {} })
const lease = computed(() => stop.value.id === 'lease')
// The date and time here are behind where they have been: put right, it goes on.
const clock = computed(() => lease.value && !!stop.value.clock)
const words = computed(() => ownerWords(stop.value.text))
const fix = computed(() => !!updates.info.value.available)
const until = computed(() => (typeof stop.value.until === 'number' ? stop.value.until : 0))
const left = computed(() => (until.value ? Math.max(0, Math.ceil(until.value - now.value / 1000)) : 0))
const leftText = computed(() => {
  void locale.value
  return timeLeft(left.value)
})
// The big figure moves a little once a minute, not on every tick.
const minuteKey = computed(() => Math.ceil(left.value / 60))
// When it began here (ms, by this device's clock), and by the server's.
const since = computed(() => (paused.value ? pausedSince() || seen : 0))
const sinceAt = computed(() => {
  void locale.value
  return since.value ? clockTime((since.value + (serverNow() - Date.now())) / 1000) : ''
})
const untilAt = computed(() => {
  void locale.value
  return until.value ? clockTime(until.value) : ''
})
const backText = computed(() => {
  void locale.value
  return until.value ? backAt(until.value) : ''
})
// How far along the wait is, for the ring and the line.
const ring = computed(() => {
  if (!until.value || !since.value) return 0
  const start = since.value + (serverNow() - Date.now())
  const span = until.value * 1000 - start
  return span > 0 ? Math.min(1, Math.max(0, (now.value - start) / span)) : 0
})
const updateLabel = computed(() => {
  if (updates.downloading.value) return t('required.downloading', { percent: Math.round(updates.progress.value) })
  if (updates.manual.value) return t('required.page')
  if (updates.ready.value) return t('required.install')
  return t('control.installFix')
})

function ago(at) {
  const seconds = Math.min(0, Math.round((at - Date.now()) / 1000))
  try {
    const rtf = new Intl.RelativeTimeFormat(String(locale.value || 'en'), { numeric: 'auto', style: 'narrow' })
    return Math.abs(seconds) < 60 ? rtf.format(seconds, 'second') : rtf.format(Math.round(seconds / 60), 'minute')
  } catch {
    return `${Math.abs(seconds)} s`
  }
}

let sayTimer = 0
async function again() {
  if (busy.value) return
  said.value = ''
  const before = heardAt.value
  looking.value = true
  // Long enough to be seen looking: an answer in 20 ms looked like nothing.
  const [answered] = await Promise.all([checkNow(), new Promise((resolve) => setTimeout(resolve, 700))])
  looking.value = false
  // A fix may have been sent with the pause since.
  updates.check(true)
  if (!paused.value) return // lifted: this screen goes, and the welcome comes
  const reached = answered && (heardAt.value > before || Date.now() - heardAt.value < 15000)
  said.value = reached ? t('ownerPause.stillPaused') : t('ownerPause.unreachable')
  clearTimeout(sayTimer)
  sayTimer = setTimeout(() => (said.value = ''), 6000)
}

async function update() {
  if (updates.manual.value) return updates.openDownloadPage()
  if (!updates.ready.value && !(await updates.download({ quiet: true }))) return
  await updates.install({ ask: true })
}

let tick = 0
onMounted(async () => {
  tick = setInterval(() => (now.value = serverNow()), 1000)
  // The way back may be a fix sent with the pause.
  updates.check(true)
  await nextTick()
  // A remote or a keyboard has nothing to point with: the button is ready.
  if (!ui.isTouch.value || isTv) (fixBtn.value || checkBtn.value)?.focus({ preventScroll: true })
})
onBeforeUnmount(() => {
  clearInterval(tick)
  clearTimeout(sayTimer)
})
</script>

<style scoped>
.ps-time {
  display: flex;
  width: 100%;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  margin-top: 6px;
}
.ps-label {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: rgb(255 255 255 / 0.55);
}
.ps-left {
  display: block;
  min-height: 1.2em;
}
.ps-at {
  font-size: 14px;
  font-weight: 600;
  color: rgb(255 255 255 / 0.78);
  font-variant-numeric: tabular-nums;
}
/* The wait as a line: when it began, how far along, when it ends. */
.ps-line {
  display: flex;
  width: min(320px, 100%);
  align-items: center;
  gap: 10px;
  margin: 6px 0 2px;
  font-size: 12px;
  font-weight: 600;
  color: rgb(255 255 255 / 0.5);
  font-variant-numeric: tabular-nums;
}
.ps-track {
  position: relative;
  flex: 1;
  height: 4px;
  overflow: hidden;
  border-radius: 999px;
  background: rgb(255 255 255 / 0.1);
}
.ps-done {
  position: absolute;
  inset: 0 auto 0 0;
  border-radius: inherit;
  background: linear-gradient(90deg, rgb(var(--gate-tone) / 0.55), rgb(var(--gate-tone)));
  box-shadow: 0 0 10px rgb(var(--gate-tone) / 0.6);
  transition: width 1s linear;
}
.ps-since {
  margin-top: 2px;
  font-size: 14px;
  font-weight: 600;
  color: rgb(255 255 255 / 0.7);
  font-variant-numeric: tabular-nums;
}
.ps-said {
  min-height: 1.4em;
  max-width: 340px;
  font-size: 13px;
  line-height: 1.4;
  color: rgb(255 255 255 / 0.5);
  transition: color 0.2s ease;
}
.ps-said.is-shown {
  color: rgb(255 255 255 / 0.85);
}
.ps-tick-enter-active,
.ps-tick-leave-active {
  transition:
    opacity 0.22s ease,
    transform 0.22s ease;
}
.ps-tick-enter-from {
  opacity: 0;
  transform: translateY(6px);
}
.ps-tick-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}
.is-fix {
  border-color: rgb(var(--c-accent) / 0.35);
  background: rgb(var(--c-accent) / 0.08);
}
.is-fix .gate-panel-icon {
  background: rgb(var(--c-accent) / 0.16);
  color: rgb(var(--c-accent));
}
@media (prefers-reduced-motion: reduce) {
  .ps-tick-enter-active,
  .ps-tick-leave-active,
  .ps-done {
    transition: none;
  }
}
</style>
