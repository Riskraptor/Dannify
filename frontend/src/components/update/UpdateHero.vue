<template>
  <!-- Where updates stand, in one place: the mark with its ring (turning
       while it looks, filling as it downloads), the state in a few words,
       the two versions and the size, how fast it comes and how long is
       left, and the one thing to do now. -->
  <article class="uh up-notes" :class="[`is-${phase}`, { 'is-wide': wide }]" data-tour="update-hero" aria-live="polite">
    <div class="uh-glow" aria-hidden="true" />
    <div class="uh-mark" aria-hidden="true">
      <svg class="uh-ring" viewBox="0 0 100 100">
        <circle class="uh-track" cx="50" cy="50" r="46" />
        <circle class="uh-arc" :class="{ 'is-turning': turning }" cx="50" cy="50" r="46" :style="arcStyle" />
      </svg>
      <img src="../../assets/dannify.svg" alt="" class="uh-icon drag-none" />
      <span class="uh-badge" :class="{ 'is-pop': popped }"><Icon :icon="badge" class="h-4 w-4" /></span>
    </div>

    <div class="uh-words">
      <p class="uh-eyebrow">{{ eyebrow }}</p>
      <h3 class="uh-title">{{ title }}</h3>
      <p class="uh-sub">{{ sub }}</p>

      <ul v-if="showVersions" class="uh-chips">
        <li class="uh-chip">{{ versionLabel(currentVersion) }}</li>
        <li class="uh-to" aria-hidden="true"><Icon icon="ph:arrow-right-bold" class="h-3.5 w-3.5" /></li>
        <li class="uh-chip is-next">{{ versionLabel(updates.info.value.version) }}</li>
        <li v-if="size" class="uh-chip is-size"><Icon icon="ph:download-simple-bold" class="h-3.5 w-3.5" />{{ size }}</li>
      </ul>
    </div>

    <div v-if="phase === 'downloading'" class="uh-progress">
      <div
        class="uh-bar"
        role="progressbar"
        aria-valuemin="0"
        aria-valuemax="100"
        :aria-valuenow="Math.round(percent)"
        :aria-label="title"
      >
        <span class="uh-fill" :style="{ width: `${Math.max(3, percent)}%` }" />
      </div>
      <p class="uh-numbers">
        <span>{{ amount }}</span>
        <span class="uh-pace">{{ pace }}</span>
      </p>
    </div>

    <div class="uh-actions">
      <button
        v-if="primary"
        ref="primaryBtn"
        class="btn-accent btn-pill press uh-go"
        :disabled="primary.busy"
        @click="primary.run"
      >
        <span v-if="primary.busy" class="spinner h-4 w-4" />
        <Icon v-else :icon="primary.icon" class="h-[18px] w-[18px]" />
        {{ primary.label }}
      </button>
      <div class="uh-more">
        <button
          v-if="canCheck"
          class="uh-link"
          :disabled="updates.checking.value"
          @click="checkNow"
        >
          <Icon icon="ph:arrows-clockwise-bold" class="h-4 w-4" :class="{ 'animate-spin': updates.checking.value }" />
          {{ t('update.checkNow') }}
        </button>
        <button v-if="canSkip" class="uh-link" @click="updates.skipVersion()">
          {{ t('update.skip') }}
        </button>
      </div>
    </div>
  </article>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { appVersion } from '/src/model/api'
import { megabytes, useUpdates, versionLabel } from '/src/model/updates'
import { desktop } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'

defineProps({
  // Room for the mark beside the words (a computer's pane).
  wide: { type: Boolean, default: false },
})

const { t, locale } = useI18n()
const updates = useUpdates()
const phone = desktop.isAndroid
const phase = updates.phase
const currentVersion = computed(() => appVersion.value || updates.info.value.current || '')

const percent = computed(() => Math.max(0, Math.min(100, Number(updates.progress.value) || 0)))
const size = computed(() => (updates.info.value.size > 0 ? megabytes(updates.info.value.size) : ''))
const showVersions = computed(
  () => ['available', 'downloading', 'ready', 'installing', 'failed'].includes(phase.value) && !!updates.info.value.version
)

// The ring: turning while it looks or installs, filling as it downloads,
// whole when there is nothing left to do.
const turning = computed(() => ['checking', 'installing'].includes(phase.value))
const CIRCLE = 2 * Math.PI * 46
const arcStyle = computed(() => {
  const share = phase.value === 'downloading' ? percent.value / 100 : turning.value ? 0.28 : ['ready', 'current'].includes(phase.value) ? 1 : 0
  return { strokeDasharray: `${CIRCLE}`, strokeDashoffset: `${CIRCLE * (1 - share)}` }
})
const badge = computed(
  () =>
    ({
      checking: 'ph:magnifying-glass-bold',
      current: 'ph:check-bold',
      available: 'ph:arrow-down-bold',
      downloading: 'ph:arrow-down-bold',
      ready: 'ph:sparkle-fill',
      installing: 'ph:hourglass-medium-fill',
      failed: 'ph:warning-bold',
      offline: 'ph:cloud-slash-bold',
      unknown: 'ph:question-bold',
    })[phase.value] || 'ph:check-bold'
)

