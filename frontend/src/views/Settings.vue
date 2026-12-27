<template>
  <div class="setx-host">
  <div
    class="setx"
    :class="{
      'is-searching': searching,
      'is-phone-list': phoneList,
      'is-phone-pane': ui.isCompact.value && !phoneList,
      'is-phone-find': phoneFind,
    }"
  >
    <!-- The categories, the way a desktop app's settings have them: a column
         of its own, each with its colour, and the search at the top of it. -->
    <aside class="setx-side">
      <h1 class="setx-title">{{ t('settings.title') }}</h1>
      <label class="setx-search">
        <Icon icon="ph:magnifying-glass" class="setx-search-icon" />
        <input
          v-model="query"
          type="search"
          class="setx-search-field"
          :placeholder="t('settings.searchPlaceholder')"
          :aria-label="t('settings.searchPlaceholder')"
          spellcheck="false"
          @keydown.esc="query = ''"
        />
      </label>
      <!-- A phone: the two things most often changed, a tap away at the top,
           as Spotify has its own. -->
      <div v-if="phoneList" class="setx-quick">
        <button class="setx-qt press" @click="pickTheme">
          <Icon :icon="themeIcon" class="setx-qt-icon" />
          <span class="setx-qt-name">{{ t('settings.theme') }}</span>
          <span class="setx-qt-state">{{ themeName }}</span>
        </button>
        <button class="setx-qt press" :aria-pressed="listens.keeping.value" @click="listens.setKeeping(!listens.keeping.value)">
          <Icon :icon="listens.keeping.value ? 'ph:clock-counter-clockwise' : 'ph:eye-slash'" class="setx-qt-icon" />
          <span class="setx-qt-name">{{ t('settings.historyGroup') }}</span>
          <span class="setx-qt-state">{{ listens.keeping.value ? t('settings.quickOn') : t('settings.quickOff') }}</span>
        </button>
      </div>
      <nav class="setx-nav" :aria-label="t('settings.title')" @keydown="onNavKey">
        <template v-for="(p, i) in panes" :key="p.id">
        <!-- The categories in their groups, each group under its name. -->
        <p v-if="p.group && (i === 0 || panes[i - 1].group !== p.group)" class="setx-group">{{ t(p.group) }}</p>
        <button
          class="setx-cat"
          :class="{ 'is-active': pane === p.id && !searching, 'is-me': p.id === 'accounts' }"
          :title="t(p.label)"
          :aria-current="pane === p.id && !searching ? 'page' : undefined"
          :tabindex="pane === p.id ? 0 : -1"
          @click="pickPane(p.id)"
        >
          <!-- Accounts is who is signed in: their picture and name, the
               way a desktop's settings open on the person. -->
          <template v-if="p.id === 'accounts'">
            <span class="setx-me-pic">
              <img v-if="photo" :src="photo" alt="" referrerpolicy="no-referrer" @error="photoFailed = true" />
              <Icon v-else :icon="account.signedIn.value ? 'ph:user-fill' : 'ph:user-circle-plus-fill'" class="h-5 w-5" />
            </span>
            <span class="setx-me-text">
              <span class="setx-me-name">{{ meName }}</span>
              <span class="setx-me-sub" :class="{ 'is-invite': !account.signedIn.value }">{{ meSub }}</span>
            </span>
          </template>
          <template v-else>
            <span class="setx-tile" :style="{ '--tile': p.tone }"><Icon :icon="phoneList ? p.line : p.icon" class="setx-tile-icon" /></span>
            <span class="setx-cat-words">
              <span class="setx-cat-label">{{ t(p.label) }}</span>
              <!-- A phone's list says what is inside, Spotify's way. -->
              <span v-if="p.sub" class="setx-cat-sub">{{ p.sub.map((k) => t(k)).join(' • ') }}</span>
            </span>
          </template>
        </button>
        </template>
      </nav>
      <!-- The version, and whether there is a newer one: About in a glance. -->
      <button class="setx-ver" :class="{ 'is-new': updates.available.value }" :title="t('settings.about')" @click="pickPane('about')">
        <img src="../assets/dannify.svg" alt="" class="setx-ver-logo drag-none" />
        <span class="setx-ver-text">
          <span class="setx-ver-name">Dannify {{ appVersion }}</span>
          <span v-if="versionState" class="setx-ver-state"><i class="setx-ver-dot" />{{ versionState }}</span>
        </span>
      </button>
      <button v-if="phoneList && account.signedIn.value" class="setx-signout press" :disabled="account.busy.value" @click="askSignOut">
        {{ t('account.signOut') }}
      </button>
    </aside>

    <div class="setx-main settings">
      <!-- The narrow column has no room for the search: it sits here then. -->
      <label class="setx-search setx-search-top">
        <Icon icon="ph:magnifying-glass" class="setx-search-icon" />
        <input
          ref="findEl"
          v-model="query"
          type="search"
          class="setx-search-field"
          :placeholder="t('settings.searchPlaceholder')"
          :aria-label="t('settings.searchPlaceholder')"
          spellcheck="false"
          @keydown.esc="query = ''"
        />
      </label>
      <header ref="headEl" class="setx-head" :style="{ '--tone': searching ? 'var(--c-accent)' : current.tone }">
        <template v-if="!searching">
          <span class="setx-tile is-big" :style="{ '--tile': current.tone }">
            <Icon :icon="current.icon" class="h-6 w-6" />
          </span>
          <div class="min-w-0">
            <h2 class="setx-head-title">{{ t(current.label) }}</h2>
            <p class="setx-head-text">{{ t(current.text) }}</p>
          </div>
        </template>
        <div v-else class="min-w-0">
          <h2 class="setx-head-title">{{ t('settings.searchResults', { query: query.trim() }) }}</h2>
          <p class="setx-head-text">{{ t('settings.searchResultsText', { count: matches }) }}</p>
        </div>
        <transition name="fade">
          <span v-if="showSaved" class="pill-accent setx-saved h-7 px-3 text-xs">
            <Icon icon="ph:check-bold" class="h-3.5 w-3.5" />
            {{ t('settings.saved') }}
          </span>
        </transition>
      </header>

      <div ref="paneEl" class="set-pane">
        <p v-if="searching && !matches" class="set-empty">
          {{ t('settings.noMatches', { query: query.trim() }) }}
        </p>
        <p v-else-if="phoneFind && !searching" class="set-empty">{{ t('settings.typeToFind') }}</p>

        <!-- Accounts: your Dannify profile, then what Dannify is connected to -->
        <SettingsProfile v-if="has('accounts')" v-show="showPane('accounts')" :style="paneStyle('accounts')" @vue:updated="onSectionUpdated" />
        <SettingsAccount v-if="has('accounts')" v-show="showPane('accounts')" :style="paneStyle('accounts')" @vue:updated="onSectionUpdated" />
        <SettingsListenBrainz v-if="has('accounts')" v-show="showPane('accounts')" :style="paneStyle('accounts')" @vue:updated="onSectionUpdated" />
        <!-- Your devices: this one's name, the others, adding one -->
        <SettingsDevices v-if="has('devices')" v-show="showPane('devices')" class="is-pane-named" :style="paneStyle('devices')" @vue:updated="onSectionUpdated" />

        <!-- General: the language, then the system (closing to the tray,
             starting at login, shortcuts) -->
        <SettingsLanguage v-if="has('general')" v-show="showPane('general')" :style="paneStyle('general')" @vue:updated="onSectionUpdated" />
        <SettingsTour v-if="has('general')" v-show="showPane('general')" :style="paneStyle('general')" @vue:updated="onSectionUpdated" />
        <SettingsSystem v-if="desktop.isDesktop && has('general')" v-show="showPane('general')" :style="paneStyle('general')" @vue:updated="onSectionUpdated" />

        <!-- Appearance -->
        <SettingsAppearance v-if="has('appearance')" v-show="showPane('appearance')" class="is-pane-named" :style="paneStyle('appearance')" @vue:updated="onSectionUpdated" />
        <!-- Special days -->
        <SettingsSpecialDays v-if="has('days')" v-show="showPane('days')" class="is-pane-named" :style="paneStyle('days')" @vue:updated="onSectionUpdated" />

        <!-- Playback -->
        <SettingsPlayback v-if="has('playback')" v-show="showPane('playback')" class="is-pane-named" :style="paneStyle('playback')" @vue:updated="onSectionUpdated" />

        <!-- Sound: loudness, equalizer, balance, output -->
        <SettingsSound v-if="has('sound')" v-show="showPane('sound')" class="is-pane-named" :style="paneStyle('sound')" @vue:updated="onSectionUpdated" />

        <!-- What the app remembers of what was played -->
        <SettingsHistory v-if="has('playback')" v-show="showPane('playback')" :style="paneStyle('playback')" @vue:updated="onSectionUpdated" />

        <!-- Library -->
        <!-- Where the songs are kept, and in what folders: a computer's to
             choose; on a phone they are kept in the app's own place. -->
        <SettingsLibrary v-if="!desktop.isAndroid && has('library')" v-show="showPane('library')" :style="paneStyle('library')" @vue:updated="onSectionUpdated" />

        <!-- Downloads. How a saved song is kept is the app's business, not a
             setting or something to explain: format, quality and playlist
             files are not offered. -->
        <SettingsDownloads v-if="has('library')" v-show="showPane('library')" :style="paneStyle('library')" @vue:updated="onSectionUpdated" />

        <!-- Storage -->
        <SettingsStorage v-if="has('library')" v-show="showPane('library')" :style="paneStyle('library')" @vue:updated="onSectionUpdated" />

        <!-- Lyrics -->
        <SettingsLyrics v-if="has('lyrics')" v-show="showPane('lyrics')" class="is-pane-named" :style="paneStyle('lyrics')" @vue:updated="onSectionUpdated" />

        <!-- Support -->
        <SettingsSupport v-if="has('support')" v-show="showPane('support')" class="is-pane-named" :style="paneStyle('support')" @vue:updated="onSectionUpdated" />

        <!-- About -->
        <SettingsAbout v-if="has('about')" v-show="showPane('about')" class="is-pane-named" :style="paneStyle('about')" @vue:updated="onSectionUpdated" />
      </div>
    </div>
  </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onUpdated, onBeforeUnmount, nextTick, provide, reactive, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Icon } from '@iconify/vue'
