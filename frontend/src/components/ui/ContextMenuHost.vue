<template>
  <Teleport to="body">
    <Transition :name="wasSheet ? 'cm-sheet' : ''">
      <div
        v-if="menu"
        class="cm-layer"
        :class="{ 'is-sheet': menu.sheet }"
        @pointerdown.self="pressedOutside = true"
        @mousedown.self="pressedOutside && close()"
        @click.self="pressedOutside && menu.sheet && close()"
        @wheel="onWheel"
        @contextmenu.prevent.self="close"
      >
        <div
          ref="panel"
          :key="menu.id"
          class="cm menu-surface"
          :class="{ 'cm-sheet': menu.sheet, 'is-dragging': drag.on }"
          role="menu"
          tabindex="-1"
          :style="menu.sheet ? sheetStyle : style"
          @keydown="onKey"
          @contextmenu.prevent
        >
          <!-- A sheet: a handle to swipe it down by, and what it is about. -->
          <div
            v-if="menu.sheet"
            class="cm-grab"
            @pointerdown="dragStart"
            @pointermove="dragMove"
            @pointerup="dragEnd"
            @pointercancel="dragEnd"
          >
            <span class="cm-grab-bar" />
            <div v-if="head" class="cm-head">
              <CoverImage v-if="head.cover" :src="head.cover" :size="48" radius="sm" :round="!!head.round" class="cm-head-art" :class="{ 'is-round': head.round }" />
              <div class="min-w-0">
                <p class="cm-head-title">{{ head.title }}</p>
                <p v-if="head.sub" class="cm-head-sub">{{ head.sub }}</p>
              </div>
            </div>
          </div>
          <!-- A sheet's few most wanted, as big buttons at its top. -->
          <div v-if="tiles.length" class="cm-tiles" :style="{ '--n': tiles.length }">
            <button v-for="tl in tiles" :key="tl.i" class="cm-tile" role="menuitem" :disabled="tl.it.disabled" @click="run(tl.it)">
              <Icon :icon="tl.it.icon" class="cm-tile-icon" />
              <span class="cm-tile-label">{{ tl.it.label }}</span>
            </button>
          </div>
          <template v-for="(it, i) in menu.items" :key="i">
            <template v-if="it.sheetHead || tileAt.has(i) || (tiles.length && it.divider && !rowAfter(i))" />
            <div v-else-if="it.divider" class="cm-sep" role="separator" />
            <div v-else-if="it.header" class="cm-header">{{ it.header }}</div>
            <div v-else-if="it.choices" class="cm-choices" role="group" :aria-label="it.label">
              <button
                v-for="(c, j) in it.choices"
                :key="j"
                class="cm-choice"
                :class="{ 'is-on': c.on }"
                role="menuitem"
                :aria-label="c.label"
                :aria-pressed="c.on ? 'true' : 'false'"
                @click="run(c)"
              >
                {{ c.label }}
              </button>
            </div>
            <button
              v-else
              class="cm-item"
              :class="{ 'is-danger': it.danger, 'is-active': i === active }"
              role="menuitem"
              :disabled="it.disabled"
              @mouseenter="active = i"
              @mouseleave="active = -1"
              @click="run(it)"
            >
              <Icon v-if="it.icon" :icon="it.icon" class="cm-icon" />
              <span v-else class="cm-icon" />
              <span class="cm-label">{{ it.label }}</span>
              <Icon v-if="it.checked" icon="ph:check-bold" class="cm-check" />
              <span v-else-if="it.shortcut && !menu.sheet" class="cm-shortcut">{{ it.shortcut }}</span>
            </button>
          </template>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { ref, reactive, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { Icon } from '@iconify/vue'
import { useRoute } from 'vue-router'
import { useContextMenu } from '/src/model/contextMenu'
import { haptic, isTv } from '/src/desktop/bridge'
import CoverImage from '/src/components/ui/CoverImage.vue'

const { menu, closeContextMenu } = useContextMenu()
const route = useRoute()
const panel = ref(null)
const active = ref(-1)
const style = ref({ left: '0px', top: '0px', visibility: 'hidden' })
// Whether the menu going away was a sheet: it slides down, a popover just goes.
const wasSheet = ref(false)
// A finger that held something to open this is still down: letting go then
// came through as a tap on the layer, and the sheet went as it came. Only a
// press that began out here puts it away.
const pressedOutside = ref(false)

const MARGIN = 8

// On a sheet, up to four items marked as tiles (the lowest numbers first)
// lead as big buttons; the list keeps the rest.
const tiles = computed(() => {
  if (!menu.value || !menu.value.sheet) return []
  return menu.value.items
    .map((it, i) => ({ it, i }))
    .filter(({ it }) => it && typeof it.tile === 'number' && it.icon && !it.divider)
    .sort((a, b) => a.it.tile - b.it.tile)
    .slice(0, 4)
})
const tileAt = computed(() => new Set(tiles.value.map((tl) => tl.i)))
// A line left with nothing of the list before it (its rows went up into
// the tiles) is not drawn.
function rowAfter(i) {
  const items = menu.value.items
  for (let j = i - 1; j >= 0; j--) {
    const it = items[j]
    if (it && !it.sheetHead && !it.divider && !tileAt.value.has(j)) return true
  }
  return false
}

const head = computed(() => {
  const it = menu.value && menu.value.items.find((x) => x.sheetHead)
  return it ? it.sheetHead : null
})

function close() {
  closeContextMenu()
}

function run(item) {
  if (item.disabled) return
  close()
  // Let the menu disappear before the action (dialogs, navigation…).
  requestAnimationFrame(() => item.action && item.action())
}

async function place() {
  style.value = { left: '0px', top: '0px', visibility: 'hidden' }
  active.value = -1
  await nextTick()
  const el = panel.value
  if (!el || !menu.value) return
  if (menu.value.sheet) {
    el.focus({ preventScroll: true })
    return
  }
  const { width, height } = el.getBoundingClientRect()
  const vw = window.innerWidth
  const vh = window.innerHeight
  let x = menu.value.alignRight ? menu.value.x - width : menu.value.x
  let y = menu.value.y
  if (x + width > vw - MARGIN) x = Math.max(MARGIN, menu.value.x - width)
  if (y + height > vh - MARGIN) {
    const flip = typeof menu.value.above === 'number' ? menu.value.above : y
    y = Math.max(MARGIN, flip - height)
  }
  x = Math.min(Math.max(MARGIN, x), vw - width - MARGIN)
  y = Math.min(Math.max(MARGIN, y), vh - height - MARGIN)
  style.value = { left: `${x}px`, top: `${y}px`, visibility: 'visible' }
  // Once it can be seen: what is hidden cannot take the focus, and the arrow
  // keys went to whatever had it before.
  await nextTick()
  el.focus({ preventScroll: true })
  // A remote has nothing to point with: it starts on the first item.
  if (isTv) step(1)
}

// --- A sheet follows the finger down, and goes if let go far or fast enough.
const drag = reactive({ on: false, y0: 0, dy: 0, t0: 0 })
const sheetStyle = computed(() => (drag.dy > 0 ? { transform: `translateY(${drag.dy}px)` } : {}))
function dragStart(e) {
  if (e.pointerType === 'mouse' && e.button !== 0) return
  drag.on = true
  drag.y0 = e.clientY
  drag.dy = 0
  drag.t0 = performance.now()
  e.currentTarget.setPointerCapture?.(e.pointerId)
}
function dragMove(e) {
  if (!drag.on) return
  drag.dy = Math.max(0, e.clientY - drag.y0)
}
function dragEnd() {
  if (!drag.on) return
  drag.on = false
  const speed = drag.dy / Math.max(1, performance.now() - drag.t0)
  const height = panel.value ? panel.value.offsetHeight : 400
  if (drag.dy > Math.min(140, height * 0.3) || (drag.dy > 24 && speed > 0.6)) {
    haptic('gesture-end')
    close()
  }
  drag.dy = 0
}

function onWheel(e) {
  // A sheet scrolls under the wheel; a popover goes, as a native one does.
  if (menu.value && menu.value.sheet && e.target !== e.currentTarget) return
  close()
}

function step(dir) {
  const items = menu.value ? menu.value.items : []
  if (!items.length) return
  let i = active.value
  for (let n = 0; n < items.length; n++) {
    i = (i + dir + items.length) % items.length
    const it = items[i]
    if (!it.divider && !it.header && !it.sheetHead && !it.choices && !it.disabled) {
      active.value = i
      return
    }
  }
}

function onKey(e) {
  e.stopPropagation()
  if (e.key === 'Escape' || e.key === 'Tab') {
    e.preventDefault()
    close()
  } else if (e.key === 'ArrowDown') {
    e.preventDefault()
    step(1)
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    step(-1)
  } else if (e.key === 'Home') {
    e.preventDefault()
    active.value = -1
    step(1)
  } else if (e.key === 'End') {
    e.preventDefault()
    active.value = 0
    step(-1)
  } else if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault()
    const it = menu.value && menu.value.items[active.value]
    if (it && !it.divider && !it.header && !it.sheetHead && !it.choices) run(it)
  }
}

