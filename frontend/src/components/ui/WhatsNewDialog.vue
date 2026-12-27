<template>
  <Teleport to="body">
    <transition name="dlg">
      <div v-if="shown" class="wnd-layer" :class="{ 'is-sheet': sheet }" @mousedown.self="close">
        <!-- A release with something new in it is welcomed: confetti, or
             the day's own weather on a special day. On a phone, a calm sheet
             from the bottom instead, like an app's own "what's new". -->
        <Particles v-if="shown.celebrate && !sheet" :look="look" :count="look.motion === 'burst' ? 80 : 70" />
        <div
          ref="box"
          v-overlay-scroll
          class="wnd menu-surface"
          :class="{ 'is-celebrating': shown.celebrate }"
          role="dialog"
          aria-modal="true"
          :aria-label="t('update.whatsNewTitle', { version: shown.version })"
          tabindex="-1"
          @keydown.stop="onKey"
        >
          <span v-if="sheet" class="wnd-grip" aria-hidden="true" />
          <button v-else class="icon-btn wnd-close" :title="t('common.close')" :aria-label="t('common.close')" @click="close">
            <Icon icon="ph:x" class="h-4 w-4" />
          </button>
          <header v-if="shown.celebrate || sheet" class="wnd-hero">
            <img v-if="sheet" src="../../assets/dannify.svg" alt="" class="wnd-hero-icon drag-none" />
            <span v-else class="wnd-hero-mark"><Icon :icon="occasion ? occasion.icon : 'ph:sparkle-fill'" class="h-7 w-7" /></span>
            <p v-if="shown.celebrate" class="wnd-hero-eyebrow">
              {{ occasion ? wordsFor(occasion, t, locale).title : t('update.welcomeEyebrow') }}
            </p>
            <h2 class="wnd-hero-title">
              {{ shown.celebrate ? t('update.welcomeTitle', { version: shown.version }) : t('update.whatsNewTitle', { version: shown.version }) }}
            </h2>
          </header>
          <!-- The release's notes, or, when they cannot be had, what the
               version brought in Dannify's own words. -->
          <WhatsNew v-if="hasReleaseNotes" :version="shown.version" :notes="shown.notes" flat :bare="!!shown.celebrate || sheet" />
          <ul v-else class="wnd-list">
            <li v-for="(h, i) in highlights" :key="h.id" :style="{ '--i': i }">
              <span class="wnd-list-icon"><Icon :icon="h.icon" class="h-[18px] w-[18px]" /></span>
              <span class="min-w-0">
                <span class="wnd-list-title">{{ t(`tour.${h.id}Title`) }}</span>
                <span class="wnd-list-text">{{ t(`tour.${h.id}Text`) }}</span>
              </span>
            </li>
          </ul>
          <div class="wnd-actions">
            <!-- After a big update: the new things, shown where they are. -->
            <button v-if="shown.celebrate && canShow" class="btn btn-pill press px-5" @click="close">
              {{ t('update.gotIt') }}
            </button>
            <button v-if="shown.celebrate && canShow" ref="okBtn" class="btn-accent btn-pill press px-5" @click="showMe">
              <Icon icon="ph:compass-fill" class="h-4 w-4" />
              {{ t('tour.showMe') }}
            </button>
            <button v-if="!shown.celebrate || !canShow" ref="okBtn" class="btn-accent btn-pill press px-5" @click="close">
              {{ t('update.gotIt') }}
            </button>
          </div>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<script setup>