import { useSettingsManager } from '/src/model/settings'
import { useTheme } from '/src/model/theme'
import { useUi } from '/src/model/ui'
import { useUpdates } from '/src/model/updates'
import { useAccount } from '/src/model/account'
import { appVersion } from '/src/model/api'
import { desktop } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'
import { STORAGE_INFO, createStorageInfo } from '/src/components/settings/storageInfo'
import { useListens } from '/src/model/listens'
import { openContextMenu } from '/src/model/contextMenu'
import { confirmDialog } from '/src/model/dialog'
import '/src/components/settings/settings.css'
// One component per section; each one's root is its <section>, which the
// search below looks through.
import SettingsAccount from '/src/components/settings/SettingsAccount.vue'
import SettingsProfile from '/src/components/settings/SettingsProfile.vue'
import SettingsListenBrainz from '/src/components/settings/SettingsListenBrainz.vue'
import SettingsDevices from '/src/components/settings/SettingsDevices.vue'
import SettingsAppearance from '/src/components/settings/SettingsAppearance.vue'
import SettingsSpecialDays from '/src/components/settings/SettingsSpecialDays.vue'
import SettingsLanguage from '/src/components/settings/SettingsLanguage.vue'
import SettingsTour from '/src/components/settings/SettingsTour.vue'
import SettingsSystem from '/src/components/settings/SettingsSystem.vue'
import SettingsPlayback from '/src/components/settings/SettingsPlayback.vue'
import SettingsSound from '/src/components/settings/SettingsSound.vue'
import SettingsHistory from '/src/components/settings/SettingsHistory.vue'
import SettingsLibrary from '/src/components/settings/SettingsLibrary.vue'
import SettingsDownloads from '/src/components/settings/SettingsDownloads.vue'
import SettingsStorage from '/src/components/settings/SettingsStorage.vue'
import SettingsLyrics from '/src/components/settings/SettingsLyrics.vue'
import SettingsSupport from '/src/components/settings/SettingsSupport.vue'
import SettingsAbout from '/src/components/settings/SettingsAbout.vue'

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()
const sm = useSettingsManager()
const theme = useTheme()
const ui = useUi()
const updates = useUpdates()
const account = useAccount()
const listens = useListens()

