<template>
  <!-- Name that song: a sheet over everything, from the bottom on a phone (the
       whole screen) and in the middle on a computer. The microphone is on only
       while it says "Listening…" (model/recognize/flow.js). -->
  <Transition name="nts">
    <div v-if="sheetOpen" class="nts-layer" :class="{ 'is-phone': phone }" @click.self="close">
      <section
        ref="box"
        class="nts menu-surface"
        :class="{ 'is-phone': phone }"
        role="dialog"
        aria-modal="true"
        :aria-label="t('recognize.title')"
        tabindex="-1"
        :style="pulled ? { transform: `translateY(${pulled}px)`, transition: 'none' } : null"
      >
        <!-- Pulled down from the top on a phone, it goes, as a sheet does. -->
        <div
          class="nts-top"
          :class="{ 'can-pull': phone }"
          @pointerdown="pullStart"
          @pointermove="pullMove"
          @pointerup="pullEnd"
          @pointercancel="pullEnd"
        >
          <span v-if="phone" class="nts-grab" aria-hidden="true" />
          <header class="nts-head">
            <p class="nts-title">{{ t('recognize.title') }}</p>
            <button class="icon-btn is-round nts-close" :title="t('recognize.close')" :aria-label="t('recognize.close')" @click="close">
              <Icon icon="ph:x-bold" class="h-5 w-5" />
            </button>
          </header>
        </div>

        <div class="nts-body">
          <!-- Listening, about to, or ready to. -->
          <div v-if="phase === 'idle' || phase === 'starting' || phase === 'listening'" class="nts-stage">
            <button
              class="nts-orb"
              :class="{ 'is-on': listening }"
              :style="{ '--lvl': r.level.value.toFixed(3) }"
              :aria-label="listening ? t('recognize.listening') : t('recognize.tapToListen')"
              :disabled="phase === 'starting'"
              @click="phase === 'idle' && again()"
            >
              <span class="nts-wave w1" aria-hidden="true" />
              <span class="nts-wave w2" aria-hidden="true" />
              <span class="nts-wave w3" aria-hidden="true" />
              <svg class="nts-time" viewBox="0 0 100 100" aria-hidden="true">
                <circle cx="50" cy="50" r="47" class="nts-time-track" />
                <circle cx="50" cy="50" r="47" class="nts-time-fill" :stroke-dasharray="`${progress} 400`" />
              </svg>
              <span class="nts-core"><Icon icon="ph:waveform-bold" class="nts-core-icon" /></span>
            </button>
            <p class="nts-say" aria-live="polite">{{ saying }}</p>
            <p class="nts-hint">{{ phone ? t('recognize.hintPhone') : t('recognize.hintComputer') }}</p>
            <button v-if="phase !== 'idle'" class="btn btn-lg btn-pill nts-wide" @click="cancel">
              {{ t('recognize.cancel') }}
            </button>
          </div>

          <!-- The microphone asked for, in plain words, before Android asks. -->
          <div v-else-if="phase === 'permission'" class="nts-stage is-words">
            <span class="nts-badge"><Icon :icon="r.permission.value === 'ask' ? 'ph:microphone' : 'ph:microphone-slash'" class="h-8 w-8" /></span>
            <template v-if="r.permission.value === 'ask'">
              <h2 class="nts-head2">{{ t('recognize.askTitle') }}</h2>
              <p class="nts-text">{{ t('recognize.askText') }}</p>
              <button class="btn-accent btn-lg btn-pill nts-wide" @click="r.allow()">
                <Icon icon="ph:microphone" class="h-5 w-5" />
                {{ t('recognize.allow') }}
              </button>
              <button class="btn-ghost btn-lg btn-pill nts-wide" @click="close">{{ t('recognize.notNow') }}</button>
            </template>
            <template v-else>
              <h2 class="nts-head2">{{ t('recognize.deniedTitle') }}</h2>
              <p class="nts-text">
                {{ r.permission.value === 'blocked' ? t('recognize.blockedText') : t('recognize.deniedText') }}
              </p>
              <button v-if="r.permission.value === 'blocked'" class="btn-accent btn-lg btn-pill nts-wide" @click="r.openSettings()">
                <Icon icon="ph:gear-six" class="h-5 w-5" />
                {{ t('recognize.openSettings') }}
              </button>
              <button v-else class="btn-accent btn-lg btn-pill nts-wide" @click="r.allow()">
                <Icon icon="ph:microphone" class="h-5 w-5" />
                {{ t('recognize.allow') }}
              </button>
              <button class="btn-ghost btn-lg btn-pill nts-wide" @click="close">{{ t('recognize.notNow') }}</button>
            </template>
          </div>

          <!-- Found. -->
          <div v-else-if="phase === 'found' && song" class="nts-found">
            <div class="nts-cover">
              <img v-if="song.cover && !coverFailed" :src="song.cover" alt="" class="drag-none" referrerpolicy="no-referrer" @error="coverFailed = true" />
              <Icon v-else icon="ph:music-notes" class="nts-cover-icon" />
            </div>
            <h2 class="nts-song" aria-live="polite">{{ song.title }}</h2>
            <p class="nts-artist">{{ song.artist }}</p>
            <p v-if="albumLine" class="nts-album">{{ albumLine }}</p>
            <div class="nts-actions">
              <button v-if="song.match" class="btn-accent btn-lg btn-pill nts-wide" @click="play">
                <Icon icon="ph:play-fill" class="h-5 w-5" />
                {{ t('recognize.play') }}
              </button>
              <button v-if="song.match" class="btn btn-lg btn-pill nts-wide" :class="{ 'is-liked': liked }" :aria-pressed="liked" @click="like">
                <Icon :icon="liked ? 'ph:heart-fill' : 'ph:heart'" class="h-5 w-5" />
                {{ liked ? t('recognize.liked') : t('recognize.like') }}
              </button>
              <button :class="song.match ? 'btn-ghost' : 'btn-accent'" class="btn-lg btn-pill nts-wide" @click="search">
                <Icon icon="ph:magnifying-glass" class="h-5 w-5" />
                {{ t('recognize.search') }}
              </button>
              <button class="btn-ghost btn-lg btn-pill nts-wide" @click="again">
                <Icon icon="ph:waveform" class="h-5 w-5" />
                {{ t('recognize.listenAgain') }}
              </button>
            </div>
          </div>

          <!-- Not found, or a reason it could not. -->
          <div v-else class="nts-stage is-words">
            <span class="nts-badge"><Icon :icon="badge" class="h-8 w-8" /></span>
            <h2 v-if="phase === 'notfound'" class="nts-head2">{{ t('recognize.notFoundTitle') }}</h2>
            <!-- Not found: what usually helps, at a glance, rather than a
                 sentence; and the name typed, for a song it cannot place. -->
            <ul v-if="phase === 'notfound'" class="nts-tips" aria-live="polite">
              <li><Icon icon="ph:arrows-in-simple-bold" class="nts-tip-icon" />{{ t('recognize.tipCloser') }}</li>
              <li><Icon icon="ph:timer-bold" class="nts-tip-icon" />{{ t('recognize.tipLonger') }}</li>
              <li><Icon icon="ph:speaker-high-bold" class="nts-tip-icon" />{{ t('recognize.tipQuiet') }}</li>
            </ul>
            <p v-else class="nts-text" aria-live="polite">{{ reason }}</p>
            <button v-if="canRetry" class="btn-accent btn-lg btn-pill nts-wide" @click="again">
              <Icon icon="ph:arrow-clockwise" class="h-5 w-5" />
              {{ t('recognize.tryAgain') }}
            </button>
            <button v-if="phase === 'notfound'" class="btn-ghost btn-lg btn-pill nts-wide" @click="typeName">
              <Icon icon="ph:keyboard" class="h-5 w-5" />
              {{ t('recognize.typeName') }}
            </button>
          </div>

          <!-- A phone: Name that song a tap away next time, from Quick Settings
               or the home screen. Android asks the person itself. -->
          <section v-if="faster && !busy && phase !== 'permission'" class="nts-faster">
            <span class="nts-faster-icon" aria-hidden="true"><Icon icon="ph:lightning-fill" class="h-5 w-5" /></span>
            <div class="nts-faster-words">
              <p class="nts-faster-title">{{ t('recognize.fasterTitle') }}</p>
              <p class="nts-faster-text">{{ t('recognize.fasterText') }}</p>
              <div class="nts-faster-acts">
                <button v-if="offers.tile && !tileDone" class="btn btn-pill nts-faster-btn press" @click="addTile">
                  <Icon icon="ph:squares-four" class="h-4 w-4" />
                  {{ t('recognize.addTile') }}
                </button>
                <span v-else-if="justAdded" class="nts-faster-done">
                  <Icon icon="ph:check-bold" class="h-4 w-4" />
                  {{ t('recognize.tileAdded') }}
                </span>
                <button v-if="offers.widget" class="btn btn-pill nts-faster-btn press" @click="addWidget">
                  <Icon icon="ph:squares-four-fill" class="h-4 w-4" />
                  {{ t('recognize.addWidget') }}
                </button>
              </div>
            </div>
            <button class="icon-btn is-round nts-faster-x" :title="t('recognize.notNow')" :aria-label="t('recognize.notNow')" @click="dismissFaster">
              <Icon icon="ph:x" class="h-4 w-4" />
            </button>
          </section>

          <!-- The songs named lately, on this device. -->
          <section v-if="r.recent.value.length && !busy" class="nts-recent">
            <header class="nts-recent-head">
              <h3 class="nts-recent-title">{{ t('recognize.recent') }}</h3>
              <button class="btn-ghost h-9 text-xs" @click="r.forgetRecent()">{{ t('recognize.clearRecent') }}</button>
            </header>
            <ul class="nts-list">
              <li v-for="item in r.recent.value" :key="item.title + '|' + item.artist">
                <button class="nts-item press" @click="r.show(item)">
                  <span class="nts-item-cover">
                    <img v-if="item.cover" :src="item.cover" alt="" loading="lazy" class="drag-none" referrerpolicy="no-referrer" />
                    <Icon v-else icon="ph:music-note" class="h-5 w-5 opacity-60" />
                  </span>
                  <span class="nts-item-words">
                    <span class="nts-item-title">{{ item.title }}</span>
                    <span class="nts-item-artist">{{ item.artist }}</span>
                  </span>
                </button>
              </li>
            </ul>
          </section>
        </div>
      </section>
    </div>
  </Transition>
