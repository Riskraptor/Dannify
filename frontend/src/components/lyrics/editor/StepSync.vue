<template>
  <!-- The step's own focus point: the keys work from anywhere in the
       editor, and a tap that lifts the focus off a button lands here. -->
  <section ref="root" class="step-body" data-sync-home tabindex="-1" :aria-label="t('publish.step.sync')">
    <div class="sync">
      <SyncTransport class="sync-transport" />
      <div class="sync-main">
        <div class="sync-side">
          <SyncTapCard />
          <SyncProgress />
        </div>
        <SyncLineList class="sync-list" />
      </div>
    </div>

    <!-- A finger's way to time a line: the big button where the thumb is,
         never moving under it, and the line just timed set a little earlier
         or later beside it. Stamped as the finger lands, not as it lifts. -->
    <div class="tap-pad">
      <button class="tap-nudge press" :aria-label="t('publish.earlier')" @click="nudgeLast(-NUDGE_STEP)">
        <Icon icon="ph:minus-bold" class="h-4 w-4" />
        <span>0.1 s</span>
      </button>
      <button class="tap-big" @pointerdown.prevent="stampNow" @click="onTapClick">
        <Icon icon="ph:hand-tap-bold" class="h-6 w-6" />
        <span>{{ t('publish.tapNow') }}</span>
      </button>
      <button class="tap-nudge press" :aria-label="t('publish.later')" @click="nudgeLast(NUDGE_STEP)">
        <Icon icon="ph:plus-bold" class="h-4 w-4" />
        <span>0.1 s</span>
      </button>
    </div>

    <EditorFooter>
      <template #start>
        <button class="btn-ghost press" @click="s.back">
          <Icon icon="ph:arrow-left-bold" class="h-4 w-4" />
          {{ t('publish.back') }}
        </button>
      </template>
      <template v-if="remaining > 0" #hint>{{ t('publish.needTimed', { count: remaining }) }}</template>
      <button class="btn-accent press" :disabled="!s.canReview.value" @click="s.goPhase(REVIEW)">
        {{ t('publish.next.review') }}
        <Icon icon="ph:arrow-right-bold" class="h-4 w-4" />
      </button>
    </EditorFooter>
  </section>
</template>

<script setup>
import { ref, computed, inject, onMounted } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { LYRICS_EDITOR, REVIEW } from '/src/model/lyrics/useLyricsSubmit'
import { NUDGE_STEP } from '/src/model/lyrics/timing'
import { haptic } from '/src/desktop/bridge'
import EditorFooter from './EditorFooter.vue'
import SyncTransport from './SyncTransport.vue'
import SyncTapCard from './SyncTapCard.vue'
import SyncProgress from './SyncProgress.vue'
import SyncLineList from './SyncLineList.vue'

const { t } = useI18n()
const { s, session } = inject(LYRICS_EDITOR)

const root = ref(null)
// How many more lines must be timed before it can be checked over.
const remaining = computed(() => Math.max(0, s.needTimed.value - s.editor.timed.value))

onMounted(() => root.value?.focus({ preventScroll: true }))

function stampNow() {
  session.stamp()
  haptic('tap')
}
// A click with no pointer behind it (Enter or Space on the focused button):
// the pointer's own press has stamped already.
function onTapClick(e) {
  if (e.detail === 0) stampNow()
}
// The line just timed: the one in hand if it has its time, else the one
// before it (a tap moves on to the next line, still untimed).
function nudgeLast(delta) {
  const ed = s.editor
  const at = ed.active.value
  const here = ed.lines.value[at]
  const i = here && here.time != null ? at : at - 1
  const line = ed.lines.value[i]
  if (!line || line.time == null) return
  if (i !== at) ed.setActive(i)
  session.nudge(delta)
  if (i !== at) ed.setActive(at)
  haptic('tick')
}
</script>

<style scoped>
.step-body {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  outline: none;
}
.sync {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  gap: 14px;
  padding: 14px 18px 0;
  overflow-y: auto;
}
.sync-main {
  display: grid;
  grid-template-columns: minmax(280px, 360px) minmax(0, 1fr);
  gap: 18px;
  min-height: 0;
  flex: 1;
}
.sync-side {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-height: 0;
  padding-bottom: 14px;
  overflow-y: auto;
}
.sync-list {
  border-left: 1px solid rgb(var(--c-tint) / 0.07);
  padding-left: 12px;
}
/* One column: the card, then the lines, which keep at least a few rows'
   worth of room and scroll inside it. */
@container editor (max-width: 720px) {
  .sync {
    gap: 12px;
    padding-top: 12px;
  }
  .sync-main {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .sync-side {
    flex: none;
    gap: 10px;
    overflow: visible;
    padding-bottom: 0;
  }
  .sync-list {
    flex: 1 0 168px;
    border-left: 0;
    border-top: 1px solid rgb(var(--c-tint) / 0.07);
    padding-left: 0;
    padding-top: 6px;
  }
}

/* The finger's pad: only on a touch screen (a keyboard has Space and the
   arrows, a mouse the card's button). */
.tap-pad {
  display: none;
}
@media (hover: none) and (pointer: coarse) {
  .tap-pad {
    display: flex;
    flex-shrink: 0;
    align-items: stretch;
    gap: 8px;
    padding: 10px 14px 4px;
  }
  .tap-big {
    display: flex;
    flex: 1;
    align-items: center;
    justify-content: center;
    gap: 10px;
    min-height: 76px;
    border-radius: 22px;
    background: rgb(var(--c-accent));
    color: rgb(var(--c-accent-fg));
    font-size: 17px;
    font-weight: 800;
    touch-action: manipulation;
    transition: transform 0.08s ease;
  }
  .tap-big:active {
    transform: scale(0.97);
  }
  .tap-nudge {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 2px;
    width: 64px;
    border-radius: 16px;
    background: rgb(var(--c-tint) / 0.08);
    font-size: 12.5px;
    font-weight: 700;
    color: rgb(var(--c-fg) / 0.85);
    touch-action: manipulation;
  }
}
</style>