const next = computed(() => versionLabel(updates.info.value.version))
const eyebrow = computed(
  () =>
    ({
      current: t('updatePage.eyebrowCurrent'),
      available: t('updatePage.eyebrowNew'),
      downloading: t('updatePage.eyebrowWorking'),
      ready: t('updatePage.eyebrowReady'),
      installing: t('updatePage.eyebrowWorking'),
      failed: t('updatePage.eyebrowTrouble'),
    })[phase.value] || t('update.title')
)
const title = computed(() => {
  switch (phase.value) {
    case 'checking':
      return t('update.statusChecking')
    case 'current':
      return t('update.statusCurrent')
    case 'available':
      return t('updatePage.titleAvailable', { version: next.value })
    case 'downloading':
      return t('updatePage.titleDownloading', { version: next.value })
    case 'ready':
      return t('updatePage.titleReady', { version: next.value })
    case 'installing':
      return t('updatePage.titleInstalling', { version: next.value })
    case 'failed':
      return t('updatePage.titleFailed')
    case 'offline':
      return t('updatePage.titleOffline')
    default:
      return t('update.statusUnknown')
  }
})
const FAIL = {
  download: 'updatePage.failDownload',
  blocked: 'updatePage.failBlocked',
  storage: 'updatePage.failStorage',
  permission: 'updatePage.failPermission',
  incompatible: 'updatePage.failIncompatible',
}
const sub = computed(() => {
  const have = t('update.youHave', { version: versionLabel(currentVersion.value) })
  switch (phase.value) {
    case 'current':
    case 'checking':
      return updates.checkedAt.value ? `${have} · ${t('update.checkedAgo', { when: ago(updates.checkedAt.value) })}` : have
    case 'available':
      if (updates.manual.value) return t('update.manualHint', { version: next.value })
      return t(updates.autoUpdate.value ? 'updatePage.subAvailable' : 'updatePage.subAvailableManual')
    case 'downloading':
      // A stage of its own (a computer works out what changed); the bytes
      // are under the bar.
      return updates.stageCode.value && updates.stageCode.value !== 'downloading'
        ? updates.stage.value
        : t(phone ? 'update.flowNoteAndroid' : 'update.flowNote')
    case 'ready':
      if (mustAllow.value) return t('updatePage.subAllowFirst')
      return phone ? t('updatePage.subReadyAndroid') : t('update.readyNote')
    case 'installing':
      return t('updatePage.subInstalling')
    case 'failed': {
      const f = updates.failure.value || {}
      return t(FAIL[f.kind === 'download' ? 'download' : f.reason] || 'updatePage.failOther')
    }
    case 'offline':
      return t('update.offline')
    default:
      return t('update.checkFailedLater')
  }
})

// "12.3 of 38.2 MB", and "2.1 MB/s · about 12 s left".
const amount = computed(() => {
  const { done, total } = updates.bytes.value
  if (total > 0) return t('updatePage.progressOf', { done: megabytes(done), total: megabytes(total) })
  return `${Math.round(percent.value)}%`
})
const pace = computed(() => {
  const rate = updates.speed.value
  const parts = []
  if (rate > 0) parts.push(t('updatePage.speed', { size: megabytes(rate) }))
  const left = updates.left.value
  if (left != null) parts.push(left < 3 ? t('updatePage.leftSoon') : t('updatePage.left', { time: duration(left) }))
  return parts.join(' · ')
})
function duration(seconds) {
  const s = Math.max(1, Math.round(seconds))
  const unit = s < 60 ? 'second' : s < 3600 ? 'minute' : 'hour'
  const value = unit === 'second' ? s : unit === 'minute' ? Math.round(s / 60) : Math.round((s / 3600) * 10) / 10
  try {
    return new Intl.NumberFormat(locale.value || 'en', { style: 'unit', unit, unitDisplay: 'short' }).format(value)
  } catch {
    return `${value} ${unit === 'second' ? 's' : unit === 'minute' ? 'min' : 'h'}`
  }
}

// Kept current while it shows, so "checked a minute ago" moves on.
const tick = ref(Date.now())
let ticker = 0
onMounted(() => (ticker = setInterval(() => (tick.value = Date.now()), 30000)))
onBeforeUnmount(() => clearInterval(ticker))
function ago(ms) {
  void tick.value
  const diff = Math.max(0, (Date.now() - ms) / 1000)
  const rtf = new Intl.RelativeTimeFormat(locale.value || 'en', { numeric: 'auto' })
  if (diff < 45) return rtf.format(0, 'second')
  if (diff < 3600) return rtf.format(-Math.round(diff / 60), 'minute')
  if (diff < 86400) return rtf.format(-Math.round(diff / 3600), 'hour')
  return rtf.format(-Math.round(diff / 86400), 'day')
}

