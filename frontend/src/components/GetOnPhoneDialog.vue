<template>
  <Teleport to="body">
    <transition name="dlg">
      <div v-if="phoneDialogOpen" class="gpd-layer" @mousedown.self="close">
        <div
          ref="box"
          class="gpd menu-surface"
          role="dialog"
          aria-modal="true"
          :aria-label="t('phoneApp.title')"
          tabindex="-1"
          @keydown.stop="onKey"
        >
          <button class="icon-btn gpd-close" :title="t('common.close')" :aria-label="t('common.close')" @click="close">
            <Icon icon="ph:x" class="h-4 w-4" />
          </button>
          <GetOnPhone big />
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<script setup>
import { ref, watch, nextTick } from 'vue'
import { Icon } from '@iconify/vue'
import GetOnPhone from '/src/components/GetOnPhone.vue'
import { phoneDialogOpen } from '/src/model/getOnPhone'
import { rememberFocus, trapTab } from '/src/model/focusTrap'
import { useI18n } from '/src/i18n'

const { t } = useI18n()
const box = ref(null)
let giveBack = null

function close() {
  phoneDialogOpen.value = false
}
function onKey(e) {
  if (e.key === 'Escape') {
    e.preventDefault()
    close()
    return
  }
  trapTab(e, box.value)
}
watch(
  phoneDialogOpen,
  async (open) => {
    if (!open) {
      const back = giveBack
      giveBack = null
      back?.()
      return
    }
    giveBack = rememberFocus()
    await nextTick()
    box.value && box.value.focus()
  },
  // Loaded the first time it is opened (App.vue), so already open then.
  { immediate: true }
)
</script>

<style scoped>
.gpd-layer {
  position: fixed;
  inset: 0;
  z-index: 1100;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgb(0 0 0 / 0.45);
}
.gpd {
  position: relative;
  width: min(380px, 100%);
  padding: 32px 28px 26px;
  outline: none;
}
.gpd-close {
  position: absolute;
  top: 10px;
  right: 10px;
}
.dlg-enter-active,
.dlg-leave-active {
  transition: opacity 0.14s ease;
}
.dlg-enter-from,
.dlg-leave-to {
  opacity: 0;
}
</style>