// The categories, in the order they are looked for. Each has a colour of its
// own, so the column can be read at a glance, and its rows wear it.
const ALL_PANES = [
  { id: 'accounts', label: 'settings.paneAccounts', text: 'settings.paneAccountsText', icon: 'ph:user-circle-fill', tone: '59 130 246' },
  { id: 'devices', sub: ['devices.settings.name', 'devices.add'], label: 'devices.title', text: 'devices.settings.paneText', icon: 'ph:devices-fill', line: 'ph:devices', tone: '16 185 129' },
  { id: 'general', sub: ['settings.language', 'tour.sectionTitle'], group: 'settings.navApp', label: 'settings.paneGeneral', text: 'settings.paneGeneralText', icon: 'ph:gear-six-fill', line: 'ph:gear-six', tone: '107 114 128' },
  { id: 'appearance', sub: ['settings.theme', 'settings.palette', 'settings.font'], group: 'settings.navApp', label: 'settings.appearance', text: 'settings.paneAppearanceText', icon: 'ph:palette-fill', line: 'ph:palette', tone: '168 85 247' },
  { id: 'days', sub: ['settings.region', 'settings.comingUp'], group: 'settings.navApp', label: 'settings.specialDays', text: 'settings.paneDaysText', icon: 'ph:confetti-fill', line: 'ph:confetti', tone: '249 115 22' },
  { id: 'playback', sub: ['settings.crossfade', 'settings.gapless', 'settings.listenHistory'], group: 'settings.navListening', label: 'settings.playback', text: 'settings.panePlaybackText', icon: 'ph:play-circle-fill', line: 'ph:play-circle', tone: '34 197 94' },
  { id: 'sound', sub: ['settings.equalizer', 'settings.volumeLevel', 'settings.balance'], group: 'settings.navListening', label: 'settings.paneSound', text: 'settings.paneSoundText', icon: 'ph:speaker-hifi-fill', line: 'ph:speaker-hifi', tone: '6 182 212' },
  { id: 'lyrics', sub: ['settings.wordByWord', 'settings.downloadLyrics'], group: 'settings.navListening', label: 'settings.lyricsGroup', text: 'settings.paneLyricsText', icon: 'ph:microphone-stage-fill', line: 'ph:microphone-stage', tone: '236 72 153' },
  { id: 'library', sub: ['settings.parallelDownloads', 'settings.storage'], group: 'settings.navListening', label: 'settings.paneLibrary', text: 'settings.paneLibraryText', icon: 'ph:folders-fill', line: 'ph:folders', tone: '234 179 8' },
  { id: 'support', sub: ['support.title', 'support.shareTitle'], group: 'settings.navDannify', label: 'settings.paneSupport', text: 'settings.paneSupportText', icon: 'ph:hand-heart-fill', line: 'ph:hand-heart', tone: '244 63 94' },
  { id: 'about', sub: ['update.title', 'problems.title'], group: 'settings.navDannify', label: 'settings.about', text: 'settings.paneAboutText', icon: 'ph:info-fill', line: 'ph:info', tone: '99 102 241' },
]
const panes = computed(() => ALL_PANES)
// A section in its pane's colour, and under its pane's name when a search
// gathers rows from all of them (unless it is named like its pane:
// is-pane-named).
function paneStyle(id) {
  const p = ALL_PANES.find((x) => x.id === id)
  return { '--tone': p.tone, '--pane-name': JSON.stringify(t(p.label)) }
}