watch(
  () => menu.value && menu.value.id,
  (id) => {
    if (!id) return
    pressedOutside.value = false
    wasSheet.value = !!menu.value.sheet
    if (menu.value.sheet) haptic('long-press')
    place()
  }
)
watch(() => route.fullPath, close)

function onBlur() {
  close()
}
// A popover goes when the window changes size; a sheet stays (the keyboard
// coming or going, or the phone turned, changes it too).
function onResize() {
  if (menu.value && !menu.value.sheet) close()
}
// Escape closes it even when the focus went somewhere else first.
function onWindowKey(e) {
  if (menu.value && e.key === 'Escape') {
    // Said to have been dealt with: the Android app's back button closes
    // the menu and goes no further back.
    e.preventDefault()
    close()
  }
}
onMounted(() => {
  window.addEventListener('blur', onBlur)
  window.addEventListener('resize', onResize)
  window.addEventListener('keydown', onWindowKey)
})
onBeforeUnmount(() => {
  window.removeEventListener('blur', onBlur)
  window.removeEventListener('resize', onResize)
  window.removeEventListener('keydown', onWindowKey)
})
</script>

<style scoped>
.cm-layer {
  position: fixed;
  inset: 0;
  z-index: 1000;
}
.cm {
  position: fixed;
  min-width: 220px;
  max-width: 320px;
  max-height: min(72vh, 560px);
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 4px;
  outline: none;
  animation: cm-in 0.12s var(--ease-out);
}
@keyframes cm-in {
  from {
    opacity: 0;
    transform: translateY(-3px) scale(0.98);
  }
}
.cm-choices {
  display: flex;
  justify-content: space-between;
  gap: 2px;
  padding: 2px 8px 8px;
}
.cm-choice {
  display: grid;
  flex: 1;
  place-items: center;
  height: 46px;
  max-width: 58px;
  border-radius: 50%;
  font-size: 23px;
}
.cm-choice.is-on,
.cm-choice:active {
  background: rgb(var(--c-accent) / 0.2);
}
.cm-item {
  display: flex;
  width: 100%;
  height: 32px;
  align-items: center;
  gap: 10px;
  padding: 0 10px;
  border-radius: 5px;
  font-size: 13px;
  text-align: left;
  color: rgb(var(--c-fg) / 0.92);
}
.cm-item.is-active {
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg));
}
.cm-item:disabled {
  opacity: 0.4;
}
.cm-item.is-danger {
  color: rgb(var(--c-danger));
}
.cm-item.is-danger.is-active {
  background: rgb(var(--c-danger) / 0.12);
}
.cm-icon {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
  opacity: 0.85;
}
.cm-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cm-shortcut {
  font-size: 12px;
  color: rgb(var(--c-fg) / var(--fg-45));
}
.cm-check {
  width: 14px;
  height: 14px;
  color: rgb(var(--c-accent));
}
.cm-sep {
  height: 1px;
  margin: 4px 6px;
  background: rgb(var(--c-tint) / 0.1);
}
.cm-header {
  padding: 6px 10px 4px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: rgb(var(--c-fg) / var(--fg-45));
}