</template>

<script setup>
import { computed, nextTick, ref, watch, onBeforeUnmount } from 'vue'
import { Icon } from '@iconify/vue'
import { t } from '/src/i18n'
import { useUi } from '/src/model/ui'
import { isAndroid, haptic, listenShortcuts } from '/src/desktop/bridge'
import { switchedOff, ownerWords } from '/src/model/control'
import { useAccount } from '/src/model/account'
import { songRow, playRows } from '/src/model/tracks'
import { useSearchManager } from '/src/model/search'
import { useRecent } from '/src/model/recent'
import { navigate } from '/src/model/navigate'
import { rememberFocus, trapTab } from '/src/model/focusTrap'
import { recognizer as r, sheetOpen, closeRecognize } from '/src/model/recognize/recognizer'
import { MOST } from '/src/model/recognize/flow'

const ui = useUi()
const account = useAccount()
const box = ref(null)
const coverFailed = ref(false)

const phone = computed(() => ui.isCompact.value)
const phase = computed(() => r.phase.value)

// Quick Settings and the home screen, offered until both are there, or the
// person says not now (kept on this phone).
const FASTER_KEY = 'dn.recognize.faster'
function stored(key) {
  try {
    return localStorage.getItem(key) || ''
  } catch {
    return ''
  }
}
function keep(key, value) {
  try {
    localStorage.setItem(key, value)
  } catch {
    // a private window: offered again next time
  }
}
const offers = ref({})
const tileDone = ref(stored(`${FASTER_KEY}.tile`))
const fasterOff = ref(stored(FASTER_KEY) === 'off')
// Said once, right after Android added it.
const justAdded = ref(false)
const faster = computed(
  () => isAndroid && !fasterOff.value && ((offers.value.tile && !tileDone.value) || offers.value.widget || justAdded.value)
)
function lookAgain() {
  if (isAndroid) listenShortcuts.offers().then((o) => (offers.value = o || {}))
}
async function addTile() {
  haptic('tap')
  const said = await listenShortcuts.addTile()
  if (said === 'added' || said === 'already') {
    tileDone.value = said
    justAdded.value = true
    keep(`${FASTER_KEY}.tile`, said)
  }
}
function addWidget() {
  haptic('tap')
  listenShortcuts.addWidget()
  // The home screen asks; once placed, the offer goes the next time.
  setTimeout(lookAgain, 4000)
}
function dismissFaster() {
  fasterOff.value = true
  keep(FASTER_KEY, 'off')
}
watch(sheetOpen, (open) => open && lookAgain(), { immediate: true })
const listening = computed(() => phase.value === 'listening')
const busy = computed(() => phase.value === 'starting' || phase.value === 'listening')
const song = computed(() => r.result.value)
// The circle around the orb fills over the twelve seconds (296 is its length).
const progress = computed(() => ((r.seconds.value / MOST) * 296).toFixed(1))
const saying = computed(() => {
  if (phase.value === 'idle') return t('recognize.tapToListen')
  return r.seconds.value >= MOST ? t('recognize.lookingUp') : t('recognize.listening')
})
const albumLine = computed(() => [song.value && song.value.album, song.value && song.value.year].filter(Boolean).join(' · '))
const videoId = computed(() => {
  const m = song.value && song.value.match
  return (m && (m.video_id || m.song_id)) || ''
})
const liked = computed(() => !!videoId.value && account.isLiked(videoId.value))

