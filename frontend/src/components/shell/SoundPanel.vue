<template>
  <!-- The mixer, from the player bar (or, on a phone, a sheet from the
       bottom): everything about the sound, with no need to go into Settings. -->
  <Teleport to="body">
    <div v-if="open" class="snd-layer" :class="{ 'is-sheet': sheet }" @mousedown.self="close" @click.self="sheet && close()" @contextmenu.prevent.self="close">
      <div
        ref="box"
        class="snd menu-surface"
        :class="{ 'is-sheet': sheet, 'is-dragging': dragY > 0 }"
        role="dialog"
        :aria-label="t('sound.title')"
        tabindex="-1"
        :style="sheet ? dragStyle : place"
        @keydown="onKey"
      >
        <!-- A phone: pulled down by its top (the handle, the title, the
             tabs' row) it goes; the bands and sliders below keep their own
             drags. -->
        <div
          v-if="sheet"
          class="snd-top"
          @pointerdown="dragStart"
          @pointermove="dragMove"
          @pointerup="dragEnd"
          @pointercancel="dragEnd"
        >
          <span class="snd-grab" aria-hidden="true" />
        </div>
        <header class="snd-head" @pointerdown="sheet && dragStart($event)" @pointermove="dragMove" @pointerup="dragEnd" @pointercancel="dragEnd">
          <p class="snd-title">{{ t('sound.title') }}</p>
          <button v-if="sheet" class="icon-btn is-round snd-close" :title="t('common.close')" :aria-label="t('common.close')" @click="close">
            <Icon icon="ph:x-bold" class="h-5 w-5" />
          </button>
          <div class="seg snd-tabs" role="tablist">
            <button
              v-for="tb in tabs"
              :key="tb.id"
              class="seg-item"
              role="tab"
              :aria-selected="tab === tb.id"
              :class="{ 'is-active': tab === tb.id }"
              @click="setTab(tb.id)"
            >
              <Icon :icon="tb.icon" class="h-4 w-4" />
              {{ t(tb.label) }}
            </button>
          </div>
        </header>

        <!-- A phone: its own media volume, moving the moment its volume
             buttons are pressed (android/…/PhoneVolume.kt). -->
        <div v-if="vol" class="snd-vol" :class="{ 'is-fixed': vol.fixed }">
          <Icon :icon="volIcon" class="snd-vol-icon" aria-hidden="true" />
          <RangeSlider
            class="snd-vol-slider"
            :value="vol.max ? vol.level / vol.max : 0"
            :step="vol.max ? 1 / vol.max : 0.05"
            :disabled="vol.fixed"
            :label="t('player.volume')"
            :tooltip="(r) => `${Math.round(r * 100)}%`"
            @input="setPhoneVolume"
          />
          <span class="snd-vol-num" aria-hidden="true">{{ vol.max ? Math.round((vol.level / vol.max) * 100) : 0 }}</span>
        </div>

        <!-- Equalizer -->
        <section v-if="tab === 'eq'" class="snd-body">
          <template v-if="engineOn">
            <label class="snd-line">
              <span class="snd-label">
                {{ t('settings.equalizer') }}
                <span v-if="player.eq.value.on" class="snd-preset">{{ presetName }}</span>
              </span>
              <input
                type="checkbox"
                class="switch"
                :checked="player.eq.value.on"
                :aria-label="t('settings.equalizer')"
                @change="player.setEqEnabled($event.target.checked)"
              />
            </label>
            <!-- Dragging a band, or picking a sound, turns it on. -->
            <EqEditor :compact="sheet" />
          </template>
          <p v-else class="snd-hint">{{ t('sound.noEngine') }}</p>
        </section>

        <!-- Effects: what the music sounds like -- a remix, its speed and
             pitch, and a room around it. -->
        <section v-else-if="tab === 'fx'" class="snd-body">
          <div class="snd-card">
            <p class="snd-group">{{ t('audio.remix') }}</p>
            <div class="snd-chips" role="radiogroup" :aria-label="t('audio.remix')">
              <button
                v-for="name in remixes"
                :key="name"
                class="chip snd-chip"
                role="radio"
                :aria-checked="more.remix.value === name ? 'true' : 'false'"
                :class="{ 'is-active': more.remix.value === name }"
                @click="more.setRemix(name)"
              >
                {{ name === 'normal' ? t('settings.level.normal') : t(`audio.remixes.${name}`) }}
              </button>
            </div>
          </div>

          <div class="snd-card">
            <div class="snd-row">
              <span class="snd-label">
                <Icon icon="ph:gauge" class="h-4 w-4" />{{ t('sound.speed') }}
                <span class="snd-value">{{ speedLabel }}</span>
              </span>
              <!-- One set of choices: chips and a slider for the same thing
                   were two answers to one question. -->
              <div class="seg snd-seg" role="radiogroup" :aria-label="t('sound.speed')">
                <button
                  v-for="s in SPEEDS"
                  :key="s"
                  class="seg-item"
                  role="radio"
                  :aria-checked="Math.abs(player.speed.value - s) < 0.01 ? 'true' : 'false'"
                  :class="{ 'is-active': Math.abs(player.speed.value - s) < 0.01 }"
                  @click="player.setSpeed(s)"
                >
                  {{ s }}×
                </button>
              </div>
            </div>
            <label class="snd-line" :class="{ 'is-dim': !more.canKeepPitch }">
              <span class="snd-label"><Icon icon="ph:music-note" class="h-4 w-4" />{{ t('sound.keepPitch') }}</span>
              <input
                type="checkbox"
                class="switch"
                :disabled="!more.canKeepPitch"
                :checked="more.canKeepPitch && player.keepPitch.value"
                @change="player.setKeepPitch($event.target.checked)"
              />
            </label>
          </div>

          <div v-if="engineOn" class="snd-card snd-row" @dblclick="setReverb(0)">
            <span class="snd-label">
              <Icon icon="ph:wave-sine" class="h-4 w-4" />{{ t('audio.reverb') }}
              <span class="snd-value">{{ reverbLabel }}</span>
            </span>
            <RangeSlider
              :value="reverb"
              :step="0.05"
              :label="t('audio.reverb')"
              :tooltip="(r) => `${Math.round(r * 100)}%`"
              @input="(v) => setReverb(v)"
            />
          </div>
          <p v-if="!more.canKeepPitch" class="snd-hint">{{ t('audio.noPitchKeep') }}</p>
          <p v-else-if="semitones" class="snd-hint">{{ t('audio.pitchMoves', { n: semitones }) }}</p>
        </section>

        <!-- Playback: between songs, how loud, and left and right. -->
        <section v-else class="snd-body">
          <div v-if="engineOn" class="snd-card">
            <div class="snd-row">
              <span class="snd-label">
                <Icon icon="ph:intersect" class="h-4 w-4" />{{ t('settings.crossfade') }}
                <span class="snd-value">{{ crossfadeLabel }}</span>
              </span>
              <RangeSlider
                :value="player.crossfade.value / 12"
                :step="1 / 12"
                :label="t('settings.crossfade')"
                :tooltip="(r) => (Math.round(r * 12) ? t('settings.seconds', { count: Math.round(r * 12) }) : t('settings.crossfadeOff'))"
                @input="(v) => player.setCrossfade(Math.round(v * 12))"
              />
            </div>
            <label class="snd-line" :class="{ 'is-dim': player.crossfade.value > 0 }">
              <span class="snd-label"><Icon icon="ph:infinity" class="h-4 w-4" />{{ t('settings.gapless') }}</span>
              <input
                type="checkbox"
                class="switch"
                :disabled="player.crossfade.value > 0"
                :checked="player.gapless.value || player.crossfade.value > 0"
                @change="player.setGapless($event.target.checked)"
              />
            </label>
          </div>

          <div class="snd-card">
            <label class="snd-line">
              <span class="snd-label"><Icon icon="ph:equalizer" class="h-4 w-4" />{{ t('settings.normalize') }}</span>
              <input
                type="checkbox"
                class="switch"
                :checked="player.normalizeLoudness.value"
                @change="player.setNormalizeLoudness($event.target.checked)"
              />
            </label>
            <div v-if="player.normalizeLoudness.value" class="seg snd-seg" role="radiogroup" :aria-label="t('settings.volumeLevel')">
              <button
                v-for="level in ['quiet', 'normal', 'loud']"
                :key="level"
                class="seg-item"
                role="radio"
                :aria-checked="player.volumeLevel.value === level ? 'true' : 'false'"
                :class="{ 'is-active': player.volumeLevel.value === level }"
                @click="player.setVolumeLevel(level)"
              >
                {{ t(`settings.level.${level}`) }}
              </button>
            </div>
          </div>

          <div v-if="engineOn" class="snd-card">
            <div class="snd-row" @dblclick="player.setBalance(0)">
              <span class="snd-label">
                <Icon icon="ph:speaker-simple-high" class="h-4 w-4" />{{ t('settings.balance') }}
                <span class="snd-value">{{ balanceLabel }}</span>
              </span>
              <!-- A speaker at each end, fading as the sound moves away
                   from it. They floated under the track, saying nothing. -->
              <div class="bal-wrap">
                <span class="bal-side" :style="{ opacity: 0.35 + 0.65 * Math.min(1, 1 - player.balance.value) }">
                  <Icon icon="ph:speaker-simple-high-fill" class="h-4 w-4 -scale-x-100" />
                  {{ t('settings.balanceLeft') }}
                </span>
                <div class="bal-track">
                  <span class="bal-centre" />
                  <span class="bal-fill" :style="balanceFill" />
                  <input
                    class="bal-input"
                    type="range"
                    min="-1"
                    max="1"
                    step="0.05"
                    :value="player.balance.value"
                    :aria-label="t('settings.balance')"
                    @input="onBalance($event.target.value)"
                  />
                </div>
                <span class="bal-side" :style="{ opacity: 0.35 + 0.65 * Math.min(1, 1 + player.balance.value) }">
                  {{ t('settings.balanceRight') }}
                  <Icon icon="ph:speaker-simple-high-fill" class="h-4 w-4" />
                </span>
              </div>
            </div>
            <label class="snd-line">
              <span class="snd-label"><Icon icon="ph:ear" class="h-4 w-4" />{{ t('settings.mono') }}</span>
              <input type="checkbox" class="switch" :checked="player.mono.value" @change="player.setMono($event.target.checked)" />
            </label>
          </div>
          <p v-if="!engineOn" class="snd-hint">{{ t('sound.noEngine') }}</p>
          <button v-if="desktop.isDesktop" class="snd-wide" @click="desktop.openSoundSettings()">
            <Icon icon="ph:headphones" class="h-4 w-4" />
            {{ t('settings.outputDevice') }}
            <Icon icon="ph:arrow-square-out" class="ml-auto h-4 w-4 opacity-60" />
          </button>
        </section>

        <footer class="snd-foot">
          <button class="snd-link" @click="resetAll">
            <Icon icon="ph:arrow-counter-clockwise" class="h-3.5 w-3.5" />
            {{ t('sound.resetAll') }}
          </button>
          <button class="snd-link" @click="openSettings">
            {{ t('sound.allSettings') }}
            <Icon icon="ph:caret-right" class="h-3 w-3" />
          </button>
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import { ref, computed, watch, nextTick, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { Icon } from '@iconify/vue'
import { usePlayer } from '/src/model/player'
import { reverb, setReverb } from '/src/model/player/mixer'
import * as more from '/src/model/player/soundMore'
import { PRESET_NAMES } from '/src/model/eqPresets'
import { desktop, phoneVolume } from '/src/desktop/bridge'
import { devices } from '/src/model/devices/state'
import { useI18n } from '/src/i18n'
import RangeSlider from '../ui/RangeSlider.vue'
import EqEditor from '../sound/EqEditor.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  anchor: { type: Object, default: null },
})
const emit = defineEmits(['close'])
// With no button to open beside (a phone), it comes up from the bottom.
const sheet = computed(() => !props.anchor)

