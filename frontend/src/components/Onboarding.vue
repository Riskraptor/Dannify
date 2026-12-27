<template>
  <Teleport to="body">
    <transition name="ob">
      <div
        v-if="ob.show.value"
        ref="root"
        class="ob"
        role="dialog"
        aria-modal="true"
        :aria-label="t('onboarding.label')"
        tabindex="-1"
        @keydown="onKey"
      >
        <div class="ob-glow" aria-hidden="true" />
        <button v-if="at < LAST && stepId !== 'install'" class="ob-skip btn-ghost" @click="finish">
          {{ t('onboarding.skip') }}
        </button>
        <!-- The language was guessed from the computer's: changeable before
             a single step is read, under each language's own name. -->
        <label class="ob-lang">
          <Icon icon="ph:translate" class="h-4 w-4 shrink-0" aria-hidden="true" />
          <select class="field-select" :value="choice" :aria-label="t('settings.language')" @change="setLocale($event.target.value)">
            <option value="auto">{{ t('settings.languageAuto', { language: systemName }) }}</option>
            <option v-for="l in locales" :key="l.code" :value="l.code">{{ l.name }}</option>
          </select>
        </label>

        <div class="ob-scroll">
          <div class="ob-col">
            <transition :name="forward ? 'ob-fwd' : 'ob-bck'" mode="out-in">
              <section :key="stepId" class="ob-step">
                <!-- Welcome -->
                <template v-if="stepId === 'welcome'">
                  <img src="../assets/dannify.svg" alt="" class="ob-logo drag-none" />
                  <h1 class="ob-title">{{ t('onboarding.welcomeTitle') }}</h1>
                  <p class="ob-sub">{{ t('onboarding.welcomeText') }}</p>
                  <ul class="ob-points">
                    <li v-for="p in points" :key="p.icon" class="ob-point">
                      <span class="ob-point-icon"><Icon :icon="p.icon" class="h-5 w-5" /></span>
                      <span>
                        <span class="ob-point-title">{{ t(p.title) }}</span>
                        <span class="ob-point-text">{{ t(p.text) }}</span>
                      </span>
                    </li>
                  </ul>
                </template>

                <!-- Look -->
                <template v-else-if="stepId === 'look'">
                  <span class="ob-badge"><Icon icon="ph:palette-fill" class="h-6 w-6" /></span>
                  <h1 class="ob-title">{{ t('onboarding.lookTitle') }}</h1>
                  <p class="ob-sub">{{ t('onboarding.lookText') }}</p>
                  <div class="ob-modes" role="radiogroup" :aria-label="t('settings.theme')">
                    <button
                      v-for="m in modes"
                      :key="m.value"
                      class="ob-mode"
                      :class="{ on: theme.preference.value === m.value }"
                      role="radio"
                      :aria-checked="theme.preference.value === m.value"
                      @click="restyle(() => theme.setPreference(m.value))"
                    >
                      <Icon :icon="m.icon" class="h-4 w-4" />
                      {{ t(m.label) }}
                    </button>
                  </div>
                  <div class="ob-swatches" role="radiogroup">
                    <button
                      v-for="p in palettes"
                      :key="p.id"
                      class="ob-swatch"
                      :class="{ on: theme.currentTheme.value === p.id }"
                      role="radio"
                      :aria-checked="theme.currentTheme.value === p.id"
                      :aria-label="t(p.name)"
                      :title="t(p.name)"
                      @click="restyle(() => theme.setTheme(p.id))"
                    >
                      <span class="ob-swatch-fill" :style="{ background: p.bg }">
                        <span class="ob-swatch-dot" :style="{ background: p.accent }" />
                      </span>
                      <span class="ob-swatch-name">{{ t(p.name) }}</span>
                    </button>
                  </div>
                </template>

                <!-- Where: the special days kept there -->
                <template v-else-if="stepId === 'region'">
                  <span class="ob-badge"><Icon icon="ph:globe-hemisphere-east-fill" class="h-6 w-6" /></span>
                  <h1 class="ob-title">{{ t('onboarding.regionTitle') }}</h1>
                  <p class="ob-sub">{{ t('onboarding.regionText') }}</p>
                  <select class="field-select ob-region" :value="regionChoice" :aria-label="t('settings.region')" @change="setRegion($event.target.value)">
                    <option value="auto">
                      {{ detectedName ? t('settings.regionAuto', { country: detectedName }) : t('settings.regionAutoNone') }}
                    </option>
                    <option v-for="c in countries" :key="c.code" :value="c.code">{{ c.name }}</option>
                  </select>
                  <div v-if="nextDay" class="ob-day" :style="dayPaint">
                    <span class="ob-day-icon"><Icon :icon="nextDay.icon" class="h-5 w-5" /></span>
                    <span class="min-w-0">
                      <span class="ob-day-label">{{ t('onboarding.regionNext') }}</span>
                      <span class="ob-day-name">{{ dayWords.title }}</span>
                      <span class="ob-day-date">{{ dayDate }}</span>
                    </span>
                  </div>
                  <p class="ob-note">{{ t('onboarding.folderNote') }}</p>
                </template>

                <!-- A phone: its one notification, asked for where it is
                     explained, before Android asks. -->
                <template v-else-if="stepId === 'notify'">
                  <span class="ob-badge"><Icon icon="ph:bell-ringing-fill" class="h-6 w-6" /></span>
                  <h1 class="ob-title">{{ t('update.notifyAskTitle') }}</h1>
                  <p class="ob-sub">{{ t('update.notifyAskText') }}</p>
                  <div v-if="notify === 'on'" class="ob-signed">
                    <Icon icon="ph:check-circle-fill" class="h-5 w-5" />
                    {{ t('update.notifyAllowed') }}
                  </div>
                  <button v-else class="btn-accent btn-pill btn-lg ob-google" :disabled="asking" @click="allowNotify">
                    <Icon icon="ph:bell-simple-bold" class="h-4 w-4" />
                    {{ t('update.notifyAllow') }}
                  </button>
                </template>

                <!-- A phone: allowed ahead to install Dannify's updates, so
                     each takes a single tap later. Android's own page. -->
                <template v-else-if="stepId === 'install'">
                  <span class="ob-badge"><Icon icon="ph:hand-tap-fill" class="h-6 w-6" /></span>
                  <h1 class="ob-title">{{ t('onboarding.installTitle') }}</h1>
                  <p class="ob-sub">{{ t('onboarding.installText') }}</p>
                  <InstallSwitch class="ob-switch" :on="install === 'on'" />
                  <div v-if="install === 'on'" class="ob-signed">
                    <Icon icon="ph:check-circle-fill" class="h-5 w-5" />
                    {{ t('onboarding.installAllowed') }}
                  </div>
                  <button v-else class="btn-accent btn-pill btn-lg ob-google" :disabled="allowing" @click="allowInstall">
                    <Icon icon="ph:shield-check-bold" class="h-4 w-4" />
                    {{ t('onboarding.installAllow') }}
                  </button>
                  <p class="ob-note">{{ t(install === 'on' ? 'onboarding.installNoteDone' : 'onboarding.installNote') }}</p>
                </template>

                <!-- Music folder -->
                <template v-else-if="stepId === 'folder'">
                  <span class="ob-badge"><Icon icon="ph:folder-simple-fill" class="h-6 w-6" /></span>
                  <h1 class="ob-title">{{ t('onboarding.folderTitle') }}</h1>
                  <p class="ob-sub">{{ t('onboarding.folderText') }}</p>
                  <div class="ob-folder">
                    <Icon icon="ph:music-notes-simple" class="ob-folder-icon h-5 w-5" />
                    <span class="ob-folder-path" :title="folder">{{ folder || t('settings.notSet') }}</span>
                    <button class="btn" :disabled="picking" @click="changeFolder">
                      {{ t('onboarding.change') }}
                    </button>
                  </div>
                  <p class="ob-note">{{ t('onboarding.folderNote') }}</p>
                </template>

                <!-- Account -->
                <template v-else-if="stepId === 'account'">
                  <span class="ob-badge"><Icon icon="ph:user-circle-fill" class="h-6 w-6" /></span>
                  <h1 class="ob-title">{{ t('onboarding.accountTitle') }}</h1>
                  <p class="ob-sub">{{ t('onboarding.accountText') }}</p>
                  <div v-if="account.signedIn.value" class="ob-signed">
                    <Icon icon="ph:check-circle-fill" class="h-5 w-5" />
                    {{ t('account.signedInAs', { name: account.profile.value.name }) }}
                  </div>
                  <button
                    v-else
                    class="btn-accent btn-pill btn-lg ob-google"
                    :disabled="account.busy.value"
                    @click="account.signIn()"
                  >
                    <Icon icon="ph:google-logo-bold" class="h-4 w-4" />
                    {{ account.busy.value ? t('account.connecting') : t('account.connect') }}
                  </button>
                  <p class="ob-note">{{ t('onboarding.accountNote') }}</p>
                </template>

                <!-- Done -->
                <template v-else>
                  <span class="ob-done"><Icon icon="ph:check-bold" class="h-9 w-9" /></span>
                  <h1 class="ob-title">{{ t('onboarding.doneTitle') }}</h1>
                  <p class="ob-sub">{{ t('onboarding.doneText') }}</p>
                </template>
              </section>
            </transition>

            <footer class="ob-foot">
              <div class="ob-dots" aria-hidden="true">
                <span v-for="(s, i) in ids" :key="s" :class="{ on: i === at, past: i < at }" />
              </div>
              <div class="ob-nav">
                <button v-if="at > 0 && at < LAST" class="btn-ghost btn-lg" @click="go(at - 1)">
                  {{ t('onboarding.back') }}
                </button>
                <button
                  ref="primary"
                  class="btn-pill btn-lg ob-primary"
                  :class="laterOnly || installHolds ? 'btn' : 'btn-accent'"
                  :disabled="installHolds"
                  @click="advance"
                >
                  {{ primaryLabel }}
                  <Icon v-if="at < LAST" icon="ph:arrow-right-bold" class="h-4 w-4" />
                </button>
              </div>
            </footer>
          </div>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<script setup>
