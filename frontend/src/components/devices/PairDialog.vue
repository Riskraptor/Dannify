<template>
  <!-- Adding a device to your devices: this one shows a code and its QR, or
       takes the code another shows. Both screens then show the same number,
       and the person taps it on the one that showed the code. -->
  <Teleport to="body">
    <transition name="dlg">
      <div v-if="pairing" class="pd-layer" @mousedown.self="close">
        <div
          ref="box"
          class="pd menu-surface"
          role="dialog"
          aria-modal="true"
          aria-labelledby="pd-title"
          tabindex="-1"
          @keydown="onKey"
        >
          <button class="icon-btn pd-close" :title="t('common.close')" :aria-label="t('common.close')" @click="close">
            <Icon icon="ph:x" class="h-4 w-4" />
          </button>
          <span class="pd-mark" aria-hidden="true"><Icon icon="ph:devices" class="h-6 w-6" /></span>
          <h2 id="pd-title" class="pd-title">{{ t('devices.pair.title') }}</h2>

          <!-- Where it has got to, said out loud as it changes. -->
          <p class="sr-only" role="status" aria-live="polite">{{ spoken }}</p>

          <div v-if="!settled" class="seg pd-tabs" role="tablist">
            <button
              class="seg-item"
              role="tab"
              :aria-selected="mode === 'door'"
              :class="{ 'is-active': mode === 'door' }"
              @click="setMode('door')"
            >
              <Icon icon="ph:qr-code" class="h-4 w-4" />
              {{ t('devices.pair.tabShow') }}
            </button>
            <button
              class="seg-item"
              role="tab"
              :aria-selected="mode === 'join'"
              :class="{ 'is-active': mode === 'join' }"
              @click="setMode('join')"
            >
              <Icon icon="ph:keyboard" class="h-4 w-4" />
              {{ t('devices.pair.tabEnter') }}
            </button>
          </div>

          <!-- This device shows a code. -->
          <template v-if="mode === 'door'">
            <p v-if="busy" class="pd-wait"><span class="spinner h-4 w-4" aria-hidden="true" />{{ t('devices.pair.making') }}</p>
            <p v-else-if="trouble" class="pd-say">{{ trouble }}</p>
            <template v-else-if="door && door.state === 'open'">
              <img v-if="qr" class="pd-qr" :src="qr" :alt="t('devices.pair.qrAlt')" width="196" height="196" draggable="false" />
              <p class="pd-code" :aria-label="code.split('').join(' ')">{{ codeShown(code) }}</p>
              <p class="pd-say">{{ t('devices.pair.scan') }}</p>
              <div class="pd-row">
                <span class="pd-small">{{ t('devices.pair.ends', { time: left }) }}</span>
                <button class="btn-ghost" @click="copy">
                  <Icon :icon="copied ? 'ph:check-bold' : 'ph:copy'" class="h-4 w-4" />
                  {{ copied ? t('devices.pair.copied') : t('devices.pair.copy') }}
                </button>
              </div>
            </template>
            <template v-else-if="door && door.state === 'choose'">
              <p class="pd-say">{{ wordsOf(door) }}</p>
              <div class="pd-choices">
                <button v-for="n in door.choices || []" :key="n" class="pd-choice press" :disabled="answering" @click="answer(n)">
                  {{ n }}
                </button>
              </div>
            </template>
            <template v-else-if="door">
              <span class="pd-end" :class="{ 'is-done': door.state === 'done' }" aria-hidden="true">
                <Icon :icon="door.state === 'done' ? 'ph:check-bold' : 'ph:info'" class="h-6 w-6" />
              </span>
              <p class="pd-say">{{ wordsOf(door) }}</p>
              <button v-if="door.state === 'done'" class="btn-accent btn-pill btn-lg pd-go" @click="close">{{ t('devices.pair.done') }}</button>
              <button v-else class="btn-accent btn-pill btn-lg pd-go" @click="makeCode">{{ t('devices.pair.again') }}</button>
            </template>
          </template>

          <!-- This device takes a code another shows. -->
          <template v-else>
            <template v-if="visitor && visitor.state === 'joining'">
              <p class="pd-number" aria-live="polite">{{ visitor.number }}</p>
              <p class="pd-say">{{ t('devices.pair.showNumber') }}</p>
            </template>
            <template v-else-if="visitor && visitor.state === 'done'">
              <span class="pd-end is-done" aria-hidden="true"><Icon icon="ph:check-bold" class="h-6 w-6" /></span>
              <p class="pd-say">{{ wordsOf(visitor) }}</p>
              <button class="btn-accent btn-pill btn-lg pd-go" @click="close">{{ t('devices.pair.done') }}</button>
            </template>
            <template v-else>
              <p v-if="visitor && visitor.state === 'failed'" class="pd-say">{{ wordsOf(visitor) }}</p>
              <label class="pd-field">
                <span class="pd-label">{{ t('devices.pair.codeLabel') }}</span>
                <input
                  ref="input"
                  v-model="typed"
                  class="field pd-input"
                  type="text"
                  maxlength="40"
                  autocomplete="off"
                  autocapitalize="characters"
                  spellcheck="false"
                  placeholder="ABCD-EFGH-JKLM-NPQR"
                  :aria-label="t('devices.pair.codeLabel')"
                  @input="typedBad = false"
                  @keydown.enter.prevent="join"
                />
                <span class="pd-hint" :class="{ 'is-bad': typedBad }">
                  {{ typedBad ? t('devices.pair.codeWrong') : t('devices.pair.codeHint') }}
                </span>
              </label>
              <p v-if="trouble" class="pd-say">{{ trouble }}</p>
              <button class="btn-accent btn-pill btn-lg pd-go" :disabled="joining" @click="join">
                <span v-if="joining" class="spinner h-4 w-4" aria-hidden="true" />
                {{ joining ? t('devices.pair.joining') : t('devices.pair.join') }}
              </button>
            </template>
          </template>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { devices, pairing } from '/src/model/devices/state'
