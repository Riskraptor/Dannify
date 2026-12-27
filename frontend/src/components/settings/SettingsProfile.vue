<template>
  <section>
    <h2 class="group-title">{{ t('profile.section') }}</h2>
    <!-- Your Dannify profile (model/me.js): the app's own, signed in to
         Google or not. Edited in the same sheet your picture opens. -->
    <div class="row">
      <button class="row-brand pf-photo" :aria-label="t('profile.edit')" @click="openProfileEditor()">
        <img v-if="photo && photo !== failedPhoto" :src="photo" alt="" referrerpolicy="no-referrer" @error="failedPhoto = photo" />
        <span v-else-if="initials">{{ initials }}</span>
        <Icon v-else icon="ph:user-fill" class="h-5 w-5" />
      </button>
      <div class="row-text">
        <p class="row-label pf-name">{{ me.name.value || t('profile.addName') }}</p>
        <p class="row-hint">{{ t('profile.hint') }}</p>
      </div>
      <button class="btn" @click="openProfileEditor()">{{ t('profile.edit') }}</button>
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'
import { Icon } from '@iconify/vue'
import { useMe, openProfileEditor } from '/src/model/me'
import { useAccount } from '/src/model/account'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const me = useMe()
const account = useAccount()
const failedPhoto = ref('')
const photo = computed(() => account.displayPhoto.value)
const initials = computed(() =>
  String(account.displayName.value || '')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => Array.from(w)[0])
    .join('')
    .toUpperCase()
)
</script>

<style scoped>
/* Round, and a little bigger than a row's mark: it is you. */
.pf-photo.row-brand {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  flex: none;
  overflow: hidden;
  border-radius: 999px;
  font-size: 16px;
  font-weight: 800;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg, 0 0 0));
}
.pf-photo.row-brand img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.pf-name {
  font-weight: 650;
}
</style>