import { startTour } from '/src/model/tour'
import { computed, nextTick, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { markWhatsNewSeen, whatsNew } from '/src/model/updates'
import { paused } from '/src/model/control'
import { useOnboarding } from '/src/model/onboarding'
import { highlightsOf } from '/src/components/tour/steps'
import { hasNotes, readNotes } from '/src/model/releaseNotes'
import { useUi } from '/src/model/ui'
import { rememberFocus, trapTab } from '/src/model/focusTrap'
import { useI18n } from '/src/i18n'
import WhatsNew from '/src/components/ui/WhatsNew.vue'
import Particles from '/src/components/ui/Particles.vue'
import { lookOf, today, wordsFor } from '/src/model/occasions'
import { opensAsSheet } from '/src/model/contextMenu'

// "What's new", once, after Dannify has updated itself (model/updates.js):
// never over the first-run welcome or a pause of the owner's, so it waits
// for them to be over. Its "Show me" walks through this version's new
// things, where they are (the "new" tour).

const { t, locale } = useI18n()
const onboarding = useOnboarding()
const ui = useUi()
const shown = computed(() => (whatsNew.value && !paused.value && !onboarding.show.value ? whatsNew.value : null))
const hasReleaseNotes = computed(() => !!shown.value && hasNotes(readNotes(shown.value.notes)))
const highlights = computed(() => (shown.value ? highlightsOf(shown.value.version, ui.isCompact.value) : []))
// A tour to show: this version's (a later one's tour would point elsewhere).
const canShow = computed(() => !!shown.value && highlightsOf(shown.value.version).length > 0)
const sheet = computed(() => !!shown.value && opensAsSheet(null))
const occasion = computed(() => today.value)
const look = computed(() => (occasion.value ? occasion.value.look : lookOf({ look: 'confetti' })))
const box = ref(null)
const okBtn = ref(null)
let giveBack = null

function close() {
  whatsNew.value = null
}
function showMe() {
  const version = shown.value && shown.value.version
  close()
  setTimeout(() => startTour('new', version), 250)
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
  shown,
  async (now) => {
    if (!now) {
      const back = giveBack
      giveBack = null
      back?.()
      return
    }
    giveBack = rememberFocus()
    // On screen: never again for this version.
    markWhatsNewSeen(now.version)
    await nextTick()
    // Focus the button without scrolling to it: a long list of what is new
    // opened scrolled to its foot, its top and title cut off.
    ;(okBtn.value || box.value)?.focus({ preventScroll: true })
    if (box.value) box.value.scrollTop = 0
  },
  // Loaded the first time it is shown (App.vue), so already showing then.
  { immediate: true }
)
</script>

<style scoped>
.wnd-layer {
  position: fixed;
  inset: 0;
  z-index: 1100;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgb(0 0 0 / 0.5);
}
.wnd {
  position: relative;
  width: min(680px, 100%);
  max-height: min(84vh, 760px);
  overflow-y: auto;
  padding: 24px 24px 20px;
  border-radius: 18px;
  background:
    radial-gradient(90% 60% at 0% 0%, rgb(var(--c-accent) / 0.16), transparent 70%),
    rgb(var(--c-elev));
}
.wnd {
  z-index: 1;
}
.wnd.is-celebrating {
  background:
    radial-gradient(110% 70% at 50% 0%, rgb(var(--c-accent) / 0.3), transparent 70%),
    rgb(var(--c-elev));
}
.wnd-hero {
  display: grid;
  justify-items: center;
  gap: 6px;
  margin: 6px 0 18px;
  text-align: center;
}
.wnd-hero-mark {
  display: grid;
  place-items: center;
  width: 60px;
  height: 60px;
  border-radius: 18px;
  color: rgb(var(--c-accent-fg, 0 0 0));
  background: rgb(var(--c-accent));
  box-shadow: 0 14px 34px rgb(var(--c-accent) / 0.35);
  animation: wnd-pop 0.6s cubic-bezier(0.2, 0.9, 0.2, 1.25) both;
}
.wnd-hero-eyebrow {
  margin-top: 6px;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: rgb(var(--c-accent));
}
.wnd-hero-title {
  font-size: clamp(24px, 4vw, 32px);
  font-weight: 900;
  letter-spacing: -0.02em;
}
@keyframes wnd-pop {
  from {
    opacity: 0;
    transform: scale(0.5) rotate(-12deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .wnd-hero-mark {
    animation: none;
  }
}
.wnd-close {
  position: absolute;
  top: 14px;
  right: 14px;
}
/* The button stays in reach at the foot while a long list scrolls under it. */
.wnd-actions {
  position: sticky;
  bottom: -20px;
  z-index: 1;
  display: flex;
  justify-content: flex-end;
  margin: 6px -24px -20px;
  padding: 14px 24px 20px;
  background: linear-gradient(to bottom, rgb(var(--c-elev) / 0), rgb(var(--c-elev)) 45%);
}
@media (width <= 560px) {
  .wnd {
    padding: 20px 16px 16px;
  }
  .wnd-actions {
    bottom: -16px;
    margin: 6px -16px -16px;
    padding: 14px 16px 16px;
  }
}

.wnd-layer {
  padding-top: calc(24px + var(--inset-top, 0px));
  padding-bottom: calc(24px + var(--inset-bottom, 0px));
}

/* --- On a phone: a sheet from the bottom ----------------------------------- */
.wnd-layer.is-sheet {
  place-items: end center;
  padding: calc(24px + var(--inset-top, 0px)) 0 0;
}
.is-sheet .wnd {
  width: 100%;
  max-width: 560px;
  max-height: 92dvh;
  padding: 0 20px;
  border: 0;
  border-radius: 28px 28px 0 0;
  background: rgb(var(--c-raised));
  animation: wnd-sheet-in 0.34s cubic-bezier(0.05, 0.7, 0.1, 1) both;
}
@keyframes wnd-sheet-in {
  from {
    transform: translateY(100%);
  }
}
.wnd-grip {
  display: block;
  width: 36px;
  height: 4px;
  margin: 10px auto 8px;
  border-radius: 999px;
  background: rgb(var(--c-fg) / 0.3);
}
.is-sheet .wnd-hero {
  margin: 10px 0 14px;
}
.wnd-hero-icon {
  width: 72px;
  height: 72px;
  border-radius: 20px;
  box-shadow: 0 12px 30px rgb(0 0 0 / 0.35);
}
.is-sheet .wnd-hero-title {
  font-size: 24px;
  font-weight: 800;
}
.is-sheet .wnd-actions {
  bottom: 0;
  flex-direction: column-reverse;
  gap: 10px;
  margin: 6px -20px 0;
  padding: 14px 20px calc(16px + var(--inset-bottom, 0px));
  background: linear-gradient(to bottom, rgb(var(--c-raised) / 0), rgb(var(--c-raised)) 30%);
}
.is-sheet .wnd-actions button {
  width: 100%;
  height: 52px;
  justify-content: center;
  font-size: 16px;
  font-weight: 700;
}
@media (prefers-reduced-motion: reduce) {
  .is-sheet .wnd {
    animation-duration: 0.01s;
  }
}

/* What the version brought, in Dannify's own words. */
.wnd-list {
  display: grid;
  gap: 14px;
  margin: 4px 0 6px;
}
.wnd-list li {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  animation: wnd-item 0.34s cubic-bezier(0.2, 0.7, 0.2, 1) both;
  animation-delay: calc(var(--i) * 60ms + 120ms);
}
.wnd-list-icon {
  display: grid;
  width: 40px;
  height: 40px;
  flex: none;
  place-items: center;
  border-radius: 12px;
  color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.14);
}
.wnd-list-title,
.wnd-list-text {
  display: block;
}
.wnd-list-title {
  font-size: 15px;
  font-weight: 700;
  line-height: 1.3;
}
.wnd-list-text {
  margin-top: 3px;
  font-size: 13.5px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / var(--fg-60, 0.62));
}
@keyframes wnd-item {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
}
@media (prefers-reduced-motion: reduce) {
  .wnd-list li {
    animation: none;
  }
}
</style>
