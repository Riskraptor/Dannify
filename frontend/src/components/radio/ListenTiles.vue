<template>
  <!-- The ways into live radio and podcasts, on Search before anything is
       typed: two big tiles, a thumb's tap each. -->
  <nav class="lt" :aria-label="t('radio.moreToHear')">
    <router-link :to="{ name: 'Radio' }" class="lt-tile is-radio press" @pointerenter="warm(true)" @pointerdown="warm(true)">
      <Icon icon="ph:radio-fill" class="lt-icon" />
      <span class="lt-name">{{ t('radio.title') }}</span>
      <span class="lt-sub">{{ t('radio.tileLine') }}</span>
    </router-link>
    <router-link :to="{ name: 'Podcasts' }" class="lt-tile is-podcasts press">
      <Icon icon="ph:microphone-fill" class="lt-icon" />
      <span class="lt-name">{{ t('podcasts.title') }}</span>
      <span class="lt-sub">{{ t('podcasts.tileLine') }}</span>
    </router-link>
  </nav>
</template>

<script setup>
import { onMounted } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'

const { t } = useI18n()

// Radio's stations near here, asked for ahead: when radio has been used
// here before, once things are quiet; for anyone, as a finger or the
// pointer reaches its tile. The page then opens on them at once.
function warm(anyway = false) {
  import('/src/model/radio/api').then((m) => m.warmRadio(anyway)).catch(() => {})
}
onMounted(() => {
  const idle = window.requestIdleCallback || ((fn) => setTimeout(fn, 1500))
  idle(() => warm(false), { timeout: 4000 })
})
</script>

<style scoped>
.lt {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  max-width: 720px;
}
.lt-tile {
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  min-height: 108px;
  padding: 50px 14px 14px;
  overflow: hidden;
  border-radius: 18px;
  color: #fff;
}
.lt-tile.is-radio {
  background: linear-gradient(135deg, #b8263c, #ff9b54);
}
.lt-tile.is-podcasts {
  background: linear-gradient(135deg, #0a6f63, #4cc4a8);
}
.lt-icon {
  position: absolute;
  top: 12px;
  right: 12px;
  width: 30px;
  height: 30px;
  opacity: 0.9;
}
.lt-name {
  font-size: 17px;
  font-weight: 750;
}
.lt-sub {
  font-size: 12.5px;
  line-height: 1.3;
  opacity: 0.9;
}
</style>
