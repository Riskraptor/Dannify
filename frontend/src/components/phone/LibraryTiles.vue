<template>
  <!-- The Library tab's ways in, as big tiles above the list: what you like,
       what is saved here, what you played, and the people and devices you
       listen with. Each opens its place in one tap. -->
  <nav class="ltiles" :aria-label="t('nav.yourLibrary')">
    <button v-for="tile in tiles" :key="tile.id" class="ltile press" :class="`is-${tile.id}`" @pointerdown="tile.id === 'radio' && warmRadio(true)" @click="tile.go">
      <span class="ltile-icon"><Icon :icon="tile.icon" class="h-[22px] w-[22px]" /></span>
      <span class="ltile-words">
        <span class="ltile-name">{{ tile.name }}</span>
        <span v-if="tile.sub" class="ltile-sub">{{ tile.sub }}</span>
      </span>
    </button>
  </nav>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Icon } from '@iconify/vue'
import { useAccount } from '/src/model/account'
import { useLibrary } from '/src/model/library'
import { openRoom, inRoom } from '/src/model/room/state'
import { openPicker } from '/src/model/devices/state'
import { useUi } from '/src/model/ui'
import { haptic } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const router = useRouter()
const account = useAccount()
const lib = useLibrary()
const ui = useUi()

function to(name) {
  haptic('tap')
  router.push({ name })
}

// Radio's stations near here, asked for ahead (model/radio/api.js): once
// things are quiet when radio has been used before, and as a finger lands
// on its tile.
function warmRadio(anyway = false) {
  import('/src/model/radio/api').then((m) => m.warmRadio(anyway)).catch(() => {})
}
onMounted(() => {
  const idle = window.requestIdleCallback || ((fn) => setTimeout(fn, 1500))
  idle(() => warmRadio(false), { timeout: 4000 })
})

const tiles = computed(() => [
  {
    id: 'liked',
    icon: 'ph:heart-fill',
    name: t('account.likedSongs'),
    sub: account.liked.value.length ? String(account.liked.value.length) : '',
    go: () => to('Liked'),
  },
  {
    id: 'saved',
    icon: 'ph:download-simple-bold',
    name: t('library.title'),
    sub: lib.tracks.value.length ? String(lib.tracks.value.length) : '',
    go: () => to('Library'),
  },
  { id: 'history', icon: 'ph:clock-counter-clockwise-bold', name: t('history.title'), sub: '', go: () => to('History') },
  // Live radio and podcasts (views/Radio.vue, views/Podcasts.vue).
  { id: 'radio', icon: 'ph:radio-fill', name: t('radio.title'), sub: '', go: () => to('Radio') },
  { id: 'podcasts', icon: 'ph:microphone-fill', name: t('podcasts.title'), sub: '', go: () => to('Podcasts') },
  {
    id: 'rooms',
    icon: 'ph:users-three-fill',
    name: t('rooms.title'),
    sub: '',
    go: () => {
      haptic('tap')
      openRoom('', inRoom.value ? 'chat' : '')
    },
  },
  {
    id: 'devices',
    icon: 'ph:devices-fill',
    name: t('devices.title'),
    sub: '',
    go: () => {
      haptic('tap')
      openPicker()
    },
  },
  {
    id: 'stats',
    icon: 'ph:chart-bar-fill',
    name: t('stats.title'),
    sub: '',
    go: () => {
      haptic('tap')
      ui.switchTab('you', router)
    },
  },
])
</script>

<style scoped>
/* Eight places in two even rows of four: icon over name, each a thumb's
   width, none left alone on a third row. */
.ltiles {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
  padding: 4px 16px 12px;
}
.ltile {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  gap: 8px;
  min-width: 0;
  min-height: 92px;
  padding: 12px 4px 10px;
  border-radius: 20px;
  background: rgb(var(--c-tint) / 0.07);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.06);
  text-align: center;
  transition:
    transform 0.35s cubic-bezier(0.3, 1.5, 0.5, 1),
    background-color 0.2s ease;
}
.ltile:active {
  transform: scale(0.95);
  background: rgb(var(--c-tint) / 0.12);
}
.ltile-icon {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 12px;
  color: #fff;
}
.is-liked .ltile-icon {
  background: linear-gradient(135deg, #5b3ff2, #a988ff);
}
.is-saved .ltile-icon {
  background: linear-gradient(135deg, #12a150, #4ad991);
}
.is-history .ltile-icon {
  background: linear-gradient(135deg, #2f5fb5, #5bb3d9);
}
.is-radio .ltile-icon {
  background: linear-gradient(135deg, #d6334a, #ff9b54);
}
.is-podcasts .ltile-icon {
  background: linear-gradient(135deg, #0c8a7b, #5fd4b8);
}
.is-rooms .ltile-icon {
  background: linear-gradient(135deg, #d9480f, #ffa94d);
}
.is-devices .ltile-icon {
  background: linear-gradient(135deg, #495057, #868e96);
}
.is-stats .ltile-icon {
  background: linear-gradient(135deg, #7a3fc4, #e0619d);
}
.ltile-words {
  display: flex;
  flex-direction: column;
  align-items: center;
  min-width: 0;
  max-width: 100%;
}
/* Two lines at most ("Listen together"), never cut mid-word on one. */
.ltile-name {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  font-size: 12px;
  font-weight: 700;
  line-height: 1.25;
  overflow-wrap: break-word;
  hyphens: auto;
  color: rgb(var(--c-fg));
}
.ltile-sub {
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.6);
}
</style>
