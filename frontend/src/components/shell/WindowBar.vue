<template>
  <!-- The window's own bar, for a screen that covers the whole window (the
       owner's pause, an update that is required): the same height, name and
       buttons as the title bar, and it drags the window like it, so the
       window can still be moved, minimised, maximised and closed. A
       frameless window has nothing else to do it with. macOS draws its own
       buttons over this end, and the bar is there to drag by, as its title
       bar is; Windows' own caption, when it draws one, needs no bar of ours. -->
  <header
    v-if="shown"
    ref="bar"
    class="wbar"
    :class="{ 'is-mac': mac, 'is-inactive': !win.focused }"
    data-window-bar
  >
    <div v-if="!win.nativeFrame" class="wbar-brand">
      <img src="../../assets/dannify-small.svg" alt="" class="wbar-mark drag-none" />
      <span class="wbar-name">Dannify</span>
    </div>
    <WindowControls v-if="!mac" />
  </header>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { bindWindowDrag, desktop, platform } from '/src/desktop/bridge'
import WindowControls from './WindowControls.vue'

const win = desktop.state
const mac = computed(() => platform.value === 'macos')
// macOS reports its own frame (the traffic lights) and still drags by the
// page's bar.
const shown = computed(() => desktop.isDesktop && (mac.value || !win.nativeFrame))

const bar = ref(null)
let unbind = () => {}
watch(
  bar,
  (el) => {
    unbind()
    unbind = el ? bindWindowDrag(el) : () => {}
  },
  { flush: 'post' }
)
onBeforeUnmount(() => unbind())
</script>

<style scoped>
.wbar {
  /* Always on the gate's dark glass, whatever the theme: light glyphs. */
  --c-fg: 240 240 243;
  --c-tint: 255 255 255;
  --fg-40: 0.4;
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 3;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: var(--titlebar-h, 44px);
  padding-left: 14px;
  color: rgb(var(--c-fg));
  /* The window's drag area: nothing here is text to select. */
  user-select: none;
  -webkit-user-select: none;
}
.wbar.is-mac {
  /* Room for the traffic lights, which sit over this end on macOS. */
  padding-left: 78px;
}
.wbar-brand {
  display: flex;
  align-items: center;
  gap: 8px;
  pointer-events: none;
  transition: opacity 0.15s ease;
}
.wbar-mark {
  width: 18px;
  height: 18px;
}
.wbar-name {
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.01em;
  color: rgb(var(--c-fg) / 0.85);
}
.wbar.is-inactive .wbar-brand {
  opacity: 0.55;
}
.wbar :deep(.wc) {
  height: 100%;
}
</style>