// The one thing to do now, as the page's big button.
const primary = computed(() => {
  switch (phase.value) {
    case 'available':
      return updates.manual.value
        ? { label: t('update.downloadManual'), icon: 'ph:arrow-square-out-bold', run: () => updates.openDownloadPage() }
        : { label: t('update.downloadAndInstall'), icon: 'ph:download-simple-bold', run: () => updates.downloadAndInstall() }
    case 'ready':
      if (mustAllow.value) {
        return { label: t('updatePage.allowAndInstall'), icon: 'ph:shield-check-bold', run: () => updates.install({ ask: false }) }
      }
      return {
        label: phone ? t('required.install') : t('update.installNow'),
        icon: phone ? 'ph:arrow-circle-up-fill' : 'ph:arrow-clockwise-bold',
        run: () => updates.install({ ask: false }),
      }
    case 'installing':
      return { label: t('updatePage.installingShort'), icon: 'ph:hourglass-medium-fill', busy: true, run: () => {} }
    case 'failed':
      return { label: t('updatePage.tryAgain'), icon: 'ph:arrow-counter-clockwise-bold', run: () => updates.retry() }
    case 'offline':
    case 'unknown':
      return { label: t('update.checkNow'), icon: 'ph:arrows-clockwise-bold', busy: updates.checking.value, run: checkNow }
    default:
      return null
  }
})
const canCheck = computed(() => ['current', 'checking'].includes(phase.value))
// A phone not yet allowed to install its updates: that is asked first.
const mustAllow = computed(() => phone && updates.permission.value === 'ask')
const canSkip = computed(() => ['available', 'ready', 'failed'].includes(phase.value))

// A look asked for here: the badge springs when there is nothing to do.
const popped = ref(false)
async function checkNow() {
  await updates.check(true, { quiet: false })
  if (phase.value === 'current') {
    popped.value = true
    setTimeout(() => (popped.value = false), 900)
  }
}
watch(phase, (now, was) => {
  if (now === 'ready' && was === 'downloading') {
    popped.value = true
    setTimeout(() => (popped.value = false), 900)
  }
})
</script>

<style scoped>
.uh {
  --uh: var(--c-accent);
  position: relative;
  isolation: isolate;
  display: grid;
  justify-items: center;
  gap: 14px;
  margin: 2px 0 12px;
  padding: 24px 20px 18px;
  overflow: hidden;
  border-radius: 24px;
  text-align: center;
  background: rgb(var(--c-tint) / 0.045);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.08);
}
.uh.is-failed {
  --uh: 245 158 11;
}
.uh.is-offline,
.uh.is-unknown,
.uh.is-checking {
  --uh: var(--c-tint);
}
.uh-glow {
  position: absolute;
  inset: -40% -30% auto;
  z-index: -1;
  height: 120%;
  pointer-events: none;
  background:
    radial-gradient(45% 50% at 30% 40%, rgb(var(--uh) / 0.24), transparent 70%),
    radial-gradient(40% 45% at 75% 60%, rgb(var(--uh) / 0.12), transparent 70%);
  transition: opacity 0.4s ease;
}
.is-downloading .uh-glow,
.is-installing .uh-glow,
.is-ready .uh-glow {
  animation: uh-drift 9s ease-in-out infinite alternate;
}
@keyframes uh-drift {
  to {
    transform: translate3d(6%, 8%, 0) scale(1.08);
  }
}

.uh-mark {
  position: relative;
  display: grid;
  width: 92px;
  height: 92px;
  place-items: center;
}
.uh-ring {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  transform: rotate(-90deg);
}
.uh-track,
.uh-arc {
  fill: none;
  stroke-width: 4;
}
.uh-track {
  stroke: rgb(var(--c-tint) / 0.12);
}
.uh-arc {
  stroke: rgb(var(--uh));
  stroke-linecap: round;
  transition:
    stroke-dashoffset 0.5s cubic-bezier(0.2, 0.8, 0.2, 1),
    stroke 0.3s ease;
}
.uh-arc.is-turning {
  transform-origin: 50% 50%;
  animation: uh-turn 1.2s linear infinite;
  stroke: rgb(var(--c-accent));
}
@keyframes uh-turn {
  to {
    transform: rotate(360deg);
  }
}
.uh-icon {
  width: 60px;
  height: 60px;
  border-radius: 16px;
  box-shadow: 0 10px 26px rgb(0 0 0 / 0.28);
}
.uh-badge {
  position: absolute;
  right: 4px;
  bottom: 4px;
  display: grid;
  width: 26px;
  height: 26px;
  place-items: center;
  border-radius: 999px;
  color: rgb(var(--c-accent-fg, 0 0 0));
  background: rgb(var(--uh));
  box-shadow: 0 0 0 3px rgb(var(--c-panel));
}
.is-offline .uh-badge,
.is-unknown .uh-badge,
.is-checking .uh-badge {
  color: rgb(var(--c-fg));
  background: rgb(var(--c-tint) / 0.24);
}
.is-failed .uh-badge {
  color: #1b1405;
}
.uh-badge.is-pop {
  animation: uh-pop 0.6s cubic-bezier(0.2, 0.9, 0.2, 1.4);
}
@keyframes uh-pop {
  0% {
    transform: scale(0.5);
  }
  60% {
    transform: scale(1.2);
  }
}