const REASONS = {
  quiet: 'recognize.quiet',
  offline: 'recognize.offline',
  unavailable: 'recognize.unavailable',
  busy: 'recognize.busy',
  nomic: 'recognize.noMic',
  micbusy: 'recognize.micBusy',
  unsupported: 'recognize.unsupported',
  failed: 'recognize.failed',
}
const reason = computed(() => {
  if (phase.value === 'notfound') return t('recognize.notFoundText')
  const kind = r.error.value
  if (kind === 'off') {
    const extra = ownerWords((switchedOff.value.recognize || {}).text)
    return extra ? `${t('recognize.off')} ${extra}` : t('recognize.off')
  }
  if (kind === 'denied') return isAndroid ? t('recognize.deniedText') : t('recognize.deniedComputer')
  return t(REASONS[kind] || 'recognize.failed')
})
const badge = computed(() => {
  if (phase.value === 'notfound') return 'ph:music-notes'
  const kind = r.error.value
  if (kind === 'offline') return 'ph:wifi-slash'
  if (kind === 'denied' || kind === 'nomic' || kind === 'micbusy' || kind === 'quiet' || kind === 'unsupported') return 'ph:microphone-slash'
  return 'ph:warning-circle'
})
const canRetry = computed(() => phase.value === 'notfound' || !['off', 'unsupported', 'nomic'].includes(r.error.value))