const { t } = useI18n()
const router = useRouter()
const player = usePlayer()
const engineOn = computed(() => player.hasEngine())
const box = ref(null)
const place = ref({})
const remixes = Object.keys(more.REMIXES)

// The phone's own volume while the sheet is open: { level, max, fixed }.
// Not while this phone controls another device: that one has its own.
const vol = ref(null)
const volIcon = computed(() => {
  const v = vol.value
  if (!v || !v.max || v.level === 0) return 'ph:speaker-x-fill'
  return v.level / v.max < 0.5 ? 'ph:speaker-low-fill' : 'ph:speaker-high-fill'
})
function onPhoneVolume(e) {
  if (e && e.detail && e.detail.max > 0) vol.value = e.detail
}
let volFollowing = false
function followPhoneVolume(on) {
  if (!desktop.isAndroid || on === volFollowing) return
  volFollowing = on
  phoneVolume.watch(on)
  if (on) {
    window.addEventListener('dannify:volume', onPhoneVolume)
    phoneVolume.state().then((s) => s && s.max > 0 && volFollowing && (vol.value = s))
  } else {
    window.removeEventListener('dannify:volume', onPhoneVolume)
    vol.value = null
  }
}
function setPhoneVolume(r) {
  const v = vol.value
  if (!v || v.fixed) return
  const level = Math.round(r * v.max)
  if (level === v.level) return
  vol.value = { ...v, level }
  phoneVolume.set(level)
}
watch(() => props.open && !devices.target, followPhoneVolume, { immediate: true })
onBeforeUnmount(() => followPhoneVolume(false))

