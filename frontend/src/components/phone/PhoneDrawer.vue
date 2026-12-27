<template>
  <!-- A phone's "you", from your picture: a panel from the left over the
       app, Spotify's way. Your account at its top, then the places not
       needed every day; a tap outside, a swipe left or back puts it away. -->
  <Teleport to="body">
    <transition name="pdr">
      <div v-if="open" class="pdr-layer" @click.self="close">
        <aside
          ref="panel"
          class="pdr"
          role="dialog"
          aria-modal="true"
          :aria-label="title"
          tabindex="-1"
          :style="dragStyle"
          @keydown.esc.prevent.stop="close"
          @pointerdown="dragStart"
          @pointermove="dragMove"
          @pointerup="dragEnd"
          @pointercancel="dragEnd"
        >
          <!-- Your Dannify profile (model/me.js), the Google account's
               name and picture standing in until it has its own. A tap
               opens its editor. -->
          <button class="pdr-me" @click="editProfile">
            <img
              v-if="photo && photo !== failedPhoto"
              :src="photo"
              alt=""
              class="pdr-avatar drag-none"
              referrerpolicy="no-referrer"
              @error="failedPhoto = photo"
            />
            <span v-else-if="initials" class="pdr-avatar pdr-initials">{{ initials }}</span>
            <span v-else class="pdr-avatar pdr-initials"><Icon icon="ph:user-fill" class="h-6 w-6" /></span>
            <span class="pdr-me-words">
              <span class="pdr-me-name">{{ title }}</span>
              <span class="pdr-me-sub">{{ account.signedIn.value ? t('phone.signedInYtm') : t('profile.edit') }}</span>
            </span>
            <Icon icon="ph:pencil-simple-bold" class="h-4 w-4 shrink-0 opacity-60" />
          </button>
          <button
            v-if="!account.signedIn.value && desktop.isApp"
            class="pdr-signin"
            :disabled="account.busy.value"
            @click="signIn"
          >
            <Icon icon="ph:google-logo-bold" class="h-5 w-5" />
            {{ account.busy.value ? t('account.connecting') : t('account.connect') }}
          </button>

          <nav class="pdr-list">
            <template v-for="(it, i) in items" :key="i">
              <div v-if="it.divider" class="pdr-sep" />
              <button v-else class="pdr-item" :class="{ 'is-danger': it.danger }" @click="pick(it)">
                <Icon :icon="it.icon" class="pdr-icon" />
                <span class="pdr-label">{{ it.label }}</span>
                <span v-if="it.badge" class="pdr-badge">{{ it.badge }}</span>
              </button>
            </template>
          </nav>

          <p class="pdr-foot">Dannify {{ versionLabel(appVersion) }}</p>
        </aside>
      </div>
    </transition>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { openRoom } from '/src/model/room/state'
import router from '/src/router'
import { useAccount } from '/src/model/account'
import { useSupport } from '/src/model/support'
import { useReporting } from '/src/model/problems'
import { useUi } from '/src/model/ui'
import { profileOpen } from '/src/model/profileSheet'
import { openProfileEditor } from '/src/model/me'
import { appVersion } from '/src/model/api'
import { versionLabel } from '/src/model/updates'
import { desktop, haptic } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const account = useAccount()
const support = useSupport()
const ui = useUi()
const open = profileOpen
const panel = ref(null)
// The address that would not load, so a new picture is tried again.
const failedPhoto = ref('')

const title = computed(() => account.displayName.value || t('profile.you'))
const photo = computed(() => account.displayPhoto.value)
const initials = computed(() => {
  const words = String(account.displayName.value || '').trim().split(/\s+/).filter(Boolean)
  return words.slice(0, 2).map((w) => Array.from(w)[0]).join('').toUpperCase()
})

const items = computed(() =>
  [
    { label: t('stats.title'), icon: 'ph:chart-line-up', to: { name: 'Stats' } },
    { label: t('recap.nav'), icon: 'ph:sparkle', to: { name: 'Recap' } },
    { label: t('history.title'), icon: 'ph:clock-counter-clockwise', to: { name: 'History' } },
    { label: t('nav.yourSongs'), icon: 'ph:arrow-circle-down', to: { name: 'Library' } },
    { divider: true },
    { label: t('sound.title'), icon: 'ph:sliders-horizontal', run: () => (ui.soundSheet.value = true) },
    { label: t('rooms.title'), icon: 'ph:users-three', run: () => openRoom() },
    { label: t('nav.settings'), icon: 'ph:gear-six', to: { name: 'Settings' } },
    { label: t('problems.title'), icon: 'ph:chat-circle-text', run: () => useReporting().openReport() },
    support.config.configured && { label: t('support.sidebar'), icon: 'ph:hand-heart', run: () => support.openSupport() },
    account.signedIn.value && { divider: true },
    account.signedIn.value && { label: t('account.signOut'), icon: 'ph:sign-out', run: () => account.signOut() },
  ].filter(Boolean)
)