// Who you are, at the top of the column: your Dannify profile, the Google
// account's name and picture standing in until it has its own.
const photoFailed = ref(false)
const photo = computed(() => (!photoFailed.value && account.displayPhoto.value) || '')
watch(() => account.displayPhoto.value, () => (photoFailed.value = false))
const meName = computed(() =>
  account.displayName.value || (account.signedIn.value ? t('account.connected') : t('profile.you'))
)
const meSub = computed(() => (account.signedIn.value ? t('settings.youtubeMusic') : t('profile.edit')))

// Where the version stands, under it.
const versionState = computed(() => {
  if (updates.ready.value) return t('update.installNow')
  if (updates.available.value) return t('update.available', { version: updates.info.value.version })
  if (updates.checking.value) return t('update.checking')
  return updates.checkedOk.value && !updates.lastError.value ? t('settings.upToDate') : ''
})

const PANE_KEY = 'dn.settingsPane'
function storedPane() {
  try {
    return localStorage.getItem(PANE_KEY)
  } catch {
    return null
  }
}
function known(id) {
  return panes.value.some((p) => p.id === id)
}
// A link can name the pane to open (?pane=playback): the sound panel's
// "More settings", the account button.
const pane = ref(known(route.query.pane) ? route.query.pane : known(storedPane()) ? storedPane() : 'accounts')
watch(
  () => route.query.pane,
  (id) => {
    if (known(id)) pickPane(id)
  }
)
const current = computed(() => panes.value.find((p) => p.id === pane.value) || panes.value[0])

// Only the pane on screen is built when Settings opens; the others follow in
// the moments the computer has nothing else to do, one at a time, and a
// search builds them all at once. Building all fifteen up front held a slow
// laptop for the best part of half a second.
const built = reactive(new Set([pane.value]))
function has(id) {
  return searching.value || built.has(id)
}
watch(pane, (id) => built.add(id))
let idleId = 0
const idle = typeof requestIdleCallback === 'function' ? requestIdleCallback : (fn) => setTimeout(fn, 120)
const unidle = typeof cancelIdleCallback === 'function' ? cancelIdleCallback : clearTimeout
function buildRest() {
  const next = panes.value.map((p) => p.id).find((id) => !built.has(id))
  if (!next) return
  idleId = idle(
    () => {
      built.add(next)
      buildRest()
    },
    { timeout: 2000 }
  )
}
onMounted(() => {
  idleId = setTimeout(buildRest, 400)
})
onBeforeUnmount(() => {
  clearTimeout(idleId)
  unidle(idleId)
})

// ----- Search -------------------------------------------------------------
// Typing looks through every pane at once and keeps only the rows that
// mention it, by name or by description.
const query = ref('')
const searching = computed(() => query.value.trim().length > 0)
const matches = ref(0)
const paneEl = ref(null)

function showPane(id) {
  if (phoneFind.value && !searching.value) return false
  return searching.value || pane.value === id
}
function pickPane(id) {
  query.value = ''
  pane.value = id
  // The address follows, so a link to the pane it names (the sound panel's
  // "More settings") still opens it after another pane was picked here. On
  // a phone the pane is a page of its own, and back is the list again.
  if (route.query.pane !== id) {
    if (ui.isCompact.value) router.push({ query: { ...route.query, pane: id } })
    else router.replace({ query: { ...route.query, pane: id } })
  }
}

// A phone: the sections as a list, named, a finger's height each; one
// picked is a page of its own, and back is the list. (A computer has both
// side by side.)
// Looking through Settings on a phone: the top bar's search opened it
// (?find=1, so back closes it), or words are typed.
const phoneFind = computed(() => ui.isCompact.value && (route.query.find === '1' || searching.value))
const phoneList = computed(() => ui.isCompact.value && !route.query.pane && !phoneFind.value)
const findEl = ref(null)
watch(
  phoneFind,
  async (on) => {
    if (on) {
      await nextTick()
      findEl.value?.focus()
    } else if (ui.isCompact.value) query.value = ''
  },
  { immediate: true }
)

// The quick tiles: the theme, chosen from a sheet; the listening history,
// on and off at a tap.
const THEME_ICON = { system: 'ph:circle-half', dark: 'ph:moon', light: 'ph:sun' }
const THEME_WORD = { system: 'settings.themeSystem', dark: 'settings.themeDark', light: 'settings.themeLight' }
const themeIcon = computed(() => THEME_ICON[theme.preference.value] || THEME_ICON.system)
const themeName = computed(() => t(THEME_WORD[theme.preference.value] || THEME_WORD.system))
function pickTheme(e) {
  openContextMenu(
    e,
    ['system', 'dark', 'light'].map((id) => ({
      label: t(THEME_WORD[id]),
      icon: THEME_ICON[id],
      checked: theme.preference.value === id,
      action: () => theme.setPreference(id),
    }))
  )
}