/* --- As a sheet, from the bottom ------------------------------------------- */
.cm-layer.is-sheet {
  background: rgb(0 0 0 / 0.4);
  -webkit-backdrop-filter: blur(10px);
  backdrop-filter: blur(10px);
  transition: opacity 0.22s ease;
  animation: cm-scrim-in 0.22s ease both;
}
@keyframes cm-scrim-in {
  from {
    opacity: 0;
  }
}
.cm.cm-sheet {
  /* A card of glass floating over the page, clear of its edges. */
  left: 10px;
  right: 10px;
  bottom: 0;
  min-width: 0;
  max-width: 640px;
  max-height: 85dvh;
  margin: 0 auto calc(10px + var(--inset-bottom, env(safe-area-inset-bottom, 0px)));
  padding: 0 0 10px;
  border-radius: 28px;
  background: rgb(var(--c-raised) / 0.86);
  -webkit-backdrop-filter: blur(24px) saturate(1.6);
  backdrop-filter: blur(24px) saturate(1.6);
  box-shadow:
    0 18px 50px rgb(0 0 0 / 0.4),
    inset 0 0 0 1px rgb(var(--c-fg) / 0.08);
  animation: cm-sheet-in 0.32s cubic-bezier(0.05, 0.7, 0.1, 1) both;
  transition: transform 0.22s cubic-bezier(0.2, 0, 0, 1);
  touch-action: pan-y;
}
.cm.cm-sheet.is-dragging {
  transition: none;
}
@keyframes cm-sheet-in {
  from {
    transform: translateY(100%);
  }
}
.cm-sheet-leave-active .cm-sheet {
  transition: transform 0.2s cubic-bezier(0.3, 0, 0.8, 0.15);
}
.cm-sheet-leave-to {
  opacity: 0;
}
.cm-sheet-leave-to .cm-sheet {
  transform: translateY(100%) !important;
}
.cm-grab {
  position: sticky;
  top: 0;
  z-index: 1;
  padding: 0 20px 4px;
  background: rgb(var(--c-raised));
  touch-action: none;
}
.cm-grab-bar {
  display: block;
  width: 36px;
  height: 4px;
  margin: 10px auto 10px;
  border-radius: 999px;
  background: rgb(var(--c-fg) / 0.3);
}
.cm-head {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 4px 0 14px;
  border-bottom: 1px solid rgb(var(--c-tint) / 0.08);
}
.cm-head-art {
  width: 48px;
  height: 48px;
  flex-shrink: 0;
}
.cm-head-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 16px;
  font-weight: 700;
  color: rgb(var(--c-fg));
}
.cm-head-sub {
  margin-top: 2px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13.5px;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.cm-sheet .cm-item {
  height: 52px;
  gap: 18px;
  padding: 0 22px;
  border-radius: 0;
  font-size: 15.5px;
}
.cm-sheet .cm-item:active:not(:disabled) {
  background: rgb(var(--c-tint) / 0.1);
}
.cm-sheet .cm-item.is-active {
  background: transparent;
}
.cm-sheet .cm-icon {
  width: 22px;
  height: 22px;
}
.cm-sheet .cm-check {
  width: 18px;
  height: 18px;
}
.cm-sheet .cm-sep {
  margin: 6px 0;
  background: rgb(var(--c-tint) / 0.08);
}
.cm-sheet .cm-header {
  padding: 14px 22px 6px;
  font-size: 12px;
}
@media (prefers-reduced-motion: reduce) {
  .cm.cm-sheet,
  .cm-layer.is-sheet {
    animation-duration: 0.01s;
  }
}

.cm-head-art.is-round {
  border-radius: 999px;
  overflow: hidden;
}
/* A sheet's tiles: tonal squares, a thumb's size, the way Android music
   apps lead their song menus. */
.cm-tiles {
  display: grid;
  grid-template-columns: repeat(var(--n), minmax(0, 1fr));
  gap: 8px;
  padding: 12px 16px 10px;
}
.cm-tile {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 80px;
  padding: 10px 6px;
  border-radius: 18px;
  color: rgb(var(--c-fg));
  background: rgb(var(--c-tint) / 0.08);
  transition: background 0.12s ease, transform 0.12s ease;
}
.cm-tile:active:not(:disabled) {
  background: rgb(var(--c-tint) / 0.14);
  transform: scale(0.97);
}
.cm-tile:disabled {
  opacity: 0.45;
}
.cm-tile-icon {
  width: 24px;
  height: 24px;
}
.cm-tile-label {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.25;
  text-align: center;
}
</style>