import { restyle } from '/src/model/smoothChange'
import { computed, nextTick, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { useOnboarding } from '/src/model/onboarding'
import { useTheme, THEMES } from '/src/model/theme'
import { useSettingsManager } from '/src/model/settings'
import { useAccount } from '/src/model/account'
import { useUi } from '/src/model/ui'
import { trapTab } from '/src/model/focusTrap'
import { desktop, installPermission, updateNotice } from '/src/desktop/bridge'
import { clearResume, noteResume } from '/src/model/onboarding'
import InstallSwitch from './update/InstallSwitch.vue'
import {
  calendar,
  countryChoices,
  countryName,
  detectedRegion,
  loadCalendar,
  region,
  regionChoice,
  setRegion,
  toneList,
  upcoming,
  wordsFor,
} from '/src/model/occasions'

const { t, locale, choice, setLocale, locales, systemLocale } = useI18n()
const systemName = computed(() => locales.find((l) => l.code === systemLocale())?.name || 'English')
const ob = useOnboarding()
const theme = useTheme()
const sm = useSettingsManager()
const account = useAccount()
const ui = useUi()


// Where: a country of its own, put right here when the computer has it wrong,
// and the next special day kept there, in its colours.
loadCalendar()
const detectedName = computed(() => countryName(detectedRegion.value, locale.value))
const countries = computed(() => countryChoices(calendar.value, locale.value))
const nextDay = computed(() => (calendar.value ? upcoming(new Date(), region.value, calendar.value, 1)[0] || null : null))
const dayWords = computed(() => wordsFor(nextDay.value, t, locale.value))
const dayDate = computed(() =>
  nextDay.value ? new Intl.DateTimeFormat(locale.value, { weekday: 'long', day: 'numeric', month: 'long' }).format(nextDay.value.day) : ''
)
const dayPaint = computed(() => {
  const tones = toneList((nextDay.value && nextDay.value.look && nextDay.value.look.palette) || [])
  return { '--ob-a': tones[0] || 'rgb(var(--c-accent))', '--ob-b': tones[1] || tones[0] || 'rgb(var(--c-accent))' }
})
const forward = ref(true)
const root = ref(null)
const primary = ref(null)
const picking = ref(false)

const ALL_POINTS = [
  { icon: 'ph:play-circle-fill', title: 'onboarding.listenTitle', text: 'onboarding.listenText' },
  { icon: 'ph:download-simple-bold', title: 'onboarding.saveTitle', text: 'onboarding.saveText' },
  { icon: 'ph:microphone-stage-fill', title: 'onboarding.lyricsTitle', text: 'onboarding.lyricsText' },
  { icon: 'ph:users-three-fill', title: 'onboarding.roomsTitle', text: 'onboarding.roomsText' },
  { icon: 'ph:sparkle-fill', title: 'onboarding.storyTitle', text: 'onboarding.storyText' },
  { icon: 'ph:devices-fill', title: 'onboarding.everywhereTitle', text: 'onboarding.everywhereText' },
]
// A phone's first screen says three things, and fits without scrolling; the
// rest is found by using it.
const compactStart = typeof document !== 'undefined' && document.documentElement.classList.contains('is-compact')
const points = compactStart ? [ALL_POINTS[0], ALL_POINTS[2], ALL_POINTS[3]] : ALL_POINTS
const modes = [
  { value: 'system', label: 'settings.themeSystem', icon: desktop.isAndroid ? 'ph:device-mobile' : 'ph:desktop' },
  { value: 'dark', label: 'settings.themeDark', icon: 'ph:moon' },
  { value: 'light', label: 'settings.themeLight', icon: 'ph:sun' },
]
// The palettes for the mode on screen now: picking one of the other mode's
// would flip the whole app, which is not what a click on a colour means.
const palettes = computed(() => THEMES.filter((p) => p.mode === theme.currentMode.value))
const folder = computed(() => sm.settings.value.download_dir || '')

// A phone's notifications and its updates: each asked about once, here, if
// Android has not been told yes already. Allowed, the welcome moves on by
// itself.
const notify = ref('')
const askNotify = ref(false)
const install = ref('')
const askInstall = ref(false)
if (desktop.isAndroid) {
  updateNotice.state().then((state) => {
    notify.value = state
    askNotify.value = state === 'ask'
  })
  installPermission.state().then((state) => {
    install.value = state
    askInstall.value = state === 'ask' || (state === 'on' && ob.resumeAt === 'install')
  })
}

// The steps, by name. The music folder is a computer's to choose: on a phone
// the songs are kept where the app keeps them, and the steps are its
// notifications and its updates instead; in a browser (where a folder picker
// would open on the computer the app runs on) it is passed by.
const ids = computed(() => {
  const list = ['welcome', 'look', 'region']
  if (desktop.isDesktop) list.push('folder')
  if (askNotify.value) list.push('notify')
  if (askInstall.value) list.push('install')
  list.push('account', 'done')
  return list
})
const LAST_ID = 'done'
const at = ref(0)
const LAST = computed(() => ids.value.length - 1)
const stepId = computed(() => ids.value[Math.min(at.value, LAST.value)])

// On the sign-in step the green button is Google's, and on a phone's
// notification and update steps the green button is the asking: moving on
// without it is the quieter choice.
const laterOnly = computed(
  () =>
    (stepId.value === 'account' && !account.signedIn.value) ||
    (stepId.value === 'notify' && notify.value !== 'on')
)
// Its updates are not optional (the owner's rule): on their step there is no
// "Not now" and no skipping; Continue waits for Android's switch to be on.
const installHolds = computed(() => stepId.value === 'install' && install.value !== 'on')

const asking = ref(false)
async function allowNotify() {
  asking.value = true
  try {
    if (await updateNotice.ask()) {
      notify.value = 'on'
      setTimeout(() => stepId.value === 'notify' && advance(), 700)
    }
  } finally {
    asking.value = false
  }
}

// Android's page where Dannify is allowed to install its updates. Android
// may close Dannify as the switch is turned on (from Android 11): the welcome
// then carries on here when it opens again (model/onboarding.js).
const allowing = ref(false)
async function allowInstall() {
  allowing.value = true
  noteResume('install')
  try {
    const yes = await installPermission.allow()
    install.value = yes ? 'on' : (await installPermission.state()) || install.value
    if (yes) setTimeout(() => stepId.value === 'install' && advance(), 700)
  } finally {
    clearResume()
    allowing.value = false
  }
}

const primaryLabel = computed(() => {
  if (stepId.value === LAST_ID) return t('onboarding.start')
  if (laterOnly.value) return t('onboarding.notNow')
  return t('onboarding.continue')
})

function go(to) {
  forward.value = to > at.value
  at.value = Math.max(0, Math.min(LAST.value, to))
}

function advance() {
  if (at.value < LAST.value) go(at.value + 1)
  else finish()
}

async function changeFolder() {
  picking.value = true
  try {
    await sm.pickDownloadFolder()
  } finally {
    picking.value = false
  }
}

async function finish() {
  ob.finish()
  // Straight into the one thing to do next: look for some music. Not on a
  // touch screen: its keyboard would come up over the first look at the app,
  // which a phone's apps open on Home.
  if (ui.isTouch.value) return
  await nextTick()
  ui.focusSearch()
}

// The step's main button ready for Enter, from a keyboard. Not on a touch
// screen, where a phone drew it ringed after every tap, as if picked out.
function focusPrimary() {
  if (ui.isTouch.value && !desktop.isTv) return
  primary.value?.focus()
}

function onKey(e) {
  if (e.key === 'Escape') {
    e.preventDefault()
    // A phone's back goes back a step, as back does; Escape on a computer
    // closes the welcome, as Escape does.
    if (desktop.isAndroid && at.value > 0 && at.value < LAST.value) go(at.value - 1)
    else finish()
  } else if (e.key === 'Tab') {
    trapTab(e, root.value)
  } else if (e.key === 'ArrowRight' && e.target === root.value) {
    advance()
  } else if (e.key === 'ArrowLeft' && e.target === root.value && at.value > 0 && at.value < LAST.value) {
    go(at.value - 1)
  }
  // Keys pressed here are for the welcome, not the player behind it. A
  // television's arrows go on to its remote's own (model/tvNav.js), which
  // keeps to the welcome while it is open.
  if (e.key !== 'F11' && !(desktop.isTv && e.key.startsWith('Arrow'))) e.stopPropagation()
}

watch(
  () => ob.show.value,
  async (open) => {
    if (!open) return
    at.value = 0
    await nextTick()
    focusPrimary()
  },
  // Loaded when it is first shown (App.vue), so already showing.
  { immediate: true }
)
watch(at, async () => {
  await nextTick()
  focusPrimary()
})
// Android closed Dannify on its page for updates: on again from that step,
// and on from it by itself once allowed.
if (ob.resumeAt) {
  let resumed = false
  watch(
    ids,
    (list) => {
      const found = list.indexOf(ob.resumeAt)
      if (resumed || found < 0) return
      resumed = true
      forward.value = true
      at.value = found
      if (ob.resumeAt === 'install' && install.value === 'on') setTimeout(() => stepId.value === 'install' && advance(), 900)
    },
    { immediate: true }
  )
}
</script>

<style scoped>
.ob-region {
  width: min(360px, 100%);
  height: 40px;
  margin-top: 20px;
  font-size: 14px;
}
.ob-day {
  display: flex;
  align-items: center;
  gap: 14px;
  width: min(360px, 100%);
  margin-top: 16px;
  padding: 14px 16px;
  border-radius: 16px;
  color: #fff;
  text-align: left;
  background:
    linear-gradient(180deg, rgb(0 0 0 / 0.1), rgb(0 0 0 / 0.45)),
    linear-gradient(130deg, var(--ob-a), var(--ob-b));
  box-shadow: 0 12px 30px rgb(0 0 0 / 0.22);
}
.ob-day-icon {
  display: grid;
  width: 40px;
  height: 40px;
  flex: none;
  place-items: center;
  border-radius: 12px;
  background: rgb(255 255 255 / 0.2);
}
.ob-day-label,
.ob-day-name,
.ob-day-date {
  display: block;
}
.ob-day-label {
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: rgb(255 255 255 / 0.8);
}
.ob-day-name {
  font-size: 15px;
  font-weight: 800;
}
.ob-day-date {
  font-size: 12.5px;
  color: rgb(255 255 255 / 0.85);
}
.ob {
  position: fixed;
  /* Below the title bar, which stays usable: the window can still be moved,
     minimised or closed while this is up. */
  /* Under the system's status bar too, in the Android app on a tablet. */
  inset: calc(var(--titlebar-h, 40px) + var(--inset-top, 0px)) 0 var(--inset-bottom, 0px) 0;
  z-index: 1050;
  overflow: hidden;
  background: rgb(var(--c-app));
  color: rgb(var(--c-fg));
}
/* Centred while it fits, scrollable when the window is short: auto margins
   never push the top out of reach the way centring alignment does. */
.ob-scroll {
  position: absolute;
  inset: 0;
  display: flex;
  overflow-y: auto;
  padding: 32px 24px;
}
.ob:focus {
  outline: none;
}
.ob-glow {
  position: absolute;
  inset: -30% -10% auto -10%;
  height: 90%;
  pointer-events: none;
  background:
    radial-gradient(40% 55% at 30% 30%, rgb(var(--c-accent) / 0.22), transparent 70%),
    radial-gradient(45% 50% at 78% 70%, rgb(var(--c-accent) / 0.1), transparent 70%);
  animation: ob-drift 14s ease-in-out infinite alternate;
}
@keyframes ob-drift {
  to {
    transform: translate3d(4%, 6%, 0) scale(1.05);
  }
}
.ob-skip {
  position: absolute;
  z-index: 1;
  top: 16px;
  right: 20px;
}
.ob-lang {
  position: absolute;
  z-index: 1;
  top: 16px;
  left: 20px;
  display: flex;
  align-items: center;
  gap: 8px;
  color: rgb(var(--c-fg) / 0.7);
}
.ob-lang .field-select {
  width: auto;
  max-width: 220px;
}
.ob-col {
  position: relative;
  display: flex;
  width: min(560px, 100%);
  margin: auto;
  flex-direction: column;
  align-items: stretch;
}
/* Every step as tall as the tallest, so Back and Continue stay put. */
.ob-step {
  display: flex;
  min-height: 430px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
}
.ob-logo {
  width: 84px;
  height: 84px;
  filter: drop-shadow(0 18px 36px rgb(var(--c-accent) / 0.35));
}
.ob-badge,
.ob-done {
  display: grid;
  width: 64px;
  height: 64px;
  place-items: center;
  border-radius: 20px;
  color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.12);
}
.ob-done {
  width: 76px;
  height: 76px;
  border-radius: 999px;
  color: rgb(var(--c-accent-fg));
  background: rgb(var(--c-accent));
  box-shadow: 0 16px 40px rgb(var(--c-accent) / 0.35);
  animation: ob-pop 0.5s cubic-bezier(0.34, 1.56, 0.64, 1);
}
@keyframes ob-pop {
  from {
    transform: scale(0.6);
    opacity: 0;
  }
}
.ob-title {
  margin-top: 22px;
  font-family: var(--font-display, theme('fontFamily.display'));
  font-size: 30px;
  font-weight: 800;
  letter-spacing: -0.02em;
  line-height: 1.15;
}
.ob-sub {
  margin-top: 10px;
  max-width: 440px;
  font-size: 14.5px;
  line-height: 1.55;
  color: rgb(var(--c-fg) / 0.66);
}
.ob-points {
  display: grid;
  width: 100%;
  margin-top: 22px;
  gap: 8px;
  text-align: left;
}
/* Room for two side by side: the six in three rows. */
@media (min-width: 720px) {
  .ob-points {
    grid-template-columns: 1fr 1fr;
  }
}
.ob-point {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid rgb(var(--c-tint) / 0.08);
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.035);
}
.ob-point-icon {
  display: grid;
  width: 38px;
  height: 38px;
  flex-shrink: 0;
  place-items: center;
  border-radius: 11px;
  color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.12);
}
.ob-point-title {
  display: block;
  font-size: 14px;
  font-weight: 650;
}
.ob-point-text {
  display: block;
  margin-top: 2px;
  font-size: 13px;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.ob-modes {
  display: inline-flex;
  margin-top: 24px;
  padding: 4px;
  gap: 4px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.06);
}
.ob-mode {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 34px;
  padding: 0 16px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.7);
  transition: background-color 0.15s, color 0.15s;
}
.ob-mode:hover {
  color: rgb(var(--c-fg));
}
.ob-mode.on {
  color: rgb(var(--c-accent-fg));
  background: rgb(var(--c-accent));
}
/* Four to a row: eight palettes as two even rows, not five and three. */
.ob-swatches {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  max-width: calc(4 * 86px + 3 * 12px);
  margin: 20px auto 0;
  gap: 12px;
}
.ob-swatch {
  display: flex;
  width: 86px;
  flex-direction: column;
  align-items: center;
  gap: 7px;
  padding: 8px 6px;
  border-radius: 14px;
  transition: background-color 0.15s;
}
.ob-swatch:hover {
  background: rgb(var(--c-tint) / 0.05);
}
.ob-swatch-fill {
  position: relative;
  display: block;
  width: 58px;
  height: 40px;
  border: 1px solid rgb(var(--c-tint) / 0.16);
  border-radius: 11px;
  transition: box-shadow 0.15s;
}
.ob-swatch.on .ob-swatch-fill {
  box-shadow: 0 0 0 2px rgb(var(--c-app)), 0 0 0 4px rgb(var(--c-accent));
}
.ob-swatch-dot {
  position: absolute;
  right: 7px;
  bottom: 7px;
  width: 14px;
  height: 14px;
  border-radius: 999px;
}
.ob-swatch-name {
  font-size: 12px;
  color: rgb(var(--c-fg) / 0.7);
}
.ob-folder {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 12px;
  margin-top: 26px;
  padding: 10px 10px 10px 16px;
  border: 1px solid rgb(var(--c-tint) / 0.1);
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.04);
  text-align: left;
}
.ob-folder-icon {
  flex-shrink: 0;
  color: rgb(var(--c-accent));
}
.ob-folder-path {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  font-size: 13.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
  direction: rtl;
  text-align: left;
}
.ob-switch {
  margin: 22px auto 0;
}
.ob-note {
  margin-top: 12px;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / var(--fg-50));
}
.ob-google {
  margin-top: 26px;
  gap: 8px;
}
.ob-signed {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-top: 26px;
  padding: 10px 16px;
  border-radius: 999px;
  font-size: 13.5px;
  font-weight: 600;
  color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.12);
}
.ob-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 30px;
}
.ob-dots {
  display: flex;
  gap: 6px;
}
.ob-dots span {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.18);
  transition: width 0.25s, background-color 0.25s;
}
.ob-dots span.past {
  background: rgb(var(--c-accent) / 0.5);
}
.ob-dots span.on {
  width: 22px;
  background: rgb(var(--c-accent));
}
.ob-nav {
  display: flex;
  gap: 8px;
}
.ob-primary {
  min-width: 140px;
  gap: 8px;
}