function close() {
  open.value = false
}
function editProfile() {
  haptic('tap')
  close()
  // After the panel has gone, as a sheet from pick() does.
  setTimeout(openProfileEditor, 180)
}
function pick(it) {
  haptic('tap')
  close()
  // After the panel has gone: a sheet or a page comes up over a clear app.
  setTimeout(() => (it.to ? router.push(it.to) : it.run && it.run()), 180)
}
function signIn() {
  close()
  account.signIn()
}

// Swiped back the way it came, it goes.
const drag = ref({ on: false, x0: 0, dx: 0 })
const dragStyle = computed(() =>
  drag.value.on && drag.value.dx < 0 ? { transform: `translateX(${drag.value.dx}px)`, transition: 'none' } : null
)
function dragStart(e) {
  if (e.pointerType !== 'touch') return
  drag.value = { on: true, x0: e.clientX, dx: 0 }
}
function dragMove(e) {
  if (!drag.value.on) return
  drag.value = { ...drag.value, dx: Math.min(0, e.clientX - drag.value.x0) }
}
function dragEnd() {
  if (!drag.value.on) return
  const gone = drag.value.dx < -70
  drag.value = { on: false, x0: 0, dx: 0 }
  if (gone) close()
}

watch(open, async (on) => {
  if (!on) return
  haptic('tap')
  await nextTick()
  panel.value?.focus({ preventScroll: true })
})
// Going somewhere else puts it away.
watch(
  () => router.currentRoute.value.fullPath,
  () => close()
)
</script>

<style scoped>
.pdr-layer {
  position: fixed;
  inset: 0;
  z-index: 1080;
  background: rgb(0 0 0 / 0.55);
}
.pdr {
  display: flex;
  flex-direction: column;
  width: min(86vw, 360px);
  height: 100%;
  padding: calc(16px + var(--inset-top, 0px)) 0 calc(12px + var(--inset-bottom, 0px));
  overflow-y: auto;
  background: rgb(var(--c-panel));
  box-shadow: 10px 0 40px rgb(0 0 0 / 0.4);
  outline: none;
  transition: transform 0.22s cubic-bezier(0.2, 0, 0, 1);
  touch-action: pan-y;
}
.pdr-me {
  display: flex;
  align-items: center;
  gap: 14px;
  margin: 0 12px;
  padding: 12px;
  border-radius: 16px;
  text-align: left;
  background: rgb(var(--c-tint) / 0.06);
}
.pdr-me:active {
  background: rgb(var(--c-tint) / 0.1);
}
.pdr-avatar {
  width: 52px;
  height: 52px;
  flex-shrink: 0;
  border-radius: 999px;
  object-fit: cover;
}
.pdr-initials {
  display: grid;
  place-items: center;
  font-size: 20px;
  font-weight: 800;
  color: #111;
  background: rgb(var(--c-accent));
}
.pdr-me-words {
  display: grid;
  min-width: 0;
  flex: 1;
}
.pdr-me-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 17px;
  font-weight: 800;
}
.pdr-me-sub {
  margin-top: 2px;
  font-size: 13px;
  color: rgb(var(--c-fg) / 0.6);
}
.pdr-signin {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  height: 48px;
  margin: 12px 12px 0;
  border-radius: 999px;
  font-size: 15px;
  font-weight: 700;
  color: rgb(var(--c-accent-fg, 0 0 0));
  background: rgb(var(--c-accent));
}
.pdr-list {
  display: flex;
  flex-direction: column;
  margin-top: 12px;
}
.pdr-item {
  display: flex;
  align-items: center;
  gap: 18px;
  min-height: 54px;
  padding: 0 24px;
  text-align: left;
  font-size: 16px;
  font-weight: 600;
}
.pdr-item:active {
  background: rgb(var(--c-tint) / 0.08);
}
.pdr-icon {
  width: 24px;
  height: 24px;
  flex-shrink: 0;
  color: rgb(var(--c-fg) / 0.85);
}
.pdr-label {
  flex: 1;
}
.pdr-sep {
  height: 1px;
  margin: 8px 24px;
  background: rgb(var(--c-tint) / 0.1);
}
.pdr-foot {
  margin-top: auto;
  padding: 16px 24px 0;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.6);
}
.pdr-enter-active,
.pdr-leave-active {
  transition: opacity 0.22s ease;
}
.pdr-enter-active .pdr,
.pdr-leave-active .pdr {
  transition: transform 0.26s cubic-bezier(0.2, 0, 0, 1);
}
.pdr-enter-from,
.pdr-leave-to {
  opacity: 0;
}
.pdr-enter-from .pdr,
.pdr-leave-to .pdr {
  transform: translateX(-100%);
}
@media (prefers-reduced-motion: reduce) {
  .pdr-enter-active .pdr,
  .pdr-leave-active .pdr {
    transition-duration: 0.01s;
  }
}
</style>