const TAB_KEY = 'dn.soundTab'
const tabs = [
  { id: 'eq', label: 'sound.tabEq', icon: 'ph:sliders-horizontal' },
  { id: 'fx', label: 'sound.tabEffects', icon: 'ph:waveform' },
  { id: 'play', label: 'sound.tabPlayback', icon: 'ph:play-circle' },
]
const tab = ref((() => {
  try {
    // "Space" became part of Playback.
    const v = localStorage.getItem(TAB_KEY) === 'space' ? 'play' : localStorage.getItem(TAB_KEY)
    return tabs.some((x) => x.id === v) ? v : 'eq'
  } catch {
    return 'eq'
  }
})())
function setTab(id) {
  tab.value = id
  try {
    localStorage.setItem(TAB_KEY, id)
  } catch {
    // this session only
  }
}

const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2]
// The sound chosen, by name, beside the switch.
const presetName = computed(() => {
  const name = String(player.eq.value.preset || 'custom')
  if (name.startsWith('user:')) return name.slice(5)
  return t(`settings.eqPreset.${PRESET_NAMES.includes(name) ? name : 'custom'}`)
})

const crossfadeLabel = computed(() =>
  player.crossfade.value ? t('settings.seconds', { count: player.crossfade.value }) : t('settings.crossfadeOff')
)
const speedLabel = computed(() => `${player.speed.value.toFixed(2).replace(/\.?0+$/, '')}×`)
// How far the pitch moves when it goes with the speed, in semitones.
const semitones = computed(() => {
  if (player.keepPitch.value || Math.abs(player.speed.value - 1) < 0.01) return ''
  const n = 12 * Math.log2(player.speed.value)
  return `${n > 0 ? '+' : '−'}${Math.abs(n).toFixed(1)}`
})
const reverbLabel = computed(() => (reverb.value ? `${Math.round(reverb.value * 100)}%` : t('settings.crossfadeOff')))
const balanceLabel = computed(() => {
  const v = Math.round(player.balance.value * 100)
  if (Math.abs(v) < 3) return t('settings.balanceCentre')
  return v < 0 ? `${t('settings.balanceLeft')} ${-v}%` : `${t('settings.balanceRight')} ${v}%`
})
// From the middle out, towards the side that is louder.
const balanceFill = computed(() => {
  const v = player.balance.value
  return v >= 0 ? { left: '50%', width: `${v * 50}%` } : { left: `${50 + v * 50}%`, width: `${-v * 50}%` }
})
function onBalance(v) {
  const n = Number(v)
  player.setBalance(Math.abs(n) < 0.06 ? 0 : n)
}