/* The overlay itself fades; the steps slide, in the direction travelled. */
.ob-enter-active,
.ob-leave-active {
  transition: opacity 0.3s ease;
}
.ob-enter-from,
.ob-leave-to {
  opacity: 0;
}
.ob-fwd-enter-active,
.ob-fwd-leave-active,
.ob-bck-enter-active,
.ob-bck-leave-active {
  transition: opacity 0.22s ease, transform 0.28s cubic-bezier(0.2, 0.8, 0.2, 1);
}
.ob-fwd-enter-from,
.ob-bck-leave-to {
  opacity: 0;
  transform: translateX(24px);
}
.ob-fwd-leave-to,
.ob-bck-enter-from {
  opacity: 0;
  transform: translateX(-24px);
}
@media (prefers-reduced-motion: reduce) {
  .ob-glow,
  .ob-done {
    animation: none;
  }
  .ob-fwd-enter-active,
  .ob-fwd-leave-active,
  .ob-bck-enter-active,
  .ob-bck-leave-active {
    transition: opacity 0.12s ease;
  }
  .ob-fwd-enter-from,
  .ob-fwd-leave-to,
  .ob-bck-enter-from,
  .ob-bck-leave-to {
    transform: none;
  }
}
@media (max-height: 660px) {
  .ob-scroll {
    padding: 20px 24px;
  }
  .ob-step {
    min-height: 0;
  }
  .ob-logo {
    width: 56px;
    height: 56px;
  }
  .ob-badge {
    width: 52px;
    height: 52px;
    border-radius: 16px;
  }
  .ob-done {
    width: 64px;
    height: 64px;
  }
  .ob-title {
    margin-top: 14px;
    font-size: 26px;
  }
  .ob-sub {
    margin-top: 6px;
  }
  .ob-points {
    margin-top: 16px;
    gap: 8px;
  }
  .ob-point {
    padding: 9px 12px;
  }
  .ob-point-icon {
    width: 32px;
    height: 32px;
    border-radius: 9px;
  }
  .ob-modes,
  .ob-folder,
  .ob-google,
  .ob-signed {
    margin-top: 18px;
  }
  .ob-foot {
    margin-top: 20px;
  }
}