function again() {
  coverFailed.value = false
  r.start()
}

function cancel() {
  r.stop()
}

function close() {
  closeRecognize()
}

function play() {
  const match = song.value && song.value.match
  if (!match) return
  haptic('tap')
  // The named song plays in place of the one paused for listening.
  r.release(false)
  playRows([songRow(match)], 0, { toggle: false })
  close()
}

function like() {
  const match = song.value && song.value.match
  if (match) account.toggleLike(match)
}

// Not found: the Search page, its field ready to type in.
function typeName() {
  close()
  ui.focusSearch()
}

function search() {
  const q = (song.value && song.value.query) || ''
  if (!q) return
  useSearchManager().searchTerm.value = q
  useRecent().rememberSearch(q)
  navigate({ name: 'Search', params: { query: q } })
  close()
}

// Pulling the top down far enough closes it; not far enough, it springs back.
const pulled = ref(0)
let pullFrom = null
function pullStart(e) {
  if (!phone.value || e.target.closest('button')) return
  pullFrom = e.clientY
  e.currentTarget.setPointerCapture?.(e.pointerId)
}
function pullMove(e) {
  if (pullFrom === null) return
  pulled.value = Math.max(0, e.clientY - pullFrom)
}
function pullEnd() {
  if (pullFrom === null) return
  pullFrom = null
  if (pulled.value > 110) {
    haptic('gesture-end')
    close()
  }
  pulled.value = 0
}