function resetAll() {
  player.setEqPreset('flat')
  player.setEqPreamp('auto')
  player.setEqEnabled(false)
  more.setHeadphonesOn(false)
  player.setCrossfade(0)
  player.setGapless(true)
  player.setVolumeLevel('normal')
  more.setRemix('normal')
  player.setBalance(0)
  player.setMono(false)
}

watch(
  () => props.open,
  async (on) => {
    if (!on) return
    await nextTick()
    const r = props.anchor && props.anchor.getBoundingClientRect ? props.anchor.getBoundingClientRect() : null
    const width = Math.min(460, window.innerWidth - 16)
    const right = r ? Math.max(8, window.innerWidth - r.right - 60) : 16
    const bottom = r ? Math.max(8, window.innerHeight - r.top + 10) : 96
    place.value = { right: `${Math.min(right, window.innerWidth - width - 8)}px`, bottom: `${bottom}px`, width: `${width}px` }
    box.value && box.value.focus({ preventScroll: true })
  },
  // It is fetched on its first opening (PlayerBar.vue), and so arrives
  // already open: placed then too, not left in the window's corner.
  { immediate: true }
)

function close() {
  emit('close')
}

// Pulled down by its top, on a phone: it follows the finger, and goes once
// pulled far enough or flicked; let go sooner and it settles back.
const dragY = ref(0)
let drag = null
const dragStyle = computed(() => (dragY.value > 0 ? { transform: `translateY(${dragY.value}px)`, transition: 'none' } : null))
function dragStart(e) {
  if (!sheet.value || (e.pointerType === 'mouse' && e.button !== 0)) return
  // A tab or the close button is pressed, not pulled.
  if (e.target.closest && e.target.closest('button') && e.currentTarget.classList.contains('snd-head')) {
    drag = { y: e.clientY, t: performance.now(), id: e.pointerId, el: e.currentTarget, soft: true }
    return
  }
  drag = { y: e.clientY, t: performance.now(), id: e.pointerId, el: e.currentTarget, soft: false }
}
function dragMove(e) {
  if (!drag || e.pointerId !== drag.id) return
  const dy = e.clientY - drag.y
  // From a button, only a clear pull down counts: a tap stays a tap.
  if (drag.soft && dy < 12) return
  if (!drag.held) {
    drag.held = true
    try {
      drag.el.setPointerCapture(e.pointerId)
    } catch {
      // the pull still follows while the finger is over the top
    }
  }
  dragY.value = Math.max(0, dy)
}
function dragEnd(e) {
  if (!drag || (e && e.pointerId !== drag.id)) return
  const dy = dragY.value
  const fast = dy / Math.max(1, performance.now() - drag.t) > 0.6
  drag = null
  if (dy > 110 || (fast && dy > 30)) {
    close()
    // Left where it was let go until it is gone.
    requestAnimationFrame(() => (dragY.value = 0))
  } else {
    dragY.value = 0
  }
}