/* A phone has no title bar over it: the whole screen, its top kept clear of
   the system's bar (the language and Skip under it, not behind it), and the
   way on in the same place at every step, at the foot, where a thumb is:
   each step centred on its own moved Back and Continue up and down. */
html.is-compact .ob {
  inset: 0;
}
/* The Android app has no title bar to leave room for: left dark, the band where
   one would be sat above the welcome with a line along its foot. */
html.is-android .ob {
  inset: 0 0 var(--inset-bottom, 0px) 0;
}
html.is-android .ob-skip,
html.is-android .ob-lang {
  top: calc(16px + var(--inset-top, 0px));
}
html.is-android .ob-scroll {
  padding-top: calc(32px + var(--inset-top, 0px));
}
html.is-compact .ob-skip,
html.is-compact .ob-lang {
  top: calc(10px + var(--inset-top, 0px));
}
html.is-compact .ob-skip {
  right: 12px;
}
html.is-compact .ob-lang {
  left: 16px;
}
html.is-compact .ob-scroll {
  padding: calc(64px + var(--inset-top, 0px)) 20px calc(16px + var(--inset-bottom, 0px));
}
html.is-compact .ob-col {
  min-height: 100%;
  margin: 0 auto;
}
html.is-compact .ob-step {
  flex: 1;
  min-height: 0;
}
html.is-compact .ob-foot {
  margin-top: 24px;
}
</style>