.uh-words {
  display: grid;
  justify-items: center;
  gap: 4px;
  min-width: 0;
}
.uh-eyebrow {
  font-size: 11.5px;
  font-weight: 800;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: rgb(var(--uh));
}
.is-offline .uh-eyebrow,
.is-unknown .uh-eyebrow,
.is-checking .uh-eyebrow {
  color: rgb(var(--c-fg) / var(--fg-60, 0.6));
}
.uh-title {
  font-size: 22px;
  font-weight: 800;
  line-height: 1.2;
  letter-spacing: -0.015em;
  overflow-wrap: anywhere;
}
.uh-sub {
  max-width: 46ch;
  font-size: 13.5px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / var(--fg-70, 0.7));
}
.uh-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 6px;
  margin-top: 8px;
}
.uh-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 26px;
  padding: 0 10px;
  border-radius: 999px;
  font-size: 12.5px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.8);
  background: rgb(var(--c-tint) / 0.08);
}
.uh-chip.is-next {
  color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.14);
}
.uh-chip.is-size {
  margin-left: 4px;
}
.uh-to {
  display: grid;
  color: rgb(var(--c-fg) / 0.45);
}

.uh-progress {
  width: 100%;
  max-width: 460px;
}
.uh-bar {
  position: relative;
  height: 8px;
  overflow: hidden;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.12);
}
.uh-fill {
  position: relative;
  display: block;
  height: 100%;
  overflow: hidden;
  border-radius: 999px;
  background: linear-gradient(90deg, rgb(var(--c-accent) / 0.75), rgb(var(--c-accent)));
  transition: width 0.4s cubic-bezier(0.2, 0.8, 0.2, 1);
}
.uh-fill::after {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(90deg, transparent, rgb(255 255 255 / 0.35), transparent);
  transform: translateX(-100%);
  animation: uh-shine 1.6s ease-in-out infinite;
}
@keyframes uh-shine {
  to {
    transform: translateX(100%);
  }
}
.uh-numbers {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 12px;
  margin-top: 8px;
  font-size: 12.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.8);
}
.uh-pace {
  color: rgb(var(--c-fg) / var(--fg-60, 0.6));
}

.uh-actions {
  display: grid;
  justify-items: center;
  gap: 6px;
  width: 100%;
}
.uh-go {
  min-width: 200px;
  height: 46px;
  justify-content: center;
  gap: 8px;
  padding: 0 24px;
  font-size: 15px;
  font-weight: 700;
}
.uh-more {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 4px 14px;
}
.uh-more:empty {
  display: none;
}
.uh-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 36px;
  padding: 0 6px;
  font-size: 13px;
  font-weight: 650;
  color: rgb(var(--c-fg) / 0.7);
}
.uh-link:hover:not(:disabled) {
  color: rgb(var(--c-fg));
}

/* A computer's pane: the mark beside the words, the button at the end. */
.uh.is-wide {
  grid-template-columns: auto minmax(0, 1fr);
  justify-items: start;
  column-gap: 20px;
  padding: 22px 24px;
  text-align: left;
}
.uh.is-wide .uh-words {
  justify-items: start;
}
.uh.is-wide .uh-chips {
  justify-content: flex-start;
}
.uh.is-wide .uh-progress,
.uh.is-wide .uh-actions {
  grid-column: 1 / -1;
  max-width: none;
}
.uh.is-wide .uh-actions {
  grid-template-columns: auto 1fr;
  justify-items: start;
  align-items: center;
}

/* A phone: the button a thumb's width, at the card's foot. */
html.is-compact .uh-go {
  width: 100%;
  height: 50px;
  font-size: 16px;
}

@media (prefers-reduced-motion: reduce) {
  .uh-glow,
  .uh-arc.is-turning,
  .uh-fill::after,
  .uh-badge.is-pop {
    animation: none !important;
  }
}
</style>
