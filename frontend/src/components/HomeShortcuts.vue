<template>
  <!-- The way into what is not a song shelf, on the first screen everyone
       sees: naming a song by its sound, live radio and podcasts. Kept in
       Library and down the Search page alone, they were never found. -->
  <nav class="hgo" :aria-label="t('radio.moreToHear')">
    <button v-if="recognizeShown" class="hgo-chip is-listen press" @click="listen">
      <span class="hgo-icon"><Icon icon="ph:waveform-bold" class="h-4 w-4" /></span>
      {{ t('recognize.button') }}
    </button>
    <router-link :to="{ name: 'Radio' }" class="hgo-chip is-radio press" @pointerdown="warm">
      <span class="hgo-icon"><Icon icon="ph:radio-fill" class="h-4 w-4" /></span>
      {{ t('radio.title') }}
    </router-link>
    <router-link :to="{ name: 'Podcasts' }" class="hgo-chip is-podcasts press">
      <span class="hgo-icon"><Icon icon="ph:microphone-fill" class="h-4 w-4" /></span>
      {{ t('podcasts.title') }}
    </router-link>
  </nav>
</template>

<script setup>
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { haptic } from '/src/desktop/bridge'
import { recognizeShown, openRecognize } from '/src/model/recognize/shown'

const { t } = useI18n()

function listen() {
  haptic('tap')
  openRecognize()
}
// Radio's stations near here, asked for as a finger lands (radio/api.js).
function warm() {
  import('/src/model/radio/api').then((m) => m.warmRadio(true)).catch(() => {})
}
</script>

<style scoped>
.hgo {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  scrollbar-width: none;
  overscroll-behavior-x: contain;
}
.hgo::-webkit-scrollbar {
  display: none;
}
.hgo-chip {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 7px;
  height: 40px;
  padding: 0 13px 0 5px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 700;
  white-space: nowrap;
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg));
  transition: background-color 0.15s ease;
}
.hgo-chip:hover {
  background: rgb(var(--c-tint) / 0.13);
}
html.is-touch .hgo-chip {
  height: 44px;
}
.hgo-icon {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 999px;
  color: #fff;
}
html.is-touch .hgo-icon {
  width: 32px;
  height: 32px;
}
/* The one to try first: in the app's own colour. */
.is-listen {
  background: rgb(var(--c-accent) / 0.16);
}
.is-listen:hover {
  background: rgb(var(--c-accent) / 0.22);
}
.is-listen .hgo-icon {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
/* The colours of their own pages' tiles (radio/ListenTiles.vue). */
.is-radio .hgo-icon {
  background: linear-gradient(135deg, #b8263c, #ff9b54);
}
.is-podcasts .hgo-icon {
  background: linear-gradient(135deg, #0a6f63, #4cc4a8);
}
</style>
