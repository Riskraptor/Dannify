<template>
  <!-- The QR code to scan, and what it does: a computer's way to put Dannify
       on a phone. -->
  <div class="gop" :class="{ 'is-big': big }">
    <img :src="qr" alt="" class="gop-qr drag-none" :width="big ? 200 : 132" :height="big ? 200 : 132" />
    <div class="gop-text">
      <p class="gop-title">{{ t('phoneApp.title') }}</p>
      <p class="gop-sub">{{ t('phoneApp.text') }}</p>
      <button class="btn btn-pill gop-copy" @click="copy">
        <Icon :icon="copied ? 'ph:check-bold' : 'ph:link-simple'" class="h-4 w-4" />
        {{ copied ? t('phoneApp.copied') : t('phoneApp.copy') }}
      </button>
      <!-- Dannify on the phone already: add it to your devices. -->
      <button v-if="devicesShown" class="gop-add link" @click="addPhone">{{ t('devices.phoneAdd') }}</button>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { Icon } from '@iconify/vue'
import qr from '/src/assets/get-android-qr.svg'
import { PHONE_PAGE, phoneDialogOpen } from '/src/model/getOnPhone'
import { openPair, shownOn as devicesShown } from '/src/model/devices/state'
import { copyText } from '/src/model/clipboard'
import { useI18n } from '/src/i18n'

defineProps({ big: { type: Boolean, default: false } })

const { t } = useI18n()
const copied = ref(false)
let timer = 0

function addPhone() {
  phoneDialogOpen.value = false
  openPair('door')
}

async function copy() {
  if (!(await copyText(PHONE_PAGE))) return
  copied.value = true
  clearTimeout(timer)
  timer = setTimeout(() => (copied.value = false), 2000)
}
</script>

<style scoped>
.gop {
  display: flex;
  align-items: center;
  gap: 20px;
}
.gop.is-big {
  flex-direction: column;
  gap: 16px;
  text-align: center;
}
.gop-qr {
  flex: none;
  border-radius: 14px;
  box-shadow: 0 10px 30px rgb(0 0 0 / 0.25);
}
.gop-text {
  min-width: 0;
}
.gop-add {
  display: block;
  margin-top: 10px;
  color: rgb(var(--c-fg) / 0.7);
  font-size: 12.5px;
}
.gop.is-big .gop-add {
  margin-inline: auto;
}
.gop-title {
  font-size: 16px;
  font-weight: 700;
}
.gop.is-big .gop-title {
  font-size: 20px;
  letter-spacing: -0.01em;
}
.gop-sub {
  margin-top: 4px;
  max-width: 340px;
  font-size: 13px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / var(--fg-62));
}
.gop.is-big .gop-sub {
  margin-left: auto;
  margin-right: auto;
}
.gop-copy {
  margin-top: 12px;
}
</style>
