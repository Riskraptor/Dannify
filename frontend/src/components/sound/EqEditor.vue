<template>
  <!-- The equalizer's controls, in the sound panel and in Settings alike:
       the graph, the ready-made sounds, bass and treble, the headphones'
       correction and the pre-amp. Choosing headphones opens their search
       in its place. -->
  <HeadphonePicker v-if="picking" @back="picking = false" />
  <div v-else class="eqe" :class="{ 'is-compact': compact }">
    <EqGraph
      :on="eq.on"
      :gains="eq.gains"
      :live="live"
      :correction="!!(hp && hp.on)"
      :extra="[eq.bass, eq.treble, hp && hp.name]"
      @band="(i, db) => setEqBand(i, db)"
    />
    <p v-if="!touch" class="eqe-hint">{{ t('sound.graphHint') }}</p>

    <!-- Two rows that slide sideways together, ending in Save. -->
    <div ref="chips" class="eqe-chips" role="radiogroup" :aria-label="t('settings.equalizer')">
      <button
        v-for="name in PRESET_NAMES"
        :key="name"
        class="chip eqe-chip"
        role="radio"
        :aria-checked="eq.on && eq.preset === name ? 'true' : 'false'"
        :class="{ 'is-active': eq.on && eq.preset === name }"
        @click="setEqPreset(name, EQ_PRESETS[name])"
      >
        {{ t(`settings.eqPreset.${name}`) }}
      </button>
      <button
        v-for="p in eqUserPresets"
        :key="'u' + p.name"
        class="chip eqe-chip is-mine"
        role="radio"
        :aria-checked="eq.on && eq.preset === 'user:' + p.name ? 'true' : 'false'"
        :class="{ 'is-active': eq.on && eq.preset === 'user:' + p.name }"
        :title="t('sound.presetMenuHint')"
        @click="setEqPreset('user:' + p.name)"
        @contextmenu.prevent="onPresetMenu($event, p)"
      >
        <Icon icon="ph:star-fill" class="h-3 w-3" />
        {{ p.name }}
      </button>
      <button class="chip eqe-chip is-save" :title="t('sound.savePreset')" @click="savePreset">
        <Icon icon="ph:plus" class="h-3.5 w-3.5" />
        {{ t('sound.save') }}
      </button>
    </div>

    <div class="eqe-tones">
      <div v-for="tone in ['bass', 'treble']" :key="tone" class="eqe-tone" @dblclick="setEqTone(tone, 0)">
        <span class="eqe-label">{{ t(`settings.eqPreset.${tone}`) }}</span>
        <RangeSlider
          :value="(eq[tone] + 12) / 24"
          :step="1 / 48"
          :label="t(`settings.eqPreset.${tone}`)"
          :tooltip="(r) => formatDb(r * 24 - 12)"
          @input="(v) => setEqTone(tone, v * 24 - 12)"
        />
        <span class="eqe-value">{{ formatDb(eq[tone]) }}</span>
      </div>
    </div>

    <button class="eqe-row" @click="picking = true">
      <Icon icon="ph:headphones" class="h-[18px] w-[18px] flex-none" />
      <span class="eqe-label">{{ t('audio.headphones') }}</span>
      <span class="eqe-pick" :class="{ 'is-off': hp && !hp.on }">{{ hp ? hp.name : t('audio.headphonesNone') }}</span>
      <Icon icon="ph:caret-right" class="h-4 w-4 flex-none opacity-60" />
    </button>

    <!-- The pre-amp is Settings' (it looks after itself, on Auto): the sheet
         keeps to what changes the sound you hear now. -->
    <div v-if="!compact" class="eqe-pre">
      <span class="eqe-label">
        {{ t('sound.preamp') }}
        <span class="eqe-value">{{ preampLabel }}</span>
      </span>
      <div class="eqe-pre-row">
        <button
          class="eqe-auto"
          :class="{ 'is-on': eq.preamp === 'auto' }"
          :aria-pressed="eq.preamp === 'auto' ? 'true' : 'false'"
          :title="t('sound.preampAutoHint')"
          @click="setEqPreamp(eq.preamp === 'auto' ? auto : 'auto')"
        >
          {{ t('sound.auto') }}
        </button>
        <RangeSlider
          class="flex-1"
          :value="(preamp + 12) / 24"
          :step="1 / 48"
          :label="t('sound.preamp')"
          :tooltip="(r) => formatDb(r * 24 - 12)"
          @input="(v) => setEqPreamp(v * 24 - 12)"
        />
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick, defineAsyncComponent } from 'vue'
import { Icon } from '@iconify/vue'
import {
  deleteEqPreset,
  eq as eqRef,
  eqUserPresets as userRef,
  headphones,
  saveEqPreset,
  setEqBand,
  setEqPreamp,
  setEqPreset,
} from '/src/model/player/mixer'
import { autoPreamp, setEqTone } from '/src/model/player/soundMore'
import { EQ_PRESETS, PRESET_NAMES } from '/src/model/eqPresets'
import { promptDialog } from '/src/model/dialog'
import { openContextMenu } from '/src/model/contextMenu'
import { useI18n } from '/src/i18n'
import { useUi } from '/src/model/ui'
import RangeSlider from '../ui/RangeSlider.vue'
import EqGraph from '../ui/EqGraph.vue'

// The search for a model, fetched only when someone looks for theirs.
const HeadphonePicker = defineAsyncComponent(() => import('./HeadphonePicker.vue'))

defineProps({
  // The music's spectrum behind the graph: the panel's, not Settings'.
  live: { type: Boolean, default: true },
  // The sound sheet: one row of sounds, bass and treble side by side, a
  // shorter graph, so the whole tab fits without scrolling.
  compact: { type: Boolean, default: false },
})