// Android's back arrives as Escape on whatever has the focus, which after a
// tap on the graph or a slider may be the page itself: the sheet still
// closes first, before the page beneath moves.
function onWindowKey(e) {
  if (e.key !== 'Escape' || e.defaultPrevented || !props.open) return
  // From inside it, its own (onKey) takes it.
  if (box.value && box.value.contains(e.target)) return
  // A menu opened over it closes first.
  if (document.querySelector('.cm-layer')) return
  e.preventDefault()
  stepBack()
}
watch(
  () => props.open,
  (on) => {
    // Ahead of the page's own (the player's Escape), which would move what
    // is under the sheet.
    if (on) window.addEventListener('keydown', onWindowKey, true)
    else window.removeEventListener('keydown', onWindowKey, true)
  },
  { immediate: true }
)
onBeforeUnmount(() => window.removeEventListener('keydown', onWindowKey, true))
function onKey(e) {
  e.stopPropagation()
  if (e.key === 'Escape') {
    e.preventDefault()
    stepBack()
  }
}
// Back, or Escape: out of choosing headphones first, then the sheet closes.
function stepBack() {
  const inner = box.value && box.value.querySelector('.hpk-back')
  if (inner) inner.click()
  else close()
}
function openSettings() {
  close()
  router.push({ name: 'Settings', query: { pane: 'sound' } })
}
</script>

