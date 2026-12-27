<template>
  <section>
    <h2 class="group-title">{{ t('settings.paneSound') }}</h2>
    <label class="row">
      <Icon icon="ph:equalizer" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('settings.normalize') }}</p>
        <p class="row-hint">{{ t('settings.normalizeHint') }}</p>
      </div>
      <input
        type="checkbox"
        class="switch"
        :checked="player.normalizeLoudness.value"
        @change="player.setNormalizeLoudness($event.target.checked)"
      />
    </label>
    <div v-if="player.normalizeLoudness.value" class="row">
      <Icon icon="ph:speaker-simple-high" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('settings.volumeLevel') }}</p>
        <p class="row-hint">{{ t('settings.volumeLevelHint') }}</p>
      </div>
      <div class="seg" role="radiogroup" :aria-label="t('settings.volumeLevel')">
        <button
          v-for="level in ['quiet', 'normal', 'loud']"
          :key="level"
          class="seg-item"
          role="radio"
          :aria-checked="player.volumeLevel.value === level"
          :class="{ 'is-active': player.volumeLevel.value === level }"
          @click="player.setVolumeLevel(level)"
        >
          {{ t(`settings.level.${level}`) }}
        </button>
      </div>
    </div>
    <template v-if="engineOn">
      <label class="row">
        <Icon icon="ph:sliders-horizontal" class="row-icon" />
        <div class="row-text">
          <p class="row-label">{{ t('settings.equalizer') }}</p>
          <p class="row-hint">{{ t('settings.equalizerHint') }}</p>
        </div>
        <input
          type="checkbox"
          class="switch"
          :checked="player.eq.value.on"
          @change="player.setEqEnabled($event.target.checked)"
        />
      </label>
      <!-- The same controls as the sound panel's, the headphones' correction
           among them, which works with the equalizer off as well. -->
      <div class="row eq">
        <EqEditor class="eq-editor" :live="false" />
      </div>
      <div class="row">
        <Icon icon="ph:speaker-simple-x" class="row-icon" />
        <div class="row-text">
          <p class="row-label">{{ t('settings.balance') }}</p>
          <p class="row-hint">{{ tp('settings.balanceHint') }}</p>
        </div>
        <div class="xf bal" @dblclick="player.setBalance(0)">
          <span class="bal-side">{{ t('settings.balanceLeft') }}</span>
          <RangeSlider
            class="xf-slider"
            :value="(player.balance.value + 1) / 2"
            :step="0.05"
            :label="t('settings.balance')"
            :tooltip="balanceLabel"
            @input="(v) => player.setBalance(Math.abs(v - 0.5) < 0.03 ? 0 : v * 2 - 1)"
          />
          <span class="bal-side">{{ t('settings.balanceRight') }}</span>
        </div>
      </div>
      <label class="row">
        <Icon icon="ph:ear" class="row-icon" />
        <div class="row-text">
          <p class="row-label">{{ t('settings.mono') }}</p>
          <p class="row-hint">{{ t('settings.monoHint') }}</p>
        </div>
        <input
          type="checkbox"
          class="switch"
          :checked="player.mono.value"
          @change="player.setMono($event.target.checked)"
        />
      </label>
    </template>
    <div v-if="desktop.isDesktop" class="row">
      <Icon icon="ph:headphones" class="row-icon" />
      <div class="row-text">
        <p class="row-label">{{ t('settings.outputDevice') }}</p>
        <p class="row-hint">{{ tp('settings.outputDeviceHint') }}</p>
      </div>
      <button class="btn" @click="desktop.openSoundSettings()">
        <Icon icon="ph:arrow-square-out" class="h-4 w-4" />
        {{ t('settings.openSoundSettings') }}
      </button>
    </div>
  </section>
</template>

<script setup>
import { Icon } from '@iconify/vue'
import { usePlayer } from '/src/model/player'
import { desktop } from '/src/desktop/bridge'
import RangeSlider from '/src/components/ui/RangeSlider.vue'
import EqEditor from '/src/components/sound/EqEditor.vue'
import { useI18n } from '/src/i18n'
import { tp } from '/src/i18n/platform'

// How the music sounds: its loudness, the equalizer, the two ears, and where
// it comes out. (The sound engine is audioEngine.js.)
const { t } = useI18n()
const player = usePlayer()

const engineOn = player.hasEngine()
function balanceLabel(r) {
  const v = Math.round((r * 2 - 1) * 100)
  if (Math.abs(v) < 3) return t('settings.balanceCentre')
  return v < 0 ? `${t('settings.balanceLeft')} ${-v}%` : `${t('settings.balanceRight')} ${v}%`
}
</script>
