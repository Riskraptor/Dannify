<template>
  <!-- Your Soundtrack, when it has something to show (model/storyNudge.js):
       what it is about, a picture from it, and the way in. -->
  <transition name="stm">
    <section v-if="m" class="stm-wrap view-pad">
      <article class="stm" :class="`is-${m.kind}`" @click="open">
        <div class="stm-words">
          <p class="stm-eyebrow">
            <Icon :icon="view.icon" class="h-4 w-4" />
            {{ t('recap.nav') }}
          </p>
          <h2 class="stm-title">{{ view.title }}</h2>
          <p class="stm-text">{{ view.text }}</p>
          <div class="stm-actions">
            <button class="stm-go press" @click.stop="open">
              {{ t('story.nudgeSee') }}
              <Icon icon="ph:arrow-right-bold" class="h-4 w-4" />
            </button>
            <button class="stm-later" @click.stop="later">{{ t('story.momentLater') }}</button>
          </div>
        </div>
        <CoverImage v-if="m.cover" :src="momentCover(m)" radius="md" class="stm-art" />
        <span v-else class="stm-art stm-glyph"><Icon :icon="view.icon" class="h-10 w-10" /></span>
      </article>
    </section>
  </transition>
</template>

<script setup>
import { computed } from 'vue'
import { Icon } from '@iconify/vue'
import { moment, momentCover, momentView, openMoment, dismissMoment } from '/src/model/storyNudge'
import { haptic } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'
import CoverImage from '/src/components/ui/CoverImage.vue'

const { t } = useI18n()
const m = computed(() => moment.value)
const view = computed(() => (m.value ? momentView(m.value) : {}))

function open() {
  haptic('confirm')
  openMoment()
}
function later() {
  haptic('tap')
  dismissMoment()
}
</script>

<style scoped>
.stm-wrap {
  margin: 4px 0 22px;
}
.stm {
  --stm-a: #1db954;
  --stm-b: #0f766e;
  position: relative;
  display: flex;
  align-items: center;
  gap: 16px;
  overflow: hidden;
  padding: 18px 18px 16px 20px;
  border-radius: 20px;
  color: #fff;
  cursor: pointer;
  background:
    radial-gradient(120% 140% at 100% 0%, rgb(255 255 255 / 0.16), transparent 55%),
    linear-gradient(135deg, var(--stm-a), var(--stm-b));
  box-shadow: 0 14px 34px -14px var(--stm-b);
}
.stm.is-week {
  --stm-a: #6366f1;
  --stm-b: #7e22ce;
}
.stm.is-month {
  --stm-a: #f97316;
  --stm-b: #db2777;
}
.stm.is-year {
  --stm-a: #eab308;
  --stm-b: #dc2626;
}
.stm.is-hours {
  --stm-a: #0ea5e9;
  --stm-b: #2563eb;
}
.stm.is-top {
  --stm-a: #a855f7;
  --stm-b: #db2777;
}
.stm-words {
  min-width: 0;
  flex: 1;
}
.stm-eyebrow {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: rgb(255 255 255 / 0.85);
}
.stm-title {
  margin-top: 6px;
  font-size: 21px;
  font-weight: 800;
  line-height: 1.2;
  letter-spacing: -0.01em;
}
.stm-text {
  margin-top: 6px;
  font-size: 14px;
  line-height: 1.45;
  color: rgb(255 255 255 / 0.88);
}
.stm-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 14px;
}
.stm-go {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 38px;
  padding: 0 16px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 700;
  color: #111;
  background: #fff;
}
.stm-later {
  height: 38px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 600;
  color: rgb(255 255 255 / 0.85);
}
.stm-later:hover,
.stm-later:active {
  background: rgb(255 255 255 / 0.12);
}
.stm-art {
  width: 96px;
  height: 96px;
  flex-shrink: 0;
  transform: rotate(4deg);
  box-shadow: 0 12px 26px rgb(0 0 0 / 0.35);
}
.stm-glyph {
  display: grid;
  place-items: center;
  border-radius: 18px;
  background: rgb(255 255 255 / 0.16);
}
@media (width <= 380px) {
  .stm-art {
    width: 76px;
    height: 76px;
  }
}
.stm-enter-active,
.stm-leave-active {
  transition:
    opacity 0.25s ease,
    transform 0.3s cubic-bezier(0.2, 0, 0, 1);
}
.stm-enter-from,
.stm-leave-to {
  opacity: 0;
  transform: translateY(-8px) scale(0.98);
}
</style>
