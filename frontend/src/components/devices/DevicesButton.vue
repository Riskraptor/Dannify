<template>
  <!-- Your devices, from the player bar: where music plays. Lit, with a slow
       ring, while music plays on another device. -->
  <button
    v-if="shownOn"
    ref="btn"
    class="icon-btn is-round dv-btn"
    :class="{ 'is-active-dot': !!devices.target, 'is-elsewhere': !!devices.target, 'is-playing': playingThere }"
    :title="title"
    :aria-label="title"
    aria-haspopup="dialog"
    :aria-expanded="pickerOpen"
    data-tour="devices"
    @click="toggle"
  >
    <span v-if="devices.moving" class="spinner h-[15px] w-[15px]" aria-hidden="true" />
    <Icon v-else :icon="devices.target ? 'ph:speaker-hifi-fill' : 'ph:devices'" class="h-[18px] w-[18px]" />
  </button>
</template>

<script setup>
import { computed, ref } from 'vue'
import { Icon } from '@iconify/vue'
import { devices, deviceOf, openPicker, pickerOpen, shownOn, targetDevice } from '/src/model/devices/state'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const btn = ref(null)
const playingThere = computed(() => {
  const st = targetDevice.value && targetDevice.value.state
  return !!(st && st.tr && st.pl)
})
const title = computed(() => {
  if (devices.moving) return t('devices.startingOn', { name: (deviceOf(devices.moving) || {}).name || '' })
  return targetDevice.value ? t('devices.playingOn', { name: targetDevice.value.name }) : t('devices.title')
})
function toggle() {
  if (pickerOpen.value) pickerOpen.value = false
  else openPicker(btn.value)
}
</script>

<style scoped>
.dv-btn {
  position: relative;
}
.dv-btn.is-elsewhere {
  color: rgb(var(--c-accent));
}
/* The ring: transform and opacity only, cheap on a low-end phone. */
.dv-btn.is-playing::before {
  content: '';
  position: absolute;
  inset: 2px;
  border: 1.5px solid rgb(var(--c-accent) / 0.7);
  border-radius: 999px;
  animation: dv-ring 2.2s ease-out infinite;
  pointer-events: none;
}
@keyframes dv-ring {
  from {
    opacity: 0.8;
    transform: scale(0.85);
  }
  to {
    opacity: 0;
    transform: scale(1.25);
  }
}
@media (prefers-reduced-motion: reduce) {
  .dv-btn.is-playing::before {
    animation: none;
    opacity: 0.5;
  }
}
</style>