// Signing out, asked first: at the foot of a list, a finger finds it by
// accident.
async function askSignOut() {
  const ok = await confirmDialog({
    title: t('account.signOutAsk'),
    // The songs liked in Dannify stay (model/account.js): said so.
    message: t('profile.signOutAskText'),
    confirmText: t('account.signOut'),
    icon: 'ph:sign-out',
  })
  if (ok) account.signOut()
}
watch(
  [phoneList, phoneFind, () => current.value && current.value.id, () => ui.isCompact.value],
  () => {
    if (!ui.isCompact.value) return
    ui.pageTitle.value = phoneList.value || phoneFind.value ? t('settings.title') : t(current.value.label)
  },
  { immediate: true }
)

// Up and down move through the categories, the way a list does.
function onNavKey(e) {
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
  if (!step && e.key !== 'Home' && e.key !== 'End') return
  e.preventDefault()
  const list = panes.value
  const at = list.findIndex((p) => p.id === pane.value)
  const to = e.key === 'Home' ? 0 : e.key === 'End' ? list.length - 1 : (at + step + list.length) % list.length
  const nav = e.currentTarget
  pickPane(list[to].id)
  nextTick(() => nav.querySelectorAll('.setx-cat')[to]?.focus())
}

// A new pane comes in rather than snapping in, from its top.
const headEl = ref(null)
function scrollerOf(el) {
  for (let node = el && el.parentElement; node; node = node.parentElement) {
    const y = getComputedStyle(node).overflowY
    if ((y === 'auto' || y === 'scroll') && node.scrollHeight > node.clientHeight) return node
  }
  return null
}
watch(pane, async () => {
  await nextTick()
  const scroller = scrollerOf(paneEl.value)
  if (scroller && scroller.scrollTop > 0) scroller.scrollTop = 0
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const frames = [
    { opacity: 0, transform: 'translateY(10px)' },
    { opacity: 1, transform: 'none' },
  ]
  for (const [el, delay] of [
    [headEl.value, 0],
    [paneEl.value, 40],
  ]) {
    if (el && el.animate) el.animate(frames, { duration: 260, delay, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)', fill: 'backwards' })
  }
})

// What a search found, marked where it was found. A highlight, not changed
// markup: the rows are the sections' own.
const HIT = 'settings-hit'
function markHits(words) {
  if (typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight === 'undefined') return
  CSS.highlights.delete(HIT)
  const root = paneEl.value
  if (!root || !words.length) return
  const ranges = []
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const host = node.parentElement
    if (!host || !host.closest('.row-label, .row-hint, .group-title') || host.closest('[hidden]')) continue
    const text = node.data.toLowerCase()
    for (const word of words) {
      for (let at = text.indexOf(word); at !== -1; at = text.indexOf(word, at + word.length)) {
        const range = new Range()
        range.setStart(node, at)
        range.setEnd(node, Math.min(at + word.length, node.length))
        ranges.push(range)
      }
    }
  }
  if (ranges.length) CSS.highlights.set(HIT, new Highlight(...ranges))
}
onBeforeUnmount(() => markHits([]))

function foldText(text) {
  return String(text || '')
    .normalize('NFKD')
    .replace(/\p{M}+/gu, '')
    .toLowerCase()
}

async function filterRows() {
  await nextTick()
  const root = paneEl.value
  if (!root) return
  const words = foldText(query.value).split(/\s+/).filter(Boolean)
  let shown = 0
  for (const section of root.querySelectorAll(':scope > section')) {
    const title = foldText((section.querySelector('.group-title') || {}).textContent)
    let visible = 0
    for (const row of section.querySelectorAll(':scope > .row, :scope > .up-notes, :scope > .up-flow')) {
      const text = `${title} ${foldText(row.textContent)}`
      const hit = !words.length || words.every((w) => text.includes(w))
      row.hidden = !hit
      if (hit) visible++
    }
    section.hidden = words.length > 0 && visible === 0
    shown += visible
  }
  matches.value = shown
  markHits(words)
}
watch(query, filterRows)
onUpdated(() => {
  if (searching.value) filterRows()
})
// The sections draw themselves: a row that appears in one (the storage
// figures arriving, say) is filtered like the rest.
function onSectionUpdated() {
  if (searching.value) filterRows()
}

watch(pane, (id) => {
  try {
    localStorage.setItem(PANE_KEY, id)
  } catch {
    // storage blocked: the choice just won't survive a restart
  }
})

// Opening Settings answers the question its column shows, if nothing has
// yet: the answer is kept a while, so this asks no one twice.
if (!updates.checkedOk.value && !updates.checking.value) updates.check(false)


// Flash a "Saved" pill whenever any setting is persisted.
const showSaved = ref(false)
let savedTimer = null
function flashSaved() {
  showSaved.value = true
  clearTimeout(savedTimer)
  savedTimer = setTimeout(() => (showSaved.value = false), 1800)
}
watch(() => sm.lastSaved.value, flashSaved)
watch([() => theme.preference.value, () => locale.value, () => ui.autoOpenLyrics.value], flashSaved)

