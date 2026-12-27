<template>
  <!-- Your Dannify profile: a picture and a name (model/me.js). A sheet from
       the bottom on a phone, a small dialog on a computer. The name is kept
       when it is put away, however that is done. Mounted once in App.vue,
       fetched the first time it is opened. -->
  <Teleport to="body">
    <transition name="pfe">
      <div v-if="open" class="pfe-layer" :class="{ 'is-sheet': sheet }" @mousedown.self="close">
        <div
          ref="box"
          class="pfe menu-surface"
          role="dialog"
          aria-modal="true"
          :aria-label="t('profile.title')"
          tabindex="-1"
          @keydown="onKey"
        >
          <span v-if="sheet" class="pfe-grip" aria-hidden="true" />
          <h2 class="pfe-title">{{ t('profile.title') }}</h2>

          <button
            class="pfe-photo"
            :class="{ 'is-busy': busy }"
            :aria-label="hasOwnPicture ? t('profile.changePicture') : t('profile.addPicture')"
            :disabled="busy"
            @click="choose"
          >
            <img v-if="photo && photo !== failedPhoto" :src="photo" alt="" class="drag-none" referrerpolicy="no-referrer" @error="failedPhoto = photo" />
            <span v-else-if="initials" class="pfe-initials">{{ initials }}</span>
            <Icon v-else icon="ph:user-fill" class="h-10 w-10" />
            <span class="pfe-badge" aria-hidden="true">
              <span v-if="busy" class="spinner h-4 w-4" />
              <Icon v-else icon="ph:pencil-simple-bold" class="h-4 w-4" />
            </span>
          </button>

          <div class="pfe-pics">
            <button class="pfe-pic" :disabled="busy" @click="choose">
              <Icon icon="ph:pencil-simple-bold" class="h-4 w-4" />
              {{ hasOwnPicture ? t('profile.changePicture') : t('profile.addPicture') }}
            </button>
            <button v-if="hasOwnPicture" class="pfe-pic" :disabled="busy" @click="removePicture">
              <Icon icon="ph:trash-bold" class="h-4 w-4" />
              {{ t('profile.removePicture') }}
            </button>
          </div>

          <form class="pfe-form" @submit.prevent="done">
            <label class="pfe-label" for="pfe-name">{{ t('profile.name') }}</label>
            <input
              id="pfe-name"
              ref="field"
              v-model="name"
              class="pfe-input"
              type="text"
              autocomplete="nickname"
              enterkeyhint="done"
              :maxlength="NAME_LIMIT"
              :placeholder="t('profile.namePlaceholder')"
            />
          </form>

          <button class="btn-accent btn-pill pfe-done" @click="done">{{ t('profile.done') }}</button>

          <input ref="file" type="file" accept="image/*" class="pfe-file" tabindex="-1" aria-hidden="true" @change="picked" />
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { useMe, profileEditorOpen } from '/src/model/me'
import { setName, setPicture, removePicture as dropPicture } from '/src/model/profileEdit'
import { useAccount } from '/src/model/account'
import { opensAsSheet } from '/src/model/contextMenu'
import { rememberFocus, trapTab } from '/src/model/focusTrap'
import { toast } from '/src/model/toast'
import { useI18n } from '/src/i18n'

// The server's own limit (profile.NAME_LIMIT).
const NAME_LIMIT = 40

const { t } = useI18n()
const me = useMe()
const account = useAccount()
const open = profileEditorOpen
const box = ref(null)
const field = ref(null)
const file = ref(null)
const name = ref('')
const busy = ref(false)
const failedPhoto = ref('')
const sheet = ref(false)
let giveBack = null

const hasOwnPicture = computed(() => !!me.pictureUrl.value)
// What the app shows for you: your own picture, else the Google account's.
const photo = computed(() => account.displayPhoto.value)
const initials = computed(() =>
  String(name.value || account.displayName.value || '')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => Array.from(w)[0])
    .join('')
    .toUpperCase()
)

async function saveName() {
  const next = name.value.trim().replace(/\s+/g, ' ')
  if (next === me.name.value) return
  try {
    await setName(next)
  } catch {
    toast(t('profile.nameFailed'), { tone: 'error' })
  }
}

function close() {
  if (!open.value) return
  open.value = false
  saveName()
}
function done() {
  close()
}

function choose() {
  if (busy.value || !file.value) return
  file.value.value = ''
  file.value.click()
}

async function picked(e) {
  const chosen = e.target.files && e.target.files[0]
  if (!chosen) return
  busy.value = true
  try {
    await setPicture(chosen)
  } catch (err) {
    const why = err && err.message
    toast(t(why === 'big' ? 'profile.pictureBig' : why === 'type' ? 'profile.pictureType' : 'profile.pictureFailed'), {
      tone: 'error',
    })
  } finally {
    busy.value = false
  }
}

async function removePicture() {
  busy.value = true
  try {
    await dropPicture()
  } catch {
    toast(t('profile.pictureFailed'), { tone: 'error' })
  } finally {
    busy.value = false
  }
}

function onKey(e) {
  e.stopPropagation()
  if (e.key === 'Escape') {
    e.preventDefault()
    close()
    return
  }
  trapTab(e, box.value)
}

