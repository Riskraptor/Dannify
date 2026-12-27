<template>
  <!-- A phone's top bar: you (or the way back), the page's name once its own
       title has scrolled by, and what is going on (saving, an update). It
       fills in once the page goes under it. -->
  <header
    class="ptop"
    :class="{ 'is-filled': filled, 'is-toned': filled && !!ui.pageTone.value, 'is-on-picture': !filled && ui.pagePicture.value }"
    :style="ui.pageTone.value ? { '--ptop-tone': ui.pageTone.value } : null"
  >
    <button
      v-if="isRoot"
      class="ptop-me"
      data-tour="me"
      :class="{ 'is-in': account.signedIn.value }"
      :aria-label="account.displayName.value || t('profile.you')"
      @click="openProfile"
    >
      <!-- Your Dannify profile's picture, or the Google account's. -->
      <img
        v-if="photo && photo !== failedPhoto"
        :src="photo"
        alt=""
        class="ptop-avatar drag-none"
        referrerpolicy="no-referrer"
        @error="failedPhoto = photo"
      />
      <span v-else-if="initials" class="ptop-avatar ptop-initials">{{ initials }}</span>
      <Icon v-else icon="ph:user-circle" class="h-7 w-7" />
    </button>
    <button v-else class="ptop-back" :aria-label="t('nav.back')" @click="back">
      <Icon icon="ph:caret-left-bold" class="h-[22px] w-[22px]" />
    </button>
    <!-- Search and Your Library are named here from the start, beside your
         picture, Spotify's way; other pages once their own name has gone by. -->
    <p class="ptop-name" :class="{ 'is-shown': (filled && ui.titleUnder.value !== false) || inline || named, 'is-inline': inline && !filled }">{{ title }}</p>
    <div class="ptop-end">
      <!-- Settings' search, in the bar as Spotify has it; back closes it. -->
      <button
        v-if="route.name === 'Settings' && !route.query.pane && route.query.find !== '1'"
        class="ptop-act"
        :title="t('settings.searchPlaceholder')"
        :aria-label="t('settings.searchPlaceholder')"
        @click="router.push({ query: { ...route.query, find: '1' } })"
      >
        <Icon icon="ph:magnifying-glass-bold" class="h-[22px] w-[22px]" />
      </button>
      <button
        v-if="route.name === 'YourLibrary'"
        class="ptop-act"
        :title="t('playlists.new')"
        :aria-label="t('playlists.new')"
        @click="playlists.createPlaylist()"
      >
        <Icon icon="ph:plus-bold" class="h-[22px] w-[22px]" />
      </button>
      <!-- Name that song: listening for the music nearby (components/recognize/). -->
      <RecognizeButton v-if="route.name === 'Home' || route.name === 'Search'" />
      <OfflineIndicator />
      <RepairIndicator />
      <DownloadIndicator />
      <UpdateButton />
    </div>
  </header>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Icon } from '@iconify/vue'
import { useUi, TAB_ROOTS } from '/src/model/ui'
import { useAccount } from '/src/model/account'
import { useI18n } from '/src/i18n'
import { openProfileSheet } from '/src/model/profileSheet'
import { usePlaylists } from '/src/model/playlists'
import DownloadIndicator from '/src/components/shell/DownloadIndicator.vue'
import RepairIndicator from '/src/components/shell/RepairIndicator.vue'
import OfflineIndicator from '/src/components/shell/OfflineIndicator.vue'
import UpdateButton from '/src/components/shell/UpdateButton.vue'
import RecognizeButton from '/src/components/recognize/RecognizeButton.vue'

const { t } = useI18n()
const ui = useUi()
const route = useRoute()
const router = useRouter()
const account = useAccount()
// The address that would not load, so a new picture is tried again.
const failedPhoto = ref('')
const photo = computed(() => account.displayPhoto.value)

const ROOTS = Object.values(TAB_ROOTS).map((r) => r.name)
const isRoot = computed(() => ROOTS.includes(route.name))
const playlists = usePlaylists()
const inline = computed(() => route.name === 'Search' || route.name === 'YourLibrary')
// A section of Settings has no heading of its own on a phone: the bar names
// it from the start, beside the way back.
const named = computed(() => route.name === 'Settings')
const filled = computed(() => ui.mainScroll.value > 8)