const { t } = useI18n()
const ui = useUi()
const touch = computed(() => ui.isTouch.value)
const eq = computed(() => eqRef.value)
const hp = computed(() => headphones.value)
const eqUserPresets = computed(() => userRef.value)
const picking = ref(false)
// The sound chosen, in sight among the others: the row slides to it.
const chips = ref(null)
watch(
  chips,
  (row) =>
    row &&
    nextTick(() => {
      const on = row.querySelector('.is-active')
      if (on) row.scrollLeft = Math.max(0, on.offsetLeft - row.offsetLeft - (row.clientWidth - on.offsetWidth) / 2)
    }),
  { flush: 'post' }
)

const formatDb = (db) => {
  const v = Number(db) || 0
  return `${v > 0 ? '+' : ''}${v.toFixed(1)} dB`
}
const auto = computed(() => autoPreamp())
const preamp = computed(() => (eq.value.preamp === 'auto' ? auto.value : eq.value.preamp))
const preampLabel = computed(() => (eq.value.preamp === 'auto' ? `${t('sound.auto')} · ${formatDb(auto.value)}` : formatDb(preamp.value)))

async function savePreset() {
  const name = await promptDialog({
    title: t('sound.savePreset'),
    label: t('playlists.nameLabel'),
    value: t('sound.myPreset', { n: eqUserPresets.value.length + 1 }),
    confirmText: t('playlists.save'),
    icon: 'ph:star',
    maxLength: 40,
  })
  if (name) saveEqPreset(name)
}
function onPresetMenu(e, p) {
  openContextMenu(e, [
    { label: t('sound.overwritePreset'), icon: 'ph:floppy-disk', action: () => saveEqPreset(p.name) },
    { label: t('sound.deletePreset'), icon: 'ph:trash', danger: true, action: () => deleteEqPreset(p.name) },
  ])
}
</script>

<style scoped>
.eqe-hint {
  margin: 6px 0 0;
  font-size: 11.5px;
  line-height: 1.45;
  color: rgb(var(--c-fg) / var(--fg-50));
}
.eqe-chips {
  display: grid;
  grid-auto-flow: column;
  grid-template-rows: repeat(2, auto);
  justify-content: start;
  gap: 6px;
  margin: 12px 0 4px;
  padding: 2px 0;
  overflow-x: auto;
  -webkit-mask: linear-gradient(90deg, #000 90%, transparent);
  mask: linear-gradient(90deg, #000 90%, transparent);
  overscroll-behavior-x: contain;
  scrollbar-width: none;
}
.eqe-chips::-webkit-scrollbar {
  display: none;
}
.eqe-chip {
  justify-content: center;
}
html.is-touch .eqe-chip {
  height: 40px;
}
.eqe-chip.is-mine :deep(svg) {
  color: rgb(var(--c-accent));
}
.eqe-chip.is-active.is-mine :deep(svg) {
  color: inherit;
}
.eqe-chip.is-save {
  background: transparent;
  border: 1px dashed rgb(var(--c-tint) / 0.3);
}
.eqe-label {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: 13.5px;
  font-weight: 600;
}
.eqe-value {
  margin-left: auto;
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  color: rgb(var(--c-fg) / var(--fg-55));
}
/* In the sound sheet: everything in one screen. */
.eqe.is-compact .eqe-chips {
  grid-template-rows: auto;
  margin: 10px 0 2px;
}
.eqe.is-compact :deep(.eqg) {
  height: 132px;
}
html.is-touch .eqe.is-compact :deep(.eqg) {
  height: 140px;
}
.eqe.is-compact .eqe-tones {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px 16px;
  margin-top: 4px;
}
.eqe.is-compact .eqe-tone {
  grid-template-columns: 1fr auto;
  grid-template-rows: auto auto;
  gap: 2px 8px;
  min-height: 0;
  padding: 4px 0;
}
.eqe.is-compact .eqe-tone :deep(.rs) {
  grid-column: 1 / -1;
  grid-row: 2;
}
.eqe.is-compact .eqe-row {
  margin-top: 8px;
}
.eqe-tone {
  display: grid;
  grid-template-columns: minmax(56px, auto) 1fr 64px;
  align-items: center;
  gap: 12px;
  min-height: 40px;
}
.eqe-tone .eqe-value {
  text-align: right;
}
html.is-touch .eqe-tone {
  min-height: 48px;
}
.eqe-row {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 44px;
  margin-top: 6px;
  padding: 0 12px;
  border-radius: 10px;
  text-align: left;
  background: rgb(var(--c-tint) / 0.05);
  transition: background-color 0.12s ease;
}
.eqe-row:hover {
  background: rgb(var(--c-tint) / 0.1);
}
html.is-touch .eqe-row {
  min-height: 52px;
}
.eqe-pick {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: right;
  font-size: 12.5px;
  font-weight: 600;
  color: rgb(var(--c-accent));
}
.eqe-pick.is-off {
  color: rgb(var(--c-fg) / var(--fg-50));
}
.eqe-pre {
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding: 14px 0 4px;
}
.eqe-pre-row {
  display: flex;
  align-items: center;
  gap: 12px;
}
.eqe-auto {
  height: 28px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  border: 1px solid rgb(var(--c-tint) / 0.2);
  color: rgb(var(--c-fg) / 0.7);
}
html.is-touch .eqe-auto {
  height: 40px;
  padding: 0 16px;
}
.eqe-auto.is-on {
  border-color: rgb(var(--c-accent));
  color: rgb(var(--c-accent));
}
</style>
