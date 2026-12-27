<template>
  <!-- Name that song: the phone's top bar on Home and Search (round, like
       the bar's other buttons), or a pill on Search on a computer. -->
  <button
    v-if="recognizeShown"
    :class="pill ? 'btn btn-pill nts-pill' : 'nts-act'"
    :title="t('recognize.button')"
    :aria-label="t('recognize.button')"
    @click="open"
  >
    <Icon icon="ph:waveform-bold" :class="pill ? 'h-4 w-4' : 'h-[22px] w-[22px]'" />
    <span v-if="pill">{{ t('recognize.button') }}</span>
  </button>
</template>

<script setup>
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { haptic } from '/src/desktop/bridge'
import { recognizeShown, openRecognize } from '/src/model/recognize/shown'

defineProps({
  pill: { type: Boolean, default: false },
})

const { t } = useI18n()

function open() {
  haptic('tap')
  openRecognize()
}
</script>

<style scoped>
.nts-act {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: 999px;
  color: rgb(var(--c-fg));
  touch-action: manipulation;
}
.nts-act:active {
  background: rgb(var(--c-tint) / 0.1);
}
.nts-pill {
  height: 36px;
  padding: 0 14px;
}
</style>