import { codeFrom } from '/src/model/devices/view'
import { codeShown, pairWords, qrSource } from '/src/model/devices/rows'
import * as eng from '/src/model/devices/engine'
import { copyText } from '/src/model/clipboard'
import { rememberFocus, trapTab } from '/src/model/focusTrap'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const box = ref(null)
const input = ref(null)
const mode = ref('door')
const busy = ref(false)
const trouble = ref('')
const code = ref('')
const qr = ref('')
const ends = ref(0)
const now = ref(Date.now())
const copied = ref(false)
const answering = ref(false)
const typed = ref('')
const typedBad = ref(false)
const joining = ref(false)
let giveBack = null
let clock = 0

const ACTIVE = ['open', 'choose', 'joining']
// The pairing as the backend has it, on this side; a code past its time has
// ended even before the backend says so.
function side(role) {
  const pair = devices.pair
  if (!pair || pair.role !== role) return null
  if (ACTIVE.includes(pair.state) && pair.ends && now.value > pair.ends) return { ...pair, state: 'failed', why: 'ended' }
  return pair
}
const door = computed(() => side('door') || (code.value && !busy.value ? { role: 'door', state: now.value > ends.value ? 'failed' : 'open', why: 'ended' } : null))
const visitor = computed(() => side('visitor'))
// Once it worked, the tabs go: there is nothing else to do.
const settled = computed(() => (door.value && door.value.state === 'done') || (visitor.value && visitor.value.state === 'done'))
const left = computed(() => {
  const s = Math.max(0, Math.round((ends.value - now.value) / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
})

function wordsOf(pair) {
  const w = pairWords(pair)
  return w.key ? t(w.key, w.params) : ''
}
const spoken = computed(() => {
  if (trouble.value) return trouble.value
  if (busy.value) return t('devices.pair.making')
  if (joining.value) return t('devices.pair.joining')
  const pair = mode.value === 'door' ? door.value : visitor.value
  return pair ? wordsOf(pair) : ''
})

async function makeCode() {
  busy.value = true
  // What an earlier pairing came to is not this one's.
  devices.pair = null
  trouble.value = ''
  code.value = ''
  qr.value = ''
  copied.value = false
  const res = await eng.openPairing()
  busy.value = false
  if (!res || !res.ok) {
    trouble.value = t('devices.pair.offline')
    return
  }
  code.value = res.code || ''
  qr.value = qrSource(res.svg)
  ends.value = Number(res.ends) || Date.now() + 300_000
}

async function answer(n) {
  answering.value = true
  await eng.answerPairing(n)
  answering.value = false
}

async function copy() {
  if (!code.value) return
  await copyText(codeShown(code.value))
  copied.value = true
  setTimeout(() => (copied.value = false), 2000)
}

async function join() {
  const c = codeFrom(typed.value)
  if (!c) {
    typedBad.value = true
    return
  }
  joining.value = true
  trouble.value = ''
  devices.pair = null
  const res = await eng.joinPairing(c)
  joining.value = false
  if (!res || !res.ok) trouble.value = res && res.why === 'code' ? t('devices.pair.codeWrong') : t('devices.pair.offline')
}

function stopPairing() {
  const pair = devices.pair
  if (pair && ACTIVE.includes(pair.state)) eng.closePairing()
}

async function setMode(next) {
  if (mode.value === next) return
  stopPairing()
  mode.value = next
  trouble.value = ''
  if (next === 'door') makeCode()
  else {
    await nextTick()
    input.value && input.value.focus()
  }
}

function close() {
  stopPairing()
  pairing.value = null
}

function onKey(e) {
  if (e.key === 'Escape') {
    e.preventDefault()
    e.stopPropagation()
    close()
    return
  }
  trapTab(e, box.value)
}

watch(
  pairing,
  async (open, was) => {
    clearInterval(clock)
    if (!open) {
      const back = giveBack
      giveBack = null
      back?.()
      return
    }
    if (!was) giveBack = rememberFocus()
    clock = setInterval(() => (now.value = Date.now()), 1000)
    mode.value = open.mode
    trouble.value = ''
    typedBad.value = false
    typed.value = open.code ? codeShown(codeFrom(open.code) || open.code) : ''
    await nextTick()
    box.value && box.value.focus()
    if (open.mode === 'door') makeCode()
    // From a pair link: joined at once (the number still has to be tapped
    // on the device that showed the code).
    else if (codeFrom(open.code || '')) join()
    else input.value && input.value.focus()
  },
  // Fetched the first time it opens (App.vue), and so already open then.
  { immediate: true }
)
onBeforeUnmount(() => clearInterval(clock))
</script>

<style scoped>
.pd-layer {
  position: fixed;
  inset: 0;
  z-index: 1090;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgb(0 0 0 / 0.5);
}
.pd {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  width: min(400px, 100%);
  max-height: 100%;
  padding: 28px 26px 24px;
  overflow-y: auto;
  text-align: center;
  outline: none;
}
.pd > * {
  flex-shrink: 0;
}
.pd-close {
  position: absolute;
  top: 10px;
  right: 10px;
}
.pd-mark {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  border-radius: 14px;
  background: rgb(var(--c-accent) / 0.15);
  color: rgb(var(--c-accent));
}
.pd-title {
  margin-top: 12px;
  font-size: 19px;
  font-weight: 800;
  letter-spacing: -0.015em;
}
.pd-tabs {
  margin-top: 14px;
}
.pd-wait {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 28px 0 18px;
  color: rgb(var(--c-fg) / 0.72);
  font-size: 13.5px;
}
.pd-qr {
  width: 196px;
  height: 196px;
  margin-top: 18px;
  padding: 10px;
  border-radius: 14px;
  background: #fff;
  image-rendering: pixelated;
}
.pd-code {
  margin-top: 14px;
  font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 0.06em;
  user-select: all;
}
.pd-say {
  margin-top: 12px;
  color: rgb(var(--c-fg) / 0.82);
  font-size: 13.5px;
  line-height: 1.45;
}
.pd-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 4px 12px;
  margin-top: 10px;
}
.pd-small {
  color: rgb(var(--c-fg) / 0.55);
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
}
.pd-choices {
  display: flex;
  gap: 12px;
  margin-top: 18px;
}
.pd-choice {
  width: 76px;
  height: 76px;
  border-radius: 18px;
  background: rgb(var(--c-tint) / 0.08);
  font-size: 28px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  transition: background-color 0.12s ease;
}
.pd-choice:hover {
  background: rgb(var(--c-accent) / 0.18);
  color: rgb(var(--c-accent));
}
.pd-number {
  margin-top: 22px;
  color: rgb(var(--c-accent));
  font-size: 64px;
  font-weight: 800;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.pd-end {
  display: grid;
  place-items: center;
  width: 52px;
  height: 52px;
  margin-top: 22px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg) / 0.75);
}
.pd-end.is-done {
  background: rgb(var(--c-accent) / 0.16);
  color: rgb(var(--c-accent));
}
.pd-go {
  margin-top: 18px;
}
.pd-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  width: 100%;
  margin-top: 18px;
  text-align: left;
}
.pd-label {
  font-size: 12.5px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.75);
}
.pd-input {
  height: 44px;
  font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace;
  font-size: 17px;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}