watch(
  open,
  async (on) => {
    if (!on) {
      const back = giveBack
      giveBack = null
      back?.()
      return
    }
    sheet.value = opensAsSheet(null)
    name.value = me.name.value
    failedPhoto.value = ''
    giveBack = rememberFocus()
    // What is kept may have changed elsewhere (another window, a phone).
    me.load().then(() => {
      if (open.value && !name.value) name.value = me.name.value
    })
    await nextTick()
    // On a phone the keyboard would cover the sheet before it is seen: the
    // field takes the focus there only when tapped.
    if (!sheet.value && field.value) field.value.focus()
    else box.value?.focus({ preventScroll: true })
  },
  // Fetched the first time it is opened (App.vue), so already open then.
  { immediate: true }
)
</script>

<style scoped>
.pfe-layer {
  position: fixed;
  inset: 0;
  z-index: 1100;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgb(0 0 0 / 0.45);
}
.pfe {
  display: flex;
  flex-direction: column;
  align-items: center;
  width: min(380px, 100%);
  padding: 22px 24px 20px;
  outline: none;
}
.pfe-title {
  align-self: stretch;
  font-size: 16px;
  font-weight: 700;
  text-align: center;
}
.pfe-photo {
  position: relative;
  display: grid;
  place-items: center;
  width: 104px;
  height: 104px;
  margin-top: 18px;
  border-radius: 999px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg, 0 0 0));
}
.pfe-photo > img {
  width: 100%;
  height: 100%;
  border-radius: 999px;
  object-fit: cover;
}
.pfe-photo.is-busy > img,
.pfe-photo.is-busy > .pfe-initials {
  opacity: 0.55;
}
.pfe-initials {
  font-size: 38px;
  font-weight: 800;
}
.pfe-badge {
  position: absolute;
  right: 2px;
  bottom: 2px;
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 999px;
  background: rgb(var(--c-fg));
  color: rgb(var(--c-elev, var(--c-panel)));
  box-shadow: 0 0 0 3px rgb(var(--c-raised, var(--c-panel)));
}
.pfe-pics {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 14px;
}
.pfe-pic {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 14px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 650;
  background: rgb(var(--c-tint) / 0.08);
}
.pfe-pic:hover {
  background: rgb(var(--c-tint) / 0.12);
}
.pfe-pic:active {
  background: rgb(var(--c-tint) / 0.16);
}
.pfe-pic:disabled {
  opacity: 0.5;
}
.pfe-form {
  align-self: stretch;
  margin-top: 18px;
}
.pfe-label {
  display: block;
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 600;
  color: rgb(var(--c-fg) / var(--fg-60, 0.62));
}
.pfe-input {
  width: 100%;
  height: 40px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid rgb(var(--c-tint) / 0.14);
  background: rgb(var(--c-tint) / 0.05);
  color: rgb(var(--c-fg));
  font-size: 15px;
  outline: none;
}
.pfe-input:focus {
  border-color: rgb(var(--c-accent));
  box-shadow: 0 0 0 1px rgb(var(--c-accent));
}
.pfe-done {
  align-self: stretch;
  justify-content: center;
  height: 40px;
  margin-top: 18px;
  font-weight: 700;
}
/* Out of sight, but still a real file picker for the buttons to open. */
.pfe-file {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

/* --- On a phone: a sheet from the bottom, thumb-sized ----------------------- */
.pfe-layer.is-sheet {
  place-items: end center;
  padding: 0;
  background: rgb(0 0 0 / 0.5);
}
.is-sheet .pfe {
  width: 100%;
  max-width: 560px;
  max-height: 90dvh;
  overflow-y: auto;
  padding: 0 20px calc(16px + var(--inset-bottom, env(safe-area-inset-bottom, 0px)));
  border: 0;
  border-radius: 28px 28px 0 0;
  background: rgb(var(--c-raised));
  box-shadow: 0 -10px 40px rgb(0 0 0 / 0.35);
}
.pfe-grip {
  display: block;
  width: 36px;
  height: 4px;
  margin: 10px auto 12px;
  border-radius: 999px;
  background: rgb(var(--c-fg) / 0.3);
}
.is-sheet .pfe-title {
  font-size: 20px;
  letter-spacing: -0.01em;
}
.is-sheet .pfe-pic {
  height: 40px;
  padding: 0 16px;
  font-size: 14px;
}
.is-sheet .pfe-input {
  height: 50px;
  padding: 0 14px;
  border-radius: 14px;
  font-size: 16px;
}
.is-sheet .pfe-done {
  height: 52px;
  font-size: 16px;
}

.pfe-enter-active,
.pfe-leave-active {
  transition: opacity 0.16s ease;
}
.pfe-enter-active .pfe,
.pfe-leave-active .pfe {
  transition: transform 0.18s var(--ease-out, ease-out);
}
.pfe-enter-from,
.pfe-leave-to {
  opacity: 0;
}
.pfe-enter-from .pfe,
.pfe-leave-to .pfe {
  transform: scale(0.96);
}
.pfe-enter-active.is-sheet .pfe {
  transition: transform 0.32s cubic-bezier(0.05, 0.7, 0.1, 1);
}
.pfe-leave-active.is-sheet .pfe {
  transition: transform 0.2s cubic-bezier(0.3, 0, 0.8, 0.15);
}
.pfe-enter-from.is-sheet .pfe,
.pfe-leave-to.is-sheet .pfe {
  transform: translateY(100%);
}
@media (prefers-reduced-motion: reduce) {
  .pfe-enter-active .pfe,
  .pfe-leave-active .pfe {
    transition-duration: 0.01s;
  }
}
</style>