// Its own name when the page has said it, else the place's.
const NAMES = {
  Home: 'nav.home',
  Search: 'nav.search',
  YourLibrary: 'nav.yourLibrary',
  Stats: 'stats.title',
  Settings: 'settings.title',
  History: 'history.title',
  Liked: 'account.likedSongs',
  Library: 'library.title',
  Artists: 'artists.title',
  Albums: 'albums.title',
}
const title = computed(() => {
  if (ui.pageTitle.value) return ui.pageTitle.value
  const key = NAMES[route.name]
  return key ? t(key) : ''
})

const initials = computed(() =>
  String(account.displayName.value || '')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => Array.from(w)[0])
    .join('')
    .toUpperCase()
)

// Back within the app; a page opened straight from outside (a shared link)
// has nowhere to go back to but its place's first page.
function back() {
  if (ui.isCompact.value) {
    if (!ui.goBack(router)) router.push(TAB_ROOTS.home)
    return
  }
  if (window.history.state && window.history.state.back) router.back()
  else router.push(TAB_ROOTS[ui.tab.value] || TAB_ROOTS.home)
}

function openProfile(e) {
  openProfileSheet(e)
}
</script>

<style scoped>
.ptop {
  display: flex;
  align-items: center;
  gap: 4px;
  height: calc(56px + var(--inset-top, 0px));
  padding: var(--inset-top, 0px) 6px 0 8px;
  background: rgb(var(--c-panel) / 0);
  transition:
    background-color 0.2s ease,
    box-shadow 0.2s ease;
}
.ptop.is-filled {
  background: rgb(var(--c-panel) / 0.97);
  box-shadow: 0 1px 0 rgb(var(--c-tint) / 0.06);
}
/* Over an artist's or an album's page, the colour of its picture, as
   Spotify has it. Dark only: the tone is made for white words. */
html:not([data-mode='light']) .ptop.is-toned {
  background: rgb(var(--ptop-tone));
  box-shadow: none;
}
/* Clear, the bar lets a page's own row through (a page may put its name and
   buttons beside your picture): only its own buttons take a tap. */
.ptop:not(.is-filled) {
  pointer-events: none;
}
.ptop:not(.is-filled) > button,
.ptop:not(.is-filled) .ptop-end {
  pointer-events: auto;
}
.ptop-me,
.ptop-back {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  flex-shrink: 0;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.85);
  touch-action: manipulation;
}
.ptop-back:active,
.ptop-me:active {
  background: rgb(var(--c-tint) / 0.1);
}
/* Over a photo: white on a dark round, to be seen on any picture. */
.ptop.is-on-picture .ptop-back {
  position: relative;
  color: #fff;
}
.ptop.is-on-picture .ptop-back::before {
  content: '';
  position: absolute;
  inset: 7px;
  border-radius: 999px;
  background: rgb(0 0 0 / 0.38);
}
.ptop.is-on-picture .ptop-back > * {
  position: relative;
}
.ptop-avatar {
  width: 32px;
  height: 32px;
  border-radius: 999px;
  object-fit: cover;
}
.ptop-me.is-in .ptop-avatar {
  box-shadow: 0 0 0 2px rgb(var(--c-accent) / 0.8);
}
.ptop-initials {
  display: grid;
  place-items: center;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
  font-size: 13px;
  font-weight: 700;
}
.ptop-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding-left: 4px;
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: rgb(var(--c-fg));
  opacity: 0;
  transform: translateY(6px);
  transition:
    opacity 0.2s ease,
    transform 0.2s ease;
}
.ptop-name.is-inline {
  font-size: 22px;
  font-weight: 800;
  letter-spacing: -0.02em;
}
.ptop-act {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: 999px;
  color: rgb(var(--c-fg));
}
.ptop-act:active {
  background: rgb(var(--c-tint) / 0.1);
}
.ptop-name.is-shown {
  opacity: 1;
  transform: none;
}
.ptop-end {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
}
</style>