<style scoped>
.snd-layer {
  position: fixed;
  inset: 0;
  z-index: 1050;
}
.snd {
  position: fixed;
  display: flex;
  flex-direction: column;
  max-height: calc(100vh - 110px);
  outline: none;
  /* The handles' outline, in the panel's own colour. */
  --eqg-surface: var(--c-elev);
}
.snd-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 14px 16px 10px;
}
.snd-title {
  font-size: 16px;
  font-weight: 700;
}
.snd-close {
  margin: -6px -8px -6px auto;
}
.snd-top {
  flex-shrink: 0;
  display: flex;
  justify-content: center;
  padding: 10px 0 4px;
  touch-action: none;
}
/* A phone's own volume: a wide row a thumb finds at once. */
.snd-vol {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 0 16px 10px;
  padding: 10px 14px;
  border-radius: 16px;
  background: rgb(var(--c-tint) / 0.06);
}
.snd-vol-icon {
  flex-shrink: 0;
  width: 22px;
  height: 22px;
  color: rgb(var(--c-fg) / 0.8);
}
.snd-vol-slider {
  flex: 1;
  min-width: 0;
}
.snd-vol-num {
  flex-shrink: 0;
  min-width: 30px;
  text-align: right;
  font-size: 13px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.7);
}
.snd-vol.is-fixed {
  opacity: 0.5;
}
.snd-tabs .seg-item {
  gap: 5px;
}
.snd-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding: 4px 16px 12px;
}
/* Things that belong together, on a card of their own. */
.snd-card {
  padding: 4px 14px;
  margin-top: 10px;
  border-radius: 16px;
  background: rgb(var(--c-tint) / 0.05);
}
.snd-card:first-child {
  margin-top: 4px;
}
/* A card that is one row (Reverb): the card's own sides, not the row's. */
.snd-card.snd-row {
  padding: 12px 14px;
}
.snd-card .snd-group {
  margin: 10px 0 0;
  padding-top: 0;
  border-top: 0;
}
.snd-card .snd-chips {
  margin-bottom: 10px;
}
.snd-card > .snd-seg {
  margin-bottom: 10px;
}
.snd-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 0;
}
.snd-line.is-dim {
  opacity: 0.55;
}
.snd-row {
  display: flex;
  flex-direction: column;
  gap: 9px;
  padding: 10px 0;
}
/* Its own height: told to share a column's room (flex: 1, right for a slider in
   a row), it folded to 4 px, and Crossfade could hardly be touched. */
