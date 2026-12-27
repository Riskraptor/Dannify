<template>
  <!-- The phone's places, at the thumb, on a pane of frosted glass: a lens
       slides to the place you are in, stretching as it goes. Search is its
       own round button beside them. Scrolled down, the bar folds to the place
       you are in (the dock, App.vue), and a tap on it opens it out again. -->
  <nav class="pnav" :class="{ 'is-folded': folded }" :aria-label="t('nav.navigation')">
    <div ref="bar" class="pnav-bar glass">
      <span class="pnav-lens" :class="{ 'is-off': !lensOn }" :style="lensStyle" aria-hidden="true" />
      <button
        v-for="it in items"
        :key="it.id"
        :ref="(el) => (buttons[it.id] = el)"
        class="pnav-item"
        :class="{ 'is-on': ui.tab.value === it.id, 'is-hidden': folded && it.id !== shownTab }"
        :aria-current="ui.tab.value === it.id ? 'page' : undefined"
        :aria-label="it.label"
        :data-tour="it.tour"
        @click="onItem(it.id)"
      >
        <span class="pnav-icons">
          <Icon :icon="it.off" class="pnav-icon pnav-off" />
          <Icon :icon="it.on" class="pnav-icon pnav-on" />
        </span>
        <span class="pnav-label">{{ it.label }}</span>
      </button>
    </div>
    <button
      class="pnav-search glass"
      :class="{ 'is-on': ui.tab.value === 'search' }"
      :aria-current="ui.tab.value === 'search' ? 'page' : undefined"
      :aria-label="t('nav.search')"
      @click="go('search')"
    >
      <Icon :icon="ui.tab.value === 'search' ? 'ph:magnifying-glass-bold' : 'ph:magnifying-glass'" class="pnav-icon" />
    </button>
  </nav>
</template>

<script setup>
import { computed, inject, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Icon } from '@iconify/vue'
import { useUi, TAB_ROOTS } from '/src/model/ui'
import { haptic } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'

const props = defineProps({
  // Folded to the place you are in (scrolled down, with a song playing).
  folded: { type: Boolean, default: false },
})
const emit = defineEmits(['unfold'])

const { t } = useI18n()
const ui = useUi()
const route = useRoute()
const router = useRouter()
const scroller = inject('viewScroller', null)

const items = computed(() => [
  { id: 'home', label: t('nav.home'), off: 'ph:house', on: 'ph:house-fill' },
  { id: 'library', label: t('phone.library'), off: 'ph:books', on: 'ph:books-fill', tour: 'library' },
  { id: 'you', label: t('phone.you'), off: 'ph:chart-bar', on: 'ph:chart-bar-fill', tour: 'nav-stats' },
])
// Folded, the bar keeps one place: the one you are in (Home from Search).
const shownTab = computed(() => (ui.tab.value === 'search' ? 'home' : ui.tab.value))

// --- The lens ------------------------------------------------------------------
// It moves on two edges: the one in front leads, quick; the one behind
// follows, slower, so it stretches on its way and settles round.
const bar = ref(null)
const buttons = reactive({})
const lens = reactive({ left: 0, right: 0, lead: 'r' })
const lensOn = computed(() => ui.tab.value !== 'search' || props.folded)
const lensStyle = computed(() => ({
  left: `${lens.left}px`,
  right: `${lens.right}px`,
  '--lens-l': lens.lead === 'l' ? '0.26s' : '0.48s',
  '--lens-r': lens.lead === 'r' ? '0.26s' : '0.48s',
}))

function place() {
  const box = bar.value
  const el = buttons[props.folded ? shownTab.value : ui.tab.value] || buttons[shownTab.value]
  if (!box || !el) return
  const w = box.clientWidth
  const left = el.offsetLeft + 4
  const right = w - (el.offsetLeft + el.offsetWidth) + 4
  lens.lead = left > lens.left ? 'r' : 'l'
  lens.left = left
  lens.right = right
}
watch([() => ui.tab.value, () => props.folded], () => nextTick(place))
let sizes = null
onMounted(() => {
  nextTick(place)
  if (window.ResizeObserver && bar.value) {
    sizes = new ResizeObserver(() => place())
    sizes.observe(bar.value)
  }
})
onBeforeUnmount(() => sizes && sizes.disconnect())

// A place you are not in: where you left it, scrolled as it was. The one you
// are in: its first page; on its first page, the top; at the top of Search,
// the search field.
function go(id) {
  haptic('tick')
  const root = TAB_ROOTS[id]
  // Another place, as it was left; the one you are in, its first page.
  if (ui.tab.value !== id || route.name !== root.name || ui.tabDepth() > 1) {
    ui.switchTab(id, router)
    return
  }
  const el = scroller && scroller.value
  if (el && el.scrollTop > 4) {
    el.scrollTo({ top: 0, behavior: 'smooth' })
    return
  }
  if (id === 'search') ui.focusSearch()
}
function onItem(id) {
  // Folded: the place you are in opens the bar out again.
  if (props.folded) {
    emit('unfold')
    return
  }
  go(id)
}
</script>

