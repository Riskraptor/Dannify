<template>
  <!-- While another device plays (this one controls it), or music is on its
       way there: a band that says where, moves while it plays, and opens the
       picker. The words are also said out loud when they change. -->
  <div class="dve-root">
    <button v-if="where" class="dve press" :class="{ 'is-compact': compact }" :aria-label="`${where}. ${t('devices.title')}`" @click="open">
      <span v-if="kind === 'wait'" class="spinner h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span v-else-if="kind === 'playing'" class="equalizer dve-eq" aria-hidden="true"><span /><span /><span /></span>
      <Icon v-else-if="kind === 'paused'" icon="ph:pause-fill" class="h-3.5 w-3.5 shrink-0" />
      <Icon v-else icon="ph:speaker-hifi-fill" class="h-4 w-4 shrink-0" />
      <span class="dve-text">{{ where }}</span>
      <span v-if="song" class="dve-song" dir="auto">{{ song }}</span>
      <Icon icon="ph:caret-up-bold" class="dve-caret h-3 w-3 shrink-0" />
    </button>
    <span class="sr-only" role="status" aria-live="polite">{{ where }}</span>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Icon } from '@iconify/vue'
import { devices, deviceOf, openPicker, targetDevice } from '/src/model/devices/state'
import { useI18n } from '/src/i18n'

defineProps({
  // On a phone, under the mini player or in Now Playing.
  compact: { type: Boolean, default: false },
})
const { t } = useI18n()
const st = computed(() => (targetDevice.value && targetDevice.value.state) || null)
const kind = computed(() => {
  if (devices.moving || (targetDevice.value && !st.value)) return 'wait'
  if (st.value && st.value.tr) return st.value.pl ? 'playing' : 'paused'
  return 'idle'
})
const where = computed(() => {
  if (devices.moving) {
    const to = deviceOf(devices.moving)
    return t('devices.startingOn', { name: to ? to.name : '' })
  }
  const x = targetDevice.value
  if (!x) return ''
  if (kind.value === 'wait') return t('devices.connectingTo', { name: x.name })
  if (kind.value === 'paused') return t('devices.pausedOn', { name: x.name })
  if (kind.value === 'idle') return t('devices.idleOn', { name: x.name })
  return t('devices.playingOn', { name: x.name })
})
const song = computed(() => (!devices.moving && st.value && st.value.tr && st.value.tr.title) || '')
function open(e) {
  openPicker(e && e.currentTarget && !document.documentElement.classList.contains('is-compact') ? e.currentTarget : null)
}
</script>

<style scoped>
.dve {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  height: 26px;
  padding: 0 16px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
  font-size: 12.5px;
  font-weight: 700;
}
.dve:hover {
  filter: brightness(1.06);
}
.dve-eq span {
  background: currentColor;
}
.dve-eq {
  height: 12px;
  flex-shrink: 0;
}
.dve-text {
  flex-shrink: 0;
  max-width: 60%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dve-song {
  min-width: 0;
  overflow: hidden;
  opacity: 0.86;
  font-weight: 500;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dve-song::before {
  content: '· ';
}
.dve-caret {
  opacity: 0.75;
}
/* A phone: a line under the mini player, and a line a finger can hit. */
.dve.is-compact {
  justify-content: flex-start;
  width: calc(100% - 28px);
  height: 32px;
  margin: -6px 14px 4px;
  padding: 2px 12px 0;
  border-radius: 0 0 12px 12px;
  font-size: 12.5px;
}
.dve.is-compact .dve-caret {
  margin-left: auto;
}
.dve.is-compact .dve-text {
  max-width: 70%;
}
.dve-root {
  min-width: 0;
}
/* A phone on its side: the dock is one row, and the line sits on top of it. */
@media (orientation: landscape) and (max-height: 500px) {
  .dve-root:has(.dve.is-compact) {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 100%;
  }
  .dve.is-compact {
    width: calc(100% - 16px);
    height: 28px;
    margin: 0 8px;
    padding: 0 12px;
    border-radius: 12px 12px 0 0;
  }
}
</style>