.snd-row > .rs {
  flex: none;
}
.snd-label {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: 13.5px;
  font-weight: 600;
}
.snd-value {
  margin-left: auto;
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.snd-hint {
  margin: 0 0 4px;
  font-size: 11.5px;
  line-height: 1.45;
  color: rgb(var(--c-fg) / var(--fg-50));
}
.snd-group {
  margin: 14px 0 2px;
  padding-top: 12px;
  border-top: 1px solid rgb(var(--c-tint) / 0.08);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.snd-chips {
  display: flex;
  gap: 6px;
  margin: 8px 0 2px;
  overflow-x: auto;
  scrollbar-width: none;
  -webkit-mask: linear-gradient(90deg, #000 90%, transparent);
  mask: linear-gradient(90deg, #000 90%, transparent);
}
.snd-chips::-webkit-scrollbar {
  display: none;
}
.snd-chip {
  flex: none;
}
.snd-preset {
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 1px 8px;
  border-radius: 999px;
  background: rgb(var(--c-accent) / 0.14);
  font-size: 11px;
  font-weight: 700;
  color: rgb(var(--c-accent));
}
.snd-seg {
  display: flex;
  width: 100%;
  margin-bottom: 6px;
}
.snd-seg .seg-item {
  flex: 1;
  justify-content: center;
  padding: 0 6px;
}
/* A finger's height for everything in reach. */
html.is-touch .snd-line {
  min-height: 48px;
}
html.is-touch .snd-chip {
  height: 40px;
}
html.is-touch .snd .seg-item {
  height: 40px;
}
html.is-touch .snd-link {
  position: relative;
}
html.is-touch .snd-link::before {
  content: '';
  position: absolute;
  inset: -13px -6px;
}
.bal-wrap {
  display: flex;
  align-items: center;
  gap: 10px;
}
.bal-side {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  font-weight: 700;
  color: rgb(var(--c-accent));
  transition: opacity 0.15s ease;
}
.bal-track {
  position: relative;
  flex: 1;
  height: 6px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.15);
}
.bal-centre {
  position: absolute;
  top: -5px;
  left: 50%;
  width: 2px;
  height: 16px;
  margin-left: -1px;
  border-radius: 2px;
  background: rgb(var(--c-fg) / 0.35);
}
.bal-fill {
  position: absolute;
  top: 0;
  bottom: 0;
  border-radius: 999px;
  background: rgb(var(--c-accent));
}
.bal-input {
  position: absolute;
  inset: -19px 0;
  width: 100%;
  opacity: 0;
  cursor: pointer;
}
.snd-wide {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 44px;
  margin-top: 10px;
  padding: 0 12px;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 600;
  background: rgb(var(--c-tint) / 0.06);
}
.snd-wide:hover {
  background: rgb(var(--c-tint) / 0.1);
}
.snd-foot {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 16px;
  border-top: 1px solid rgb(var(--c-tint) / 0.08);
}
.snd-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  font-weight: 600;
  color: rgb(var(--c-fg) / var(--fg-60));
}
.snd-link:hover {
  color: rgb(var(--c-fg));
}

/* --- A sheet from the bottom (a phone) ------------------------------------------ */
.snd-layer.is-sheet {
  background: rgb(0 0 0 / 0.5);
  animation: snd-fade 0.22s ease both;
}
@keyframes snd-fade {
  from {
    opacity: 0;
  }
}
.snd.is-sheet {
  left: 0;
  right: 0;
  bottom: 0;
  max-width: 640px;
  /* Room above it to see the app and tap away; one height for every tab,
     so switching them does not make the sheet jump. */
  height: min(80dvh, 720px);
  margin: 0 auto;
  padding-bottom: var(--inset-bottom, env(safe-area-inset-bottom, 0px));
  border-radius: 24px 24px 0 0;
  /* Its top and its foot stay; only what is between them scrolls. */
  overflow: hidden;
  transition: transform 0.22s cubic-bezier(0.2, 0, 0, 1);
  animation: snd-up 0.32s cubic-bezier(0.05, 0.7, 0.1, 1) both;
}
.snd.is-sheet > .snd-head,
.snd.is-sheet > .snd-vol,
.snd.is-sheet > .snd-foot {
  flex-shrink: 0;
}
.snd.is-sheet .snd-head {
  padding-top: 2px;
  touch-action: pan-x;
}
.snd.is-sheet .snd-body {
  overscroll-behavior: contain;
}
/* The tabs under the title, across the sheet: beside it, three of them
   ran past a phone's edge in the longer languages. */
.snd.is-sheet .snd-tabs {
  display: flex;
  width: 100%;
}
.snd.is-sheet .snd-tabs .seg-item {
  flex: 1;
  justify-content: center;
  min-width: 0;
  padding: 0 6px;
}
@keyframes snd-up {
  from {
    transform: translateY(100%);
  }
}
.snd-grab {
  display: block;
  flex-shrink: 0;
  width: 36px;
  height: 4px;
  border-radius: 999px;
  background: rgb(var(--c-fg) / 0.3);
}
</style>