// ----- Storage --------------------------------------------------------------
// Measured when its pane is opened, not on every visit to Settings: it walks
// the whole music folder. The folder and storage rows share what was found.
const storageInfo = createStorageInfo()
provide(STORAGE_INFO, storageInfo)
watch(
  () => pane.value === 'library' || searching.value,
  (need) => {
    if (need && !storageInfo.storage.value) storageInfo.load()
  },
  { immediate: true }
)
</script>

<style scoped>
/* Two columns that each keep their place: the categories stay put while a
   long pane scrolls. Sized by the room the page really has, not the window:
   the sidebar takes its share first. The host is what is measured; a grid
   cannot ask its own width. */
.setx-host {
  container-type: inline-size;
  min-height: 100%;
}
.setx {
  --side: 252px;
  display: grid;
  grid-template-columns: var(--side) minmax(0, 1fr);
  align-items: start;
  min-height: 100%;
}
.setx-side {
  position: sticky;
  top: var(--sticky-top, 0px);
  display: flex;
  flex-direction: column;
  gap: 14px;
  /* As tall as the room under the title bar and above the player, and
     scrolling on its own past that: on a small window its foot (Support,
     About, the version) was out of reach below the edge. */
  max-height: calc(100vh - var(--titlebar-h, 44px) - var(--player-h, 84px) - var(--player-band, 0px));
  overflow-y: auto;
  scrollbar-width: thin;
  scrollbar-color: transparent transparent;
  padding: 26px 14px 18px 18px;
}
.setx-side:hover {
  scrollbar-color: rgb(var(--c-tint) / 0.22) transparent;
}
.setx-title {
  padding: 0 6px;
  font-size: 26px;
  font-weight: 800;
  letter-spacing: -0.02em;
}
.setx-search {
  position: relative;
  display: block;
}
.setx-search-icon {
  position: absolute;
  left: 10px;
  top: 50%;
  width: 15px;
  height: 15px;
  transform: translateY(-50%);
  color: rgb(var(--c-fg) / var(--fg-45));
  pointer-events: none;
}
.setx-search-field {
  width: 100%;
  height: 34px;
  text-overflow: ellipsis;
  padding: 0 10px 0 32px;
  border-radius: 9px;
  border: 1px solid rgb(var(--c-tint) / 0.1);
  background: rgb(var(--c-tint) / 0.06);
  font-size: 13px;
  color: rgb(var(--c-fg));
  outline: none;
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease;
}
.setx-search-field:focus {
  border-color: rgb(var(--c-accent) / 0.7);
  background: rgb(var(--c-tint) / 0.03);
}
.setx-nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.setx-group {
  margin: 12px 0 4px;
  padding: 0 10px;
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: rgb(var(--c-fg) / var(--fg-45));
}
.setx-cat {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 40px;
  padding: 6px 10px;
  border-radius: 10px;
  font-size: 14px;
  font-weight: 600;
  text-align: left;
  color: rgb(var(--c-fg) / 0.78);
  transition:
    background-color 0.12s ease,
    color 0.12s ease;
}
.setx-cat:hover {
  background: rgb(var(--c-tint) / 0.06);
  color: rgb(var(--c-fg));
}
.setx-cat.is-active {
  background: rgb(var(--c-tint) / 0.11);
  color: rgb(var(--c-fg));
}
.setx-cat:focus-visible {
  outline: 2px solid rgb(var(--c-accent));
  outline-offset: -2px;
}
/* The person, first: a card of their own above the categories. */
.setx-cat.is-me {
  gap: 12px;
  margin-bottom: 8px;
  padding: 10px;
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.05);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.06);
}
.setx-cat.is-me:hover {
  background: rgb(var(--c-tint) / 0.08);
}
.setx-cat.is-me.is-active {
  background: rgb(var(--c-tint) / 0.12);
  box-shadow: inset 0 0 0 1px rgb(59 130 246 / 0.45);
}
.setx-me-pic {
  display: grid;
  flex: none;
  place-items: center;
  width: 40px;
  height: 40px;
  overflow: hidden;
  border-radius: 999px;
  color: #fff;
  background: linear-gradient(160deg, rgb(96 165 250), rgb(37 99 235));
}
.setx-me-pic img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.setx-me-text {
  display: grid;
  min-width: 0;
  line-height: 1.3;
}
.setx-me-name,
.setx-me-sub {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.setx-me-name {
  font-size: 14px;
  font-weight: 700;
  color: rgb(var(--c-fg));
}
.setx-me-sub {
  font-size: 12px;
  font-weight: 500;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.setx-me-sub.is-invite {
  font-weight: 700;
  color: rgb(var(--c-accent));
}
/* The version, at the foot of the column. */
.setx-ver {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 4px;
  padding: 8px 10px;
  border-radius: 12px;
  text-align: left;
  background: rgb(var(--c-tint) / 0.04);
  transition: background-color 0.15s ease;
}
.setx-ver:hover {
  background: rgb(var(--c-tint) / 0.08);
}
.setx-ver:focus-visible {
  outline: 2px solid rgb(var(--c-accent));
  outline-offset: -2px;
}
.setx-ver-logo {
  width: 28px;
  height: 28px;
  flex: none;
}
.setx-ver-text {
  display: grid;
  min-width: 0;
  gap: 1px;
}
.setx-ver-name {
  font-size: 12.5px;
  font-weight: 700;
}
.setx-ver-state {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  overflow: hidden;
  font-size: 11.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.setx-ver-dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 999px;
  background: rgb(34 197 94);
}
.setx-ver.is-new .setx-ver-state {
  font-weight: 700;
  color: rgb(var(--c-accent));
}
.setx-ver.is-new .setx-ver-dot {
  background: rgb(var(--c-accent));
  animation: setx-ping 1.8s ease-out 5;
}
@keyframes setx-ping {
  0% {
    box-shadow: 0 0 0 0 rgb(var(--c-accent) / 0.55);
  }
  100% {
    box-shadow: 0 0 0 7px rgb(var(--c-accent) / 0);
  }
}
@media (prefers-reduced-motion: reduce) {
  .setx-ver.is-new .setx-ver-dot {
    animation: none;
  }
}
.is-searching .setx-cat {
  opacity: 0.55;
}
/* Two lines before it is cut: "Bibliothek und Downloads" read
   "Bibliothek und Downlo…". */
.setx-cat-label {
  display: -webkit-box;
  min-width: 0;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-height: 1.25;
}
/* A small coloured square with the category's mark in white. */
.setx-tile {
  display: grid;
  flex: none;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  color: #fff;
  background: linear-gradient(160deg, rgb(var(--tile) / 0.92), rgb(var(--tile)));
  box-shadow: inset 0 0 0 1px rgb(255 255 255 / 0.12);
}
.setx-tile-icon {
  width: 16px;
  height: 16px;
}
.setx-tile.is-big {
  width: 48px;
  height: 48px;
  border-radius: 12px;
}

.setx-main {
  min-width: 0;
  max-width: 900px;
  padding: 26px clamp(18px, 3.4cqi, 40px) 56px;
}
/* The pane's header: its colour rising from one corner and glowing softly
   in the other, the square lit from below. */
.setx-head {
  position: relative;
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 26px;
  padding: 20px 22px;
  overflow: hidden;
  border-radius: 20px;
  background:
    radial-gradient(120% 190% at 0% 0%, rgb(var(--tone) / 0.28), transparent 62%),
    radial-gradient(45% 140% at 100% 100%, rgb(var(--tone) / 0.16), transparent 70%),
    rgb(var(--c-tint) / 0.035);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.07);
  isolation: isolate;
}
[data-mode='light'] .setx-head {
  background:
    radial-gradient(120% 190% at 0% 0%, rgb(var(--tone) / 0.2), transparent 62%),
    radial-gradient(45% 140% at 100% 100%, rgb(var(--tone) / 0.12), transparent 70%),
    rgb(var(--c-raised));
}
.setx-head .setx-tile.is-big {
  width: 56px;
  height: 56px;
  border-radius: 16px;
  box-shadow:
    0 10px 26px rgb(var(--tone) / 0.42),
    inset 0 0 0 1px rgb(255 255 255 / 0.14);
}
.setx-head-title {
  font-size: 24px;
  font-weight: 800;
  letter-spacing: -0.015em;
}
.setx-head-text {
  margin-top: 2px;
  font-size: 13px;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.setx-saved {
  margin-left: auto;
  flex: none;
}
.set-pane {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 26px;
}
.set-empty {
  padding: 28px 4px;
  font-size: 14px;
  color: rgb(var(--c-fg) / var(--fg-60));
}
/* A row or a group the search left out. `hidden` alone loses to the display
   the rows set for themselves. */
.set-pane :deep([hidden]) {
  display: none !important;
}

.setx-search-top {
  display: none;
}
/* Little room: the column keeps its colours and drops its words, rather
   than lying down as a row of tabs that wraps like a web page's. */
@container (max-width: 760px) {
  .setx {
    --side: 64px;
  }
  .setx-side {
    align-items: center;
    padding: 18px 8px;
  }
  .setx-side .setx-title,
  .setx-side .setx-search,
  .setx-group,
  .setx-cat-label,
  .setx-me-text,
  .setx-ver-text {
    display: none;
  }
  .setx-cat.is-me {
    padding: 4px;
    background: none;
    box-shadow: none;
  }
  .setx-cat.is-me.is-active .setx-me-pic {
    box-shadow: 0 0 0 2px rgb(var(--c-accent));
  }
  .setx-me-pic {
    width: 34px;
    height: 34px;
  }
  .setx-ver {
    padding: 6px;
    background: none;
  }
  .setx-head {
    padding: 16px;
  }
  .setx-head .setx-tile.is-big {
    width: 46px;
    height: 46px;
  }
  .setx-cat {
    justify-content: center;
    padding: 7px;
  }
  .setx-tile {
    width: 30px;
    height: 30px;
  }
  .setx-search-top {
    display: block;
    margin-bottom: 18px;
  }
}
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}

/* --- A phone ---------------------------------------------------------------------
   The list: every section named, 56 px a row, the whole width; the search
   at its top. A section: the whole width, under the top bar's back. */
.setx.is-phone-list,
.setx.is-phone-pane {
  grid-template-columns: minmax(0, 1fr);
}
.setx.is-phone-list .setx-main,
.setx.is-phone-pane .setx-side {
  display: none;
}
.setx.is-phone-list .setx-side {
  position: static;
  align-items: stretch;
  gap: 10px;
  max-height: none;
  overflow: visible;
  padding: 8px 16px 24px;
}
.setx.is-phone-list .setx-title,
.setx.is-phone-list .setx-search,
.setx.is-phone-list .setx-me-text,
.setx.is-phone-list .setx-ver-text {
  display: block;
}
.setx.is-phone-list .setx-group,
.setx.is-phone-list .setx-title,
.setx.is-phone-list .setx-search {
  display: none !important;
}
.setx.is-phone-list .setx-cat-label {
  display: inline;
}
.setx.is-phone-list .setx-me-text {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
}
.setx.is-phone-list .setx-cat {
  color: rgb(var(--c-fg));
  justify-content: flex-start;
  gap: 18px;
  min-height: 60px;
  padding: 8px 4px;
  border-radius: 10px;
  font-size: 16px;
}
/* Spotify's list: a plain line icon in the text's colour, no coloured tile. */
.setx.is-phone-list .setx-tile {
  width: 28px;
  height: 28px;
  background: none;
  box-shadow: none;
  color: rgb(var(--c-fg) / 0.92);
}
.setx.is-phone-list .setx-tile-icon {
  width: 26px;
  height: 26px;
}
/* You, as a row of the list: no card around it. */
.setx.is-phone-list .setx-cat.is-me {
  margin-bottom: 2px;
  padding: 8px 4px;
  gap: 14px;
  background: transparent;
  box-shadow: none;
}
.setx.is-phone-list .setx-me-pic {
  width: 44px;
  height: 44px;
}
.setx.is-phone-list .setx-ver {
  justify-content: center;
  margin-top: 12px;
  padding: 10px 12px;
}
.setx.is-phone-list .setx-ver-logo {
  width: 28px;
  height: 28px;
}
/* The quick tiles: two, side by side, as Spotify's. */
.setx-quick {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 6px;
}
.setx-qt {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  min-height: 84px;
  padding: 12px 8px;
  border-radius: 10px;
  background: rgb(var(--c-tint) / 0.08);
  text-align: center;
}
.setx-qt[aria-pressed='false'] .setx-qt-icon {
  color: rgb(var(--c-fg) / 0.6);
}
.setx-qt-icon {
  width: 26px;
  height: 26px;
  margin-bottom: 2px;
}
.setx-qt-name {
  font-size: 13.5px;
  font-weight: 700;
}
.setx-qt-state {
  font-size: 12px;
  color: rgb(var(--c-fg) / 0.6);
}
/* Sign out, a pill in the middle at the foot. */
.setx-signout {
  align-self: center;
  margin-top: 6px;
  padding: 10px 22px;
  border-radius: 999px;
  background: rgb(var(--c-fg));
  color: rgb(var(--c-panel));
  font-size: 14px;
  font-weight: 700;
}
.setx-signout:disabled {
  opacity: 0.5;
}
.setx.is-phone-list .setx-cat.is-active {
  background: transparent;
}
.setx.is-phone-pane .setx-main {
  max-width: none;
  padding: 4px 16px 32px;
}
.setx.is-phone-pane .setx-search-top {
  display: none;
}
/* Looking through Settings: the field stays at the top as words are typed
   (it went away at the first letter, and the keyboard with it). */
.setx.is-phone-find .setx-search-top {
  display: flex;
  position: sticky;
  top: 0;
  z-index: 2;
  margin-bottom: 8px;
}
.setx-cat-words {
  display: contents;
}
.setx-cat-sub {
  display: none;
}
.setx.is-phone-list .setx-cat-words {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  min-width: 0;
  gap: 1px;
}
.setx.is-phone-list .setx-cat-sub {
  display: block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  font-weight: 500;
  color: rgb(var(--c-fg) / 0.55);
}
/* A phone's section, Spotify's way: the top bar names it, so no card for
   its name; the groups under bold headings; each setting a plain row, its
   words and its switch, a hairline between, no tile and no panel. */
.setx.is-phone-pane .setx-head {
  display: none;
}
.setx.is-phone-pane :deep(.group-title) {
  margin: 22px 0 4px;
  font-size: 17px;
  font-weight: 800;
  letter-spacing: -0.01em;
  text-transform: none;
  color: rgb(var(--c-fg));
}
.setx.is-phone-pane :deep(section:first-child .group-title) {
  margin-top: 8px;
}
.setx.is-phone-pane :deep(.row) {
  padding: 14px 0;
  background: transparent;
  border-radius: 0 !important;
}
.setx.is-phone-pane :deep(section > .row:not([hidden]) ~ .row:not([hidden])) {
  box-shadow: inset 0 1px 0 rgb(var(--c-tint) / 0.08);
}
.setx.is-phone-pane :deep(.row > .row-icon) {
  display: none;
}
.setx.is-phone-pane :deep(.row-label) {
  font-size: 15.5px;
  font-weight: 600;
}
.setx.is-phone-pane :deep(.row-hint) {
  font-size: 13px;
}
</style>