<style scoped>
.pnav {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 64px;
}
/* Frosted glass, laid on the page: what is under it shows through. */
.glass {
  position: relative;
  background: rgb(var(--c-panel) / 0.62);
  -webkit-backdrop-filter: blur(22px) saturate(1.7);
  backdrop-filter: blur(22px) saturate(1.7);
  box-shadow:
    0 10px 26px rgb(0 0 0 / 0.28),
    0 2px 6px rgb(0 0 0 / 0.16),
    inset 0 0 0 1px rgb(var(--c-fg) / 0.08),
    inset 0 1px 0 rgb(255 255 255 / 0.1);
}
.pnav-bar {
  display: flex;
  flex: 1;
  min-width: 0;
  height: 64px;
  padding: 0 4px;
  border-radius: 32px;
  transition:
    flex-basis 0.4s var(--dock-ease, cubic-bezier(0.2, 0, 0, 1)),
    max-width 0.4s var(--dock-ease, cubic-bezier(0.2, 0, 0, 1)),
    border-radius 0.4s var(--dock-ease, cubic-bezier(0.2, 0, 0, 1));
  max-width: 100%;
}
/* Folded: the place you are in at one end, search at the other, and the
   mini player between them (App.vue). */
.pnav.is-folded {
  justify-content: space-between;
}
.pnav.is-folded .pnav-bar {
  flex: 0 0 64px;
  max-width: 64px;
  padding: 0;
}
.pnav-lens {
  position: absolute;
  top: 5px;
  bottom: 5px;
  border-radius: 26px;
  background: rgb(var(--c-fg) / 0.1);
  box-shadow: inset 0 0 0 1px rgb(var(--c-fg) / 0.08);
  transition:
    left var(--lens-l) cubic-bezier(0.2, 0.9, 0.25, 1),
    right var(--lens-r) cubic-bezier(0.2, 0.9, 0.25, 1),
    opacity 0.2s ease;
}
.pnav-lens.is-off {
  opacity: 0;
}
.pnav.is-folded .pnav-lens {
  opacity: 0;
}
.pnav-item {
  position: relative;
  z-index: 1;
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  min-width: 0;
  color: rgb(var(--c-fg) / 0.62);
  -webkit-tap-highlight-color: transparent;
  touch-action: manipulation;
  transition:
    color 0.25s ease,
    opacity 0.2s ease,
    flex-grow 0.42s var(--ease-out);
}
.pnav-item.is-on {
  color: rgb(var(--c-fg));
}
.pnav-item.is-hidden {
  flex-grow: 0.0001;
  opacity: 0;
  pointer-events: none;
}
.pnav-icons {
  position: relative;
  display: grid;
  width: 26px;
  height: 26px;
  transition: transform 0.4s cubic-bezier(0.3, 1.4, 0.5, 1);
}
.pnav-item:active .pnav-icons {
  transform: scale(0.88);
}
.pnav-icon {
  grid-area: 1 / 1;
  width: 26px;
  height: 26px;
  transition: opacity 0.28s ease;
}
.pnav-on {
  opacity: 0;
}
.pnav-item.is-on .pnav-on {
  opacity: 1;
}
.pnav-item.is-on .pnav-off {
  opacity: 0;
}
.pnav-label {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11.5px;
  font-weight: 650;
  letter-spacing: 0.01em;
  transition: opacity 0.2s ease;
}
.pnav.is-folded .pnav-label {
  opacity: 0;
}
.pnav.is-folded .pnav-icons {
  transform: translateY(8px);
}
.pnav.is-folded .pnav-item:active .pnav-icons {
  transform: translateY(8px) scale(0.88);
}
.pnav-search {
  display: grid;
  flex: 0 0 64px;
  place-items: center;
  width: 64px;
  height: 64px;
  border-radius: 50%;
  color: rgb(var(--c-fg));
  -webkit-tap-highlight-color: transparent;
  touch-action: manipulation;
  transition:
    transform 0.4s cubic-bezier(0.3, 1.4, 0.5, 1),
    background-color 0.25s ease,
    width 0.42s var(--ease-out),
    height 0.42s var(--ease-out),
    flex-basis 0.42s var(--ease-out);
}
.pnav-search:active {
  transform: scale(0.9);
}
.pnav-search.is-on {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-on-accent, 255 255 255));
}

/* A phone on its side: the places beside the mini player, and their names
   still there for whoever reads the screen out loud. */
@media (orientation: landscape) and (max-height: 500px) {
  .pnav {
    flex: 0 0 auto;
    width: min(340px, 46vw);
    height: 52px;
  }
  .pnav-bar {
    height: 52px;
    border-radius: 26px;
  }
  .pnav-search {
    flex-basis: 52px;
    width: 52px;
    height: 52px;
  }
  .pnav-label {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
}
</style>