// Back (Android's, or Escape) closes it; Tab stays inside.
let giveBack = null
function onKey(e) {
  if (!sheetOpen.value) return
  if (e.key === 'Escape') {
    e.preventDefault()
    e.stopPropagation()
    close()
  } else if (e.key === 'Tab' && box.value) {
    trapTab(e, box.value)
  }
}

watch(
  sheetOpen,
  async (open) => {
    if (open) {
      giveBack = rememberFocus()
      document.addEventListener('keydown', onKey, true)
      await nextTick()
      if (box.value) box.value.focus({ preventScroll: true })
    } else {
      document.removeEventListener('keydown', onKey, true)
      if (giveBack) giveBack()
      giveBack = null
    }
  },
  { immediate: true }
)
watch(song, () => (coverFailed.value = false))

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKey, true)
  r.stop()
})
</script>

<style scoped>
.nts-layer {
  position: fixed;
  inset: 0;
  z-index: 1150;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgb(0 0 0 / 0.55);
}
.nts-layer.is-phone {
  display: block;
  padding: 0;
}
.nts {
  position: relative;
  display: flex;
  flex-direction: column;
  width: min(440px, 100%);
  max-height: min(720px, calc(100vh - 48px));
  outline: none;
  overflow: hidden;
}
.nts.is-phone {
  position: absolute;
  inset: 0;
  width: auto;
  max-height: none;
  padding-top: var(--inset-top, env(safe-area-inset-top, 0px));
  padding-bottom: var(--inset-bottom, env(safe-area-inset-bottom, 0px));
  border: 0;
  border-radius: 0;
  transition: transform 0.22s cubic-bezier(0.05, 0.7, 0.1, 1);
}
.nts-top.can-pull {
  touch-action: none;
}
.nts-grab {
  display: block;
  flex-shrink: 0;
  width: 36px;
  height: 4px;
  margin: 10px auto 0;
  border-radius: 999px;
  background: rgb(var(--c-fg) / 0.3);
}
.nts-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 10px 4px 20px;
}
.nts-title {
  font-size: 16px;
  font-weight: 700;
}
.nts-close {
  width: 44px;
  height: 44px;
}
.nts-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 4px 20px 20px;
}
.nts-stage {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 18px 0 10px;
  text-align: center;
}
.is-phone .nts-stage:not(.is-words) {
  min-height: 62dvh;
  justify-content: center;
}
.nts-stage.is-words {
  padding-top: 28px;
}
.nts-wide {
  width: 100%;
  max-width: 320px;
  min-height: 48px;
  justify-content: center;
}
.nts-say {
  margin-top: 18px;
  font-size: 22px;
  font-weight: 800;
  letter-spacing: -0.01em;
}
.nts-hint,
.nts-tips {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: min(340px, 100%);
  margin: 4px 0 6px;
  padding: 0;
  list-style: none;
  text-align: left;
}
.nts-tips li {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.06);
  font-size: 14px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.85);
}
.nts-tip-icon {
  flex-shrink: 0;
  width: 18px;
  height: 18px;
  color: rgb(var(--c-accent));
}
.nts-text {
  max-width: 340px;
  font-size: 14px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.nts-hint {
  margin-bottom: 16px;
}
.nts-text {
  margin-bottom: 12px;
}
.nts-head2 {
  margin-top: 6px;
  font-size: 19px;
  font-weight: 800;
  letter-spacing: -0.01em;
}
.nts-badge {
  display: grid;
  place-items: center;
  width: 72px;
  height: 72px;
  border-radius: 999px;
  background: rgb(var(--c-accent) / 0.14);
  color: rgb(var(--c-accent));
}

/* The orb: a big round button, waves spreading from it with the sound. */
.nts-orb {
  --lvl: 0;
  position: relative;
  display: grid;
  place-items: center;
  width: 196px;
  height: 196px;
  margin-top: 8px;
  border-radius: 999px;
  touch-action: manipulation;
}
.nts-core {
  position: relative;
  z-index: 1;
  display: grid;
  place-items: center;
  width: 150px;
  height: 150px;
  border-radius: 999px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
  box-shadow: 0 10px 40px rgb(var(--c-accent) / 0.35);
  transform: scale(calc(1 + var(--lvl) * 0.08));
  transition: transform 0.12s ease-out;
}
.nts-orb:active:not(:disabled) .nts-core {
  transform: scale(0.96);
}
.nts-core-icon {
  width: 64px;
  height: 64px;
}
.nts-wave {
  position: absolute;
  inset: 23px;
  border-radius: 999px;
  background: rgb(var(--c-accent) / 0.22);
  opacity: 0;
}
.nts-orb.is-on .nts-wave {
  animation: nts-wave 2.4s cubic-bezier(0.2, 0.6, 0.3, 1) infinite;
}
.nts-orb.is-on .w2 {
  animation-delay: 0.8s;
}
.nts-orb.is-on .w3 {
  animation-delay: 1.6s;
}
@keyframes nts-wave {
  0% {
    transform: scale(1);
    opacity: calc(0.55 + var(--lvl) * 0.45);
  }
  100% {
    transform: scale(calc(1.55 + var(--lvl) * 0.5));
    opacity: 0;
  }
}
.nts-time {
  position: absolute;
  inset: 0;
  transform: rotate(-90deg);
  opacity: 0;
  transition: opacity 0.2s ease;
}
.nts-orb.is-on .nts-time {
  opacity: 1;
}
.nts-time-track,
.nts-time-fill {
  fill: none;
  stroke-width: 2.5;
}
.nts-time-track {
  stroke: rgb(var(--c-fg) / 0.1);
}
.nts-time-fill {
  stroke: rgb(var(--c-accent));
  stroke-linecap: round;
  transition: stroke-dasharray 0.25s linear;
}

/* Found. */
.nts-found {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 14px 0 6px;
  text-align: center;
  animation: nts-rise 0.32s cubic-bezier(0.05, 0.7, 0.1, 1) both;
}
.nts-cover {
  display: grid;
  place-items: center;
  width: min(220px, 60vw);
  aspect-ratio: 1;
  margin-bottom: 14px;
  overflow: hidden;
  border-radius: 12px;
  background: rgb(var(--c-tint) / 0.08);
  box-shadow: 0 12px 36px rgb(0 0 0 / 0.3);
}
.nts-cover img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.nts-cover-icon {
  width: 56px;
  height: 56px;
  opacity: 0.5;
}
.nts-song {
  font-size: 22px;
  font-weight: 800;
  letter-spacing: -0.01em;
  line-height: 1.25;
}
.nts-artist {
  font-size: 15px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.8);
}
.nts-album {
  font-size: 13px;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.nts-actions {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  width: 100%;
  margin-top: 18px;
}
.is-liked {
  color: rgb(var(--c-accent));
}
@keyframes nts-rise {
  from {
    opacity: 0;
    transform: translateY(10px);
  }
}

/* A phone: Quick Settings and the home screen, offered as a small card. */
.nts-faster {
  position: relative;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 0 12px;
  margin-top: 22px;
  padding: 14px;
  border-radius: 18px;
  background: rgb(var(--c-accent) / 0.1);
  border: 1px solid rgb(var(--c-accent) / 0.18);
}
.nts-faster-icon {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 36px;
  height: 36px;
  border-radius: 999px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
/* The words beside the icon; the buttons under both, the card's whole width,
   so the two fit side by side. */
.nts-faster-words {
  display: contents;
}
.nts-faster-title,
.nts-faster-text {
  grid-column: 2;
  /* Clear of the close button in the corner. */
  padding-right: 26px;
}
.nts-faster-icon {
  grid-row: 1 / span 2;
}
.nts-faster-title {
  font-size: 14.5px;
  font-weight: 700;
}
.nts-faster-text {
  margin-top: 2px;
  font-size: 13px;
  line-height: 1.4;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.nts-faster-acts {
  grid-column: 1 / -1;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}
.nts-faster-btn {
  flex: 1 1 0;
  justify-content: center;
  min-width: 0;
  height: 40px;
  padding: 0 12px;
  gap: 6px;
  font-size: 13px;
  white-space: nowrap;
}
.nts-faster-done {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  font-size: 13px;
  font-weight: 600;
  color: rgb(var(--c-accent));
}
.nts-faster-x {
  position: absolute;
  top: 6px;
  right: 6px;
  width: 32px;
  height: 32px;
}

/* The songs named lately. */
.nts-recent {
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px solid rgb(var(--c-tint) / 0.08);
}
.nts-recent-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 4px;
}
.nts-recent-title {
  font-size: 14px;
  font-weight: 700;
}
.nts-item {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 56px;
  padding: 6px 4px;
  border-radius: 8px;
  text-align: left;
}
.nts-item:hover {
  background: rgb(var(--c-tint) / 0.06);
}
.nts-item-cover {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 44px;
  height: 44px;
  overflow: hidden;
  border-radius: 6px;
  background: rgb(var(--c-tint) / 0.08);
}
.nts-item-cover img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.nts-item-words {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.nts-item-title,
.nts-item-artist {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.nts-item-title {
  font-size: 14px;
  font-weight: 600;
}
.nts-item-artist {
  font-size: 12.5px;
  color: rgb(var(--c-fg) / var(--fg-55));
}

/* Coming and going: up from the bottom on a phone, a fade on a computer. */
.nts-enter-active,
.nts-leave-active {
  transition: opacity 0.22s ease;
}
.nts-enter-active .nts,
.nts-leave-active .nts {
  transition: transform 0.32s cubic-bezier(0.05, 0.7, 0.1, 1), opacity 0.22s ease;
}
.nts-enter-from,
.nts-leave-to {
  opacity: 0;
}
.nts-enter-from .nts.is-phone,
.nts-leave-to .nts.is-phone {
  transform: translateY(100%);
}
.nts-enter-from .nts:not(.is-phone),
.nts-leave-to .nts:not(.is-phone) {
  transform: scale(0.97);
}

@media (prefers-reduced-motion: reduce) {
  .nts-orb.is-on .nts-wave {
    animation: none;
    opacity: 0.25;
  }
  .nts-core,
  .nts-found {
    transition: none;
    animation: none;
  }
}
</style>