.pd-hint {
  color: rgb(var(--c-fg) / 0.55);
  font-size: 12px;
  line-height: 1.4;
}
.pd-hint.is-bad {
  color: rgb(var(--c-warn));
}
/* A phone held upright: it rises from the bottom, within reach of a thumb. */
@media (max-width: 700px) and (min-height: 481px) {
  .pd-layer {
    place-items: end stretch;
    padding: 0;
  }
  .pd {
    width: 100%;
    padding-bottom: calc(24px + var(--inset-bottom, 0px));
    border-radius: 22px 22px 0 0;
  }
}
/* A phone on its side: the same steps with less air, and the picture small. */
@media (max-height: 480px) {
  .pd-layer {
    padding: 8px;
  }
  .pd {
    width: min(460px, 100%);
    padding: 12px 20px 14px;
  }
  .pd-mark {
    display: none;
  }
  .pd-title {
    margin-top: 0;
    font-size: 16px;
  }
  .pd-tabs,
  .pd-field {
    margin-top: 10px;
  }
  .pd-qr {
    width: 132px;
    height: 132px;
    margin-top: 10px;
    padding: 6px;
  }
  .pd-go {
    margin-top: 10px;
  }
}
.dlg-enter-active,
.dlg-leave-active {
  transition: opacity 0.14s ease;
}
.dlg-enter-from,
.dlg-leave-to {
  opacity: 0;
}
</style>
