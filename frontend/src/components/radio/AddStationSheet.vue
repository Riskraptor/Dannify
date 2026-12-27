<template>
  <!-- "Add a station": a station not found anywhere, by its stream link. It
       can be tried (played) before it is kept; kept, it lives on this device
       only, among "Your stations". From the bottom on a phone, in the middle
       on a computer. -->
  <Transition name="ads" appear>
    <div class="ads-layer" :class="{ 'is-phone': phone }" @click.self="emit('close')">
      <section
        ref="box"
        class="ads menu-surface"
        :class="{ 'is-phone': phone }"
        role="dialog"
        aria-modal="true"
        :aria-label="t('radio.addStation')"
        tabindex="-1"
      >
        <span v-if="phone" class="ads-grab" aria-hidden="true" />
        <header class="ads-head">
          <h2 class="ads-title">{{ t('radio.addStation') }}</h2>
          <button class="icon-btn is-round" :aria-label="t('common.close')" :title="t('common.close')" @click="emit('close')">
            <Icon icon="ph:x-bold" class="h-5 w-5" />
          </button>
        </header>

        <form class="ads-form" novalidate @submit.prevent="save">
          <label class="ads-label" for="ads-link">{{ t('radio.streamLink') }}</label>
          <input
            id="ads-link"
            ref="linkField"
            v-model="link"
            class="field ads-input"
            type="url"
            inputmode="url"
            autocomplete="off"
            autocapitalize="off"
            spellcheck="false"
            placeholder="https://"
            :aria-invalid="!!trouble"
            aria-describedby="ads-link-hint ads-status"
          />
          <p id="ads-link-hint" class="ads-hint">{{ t('radio.streamLinkHint') }}</p>

          <label class="ads-label" for="ads-name">{{ t('radio.stationName') }}</label>
          <input id="ads-name" ref="nameField" v-model="name" class="field ads-input" type="text" maxlength="120" autocomplete="off" />

          <div class="ads-pair">
            <div class="ads-cell">
              <label class="ads-label" for="ads-country">{{ t('radio.countryOptional') }}</label>
              <select id="ads-country" v-model="country" class="field-select ads-input">
                <option value="">{{ t('radio.noCountry') }}</option>
                <option v-for="c in countries" :key="c.code" :value="c.code">{{ c.label }}</option>
              </select>
            </div>
            <div class="ads-cell">
              <label class="ads-label" for="ads-genre">{{ t('radio.genreOptional') }}</label>
              <input id="ads-genre" v-model="genre" class="field ads-input" type="text" maxlength="30" list="ads-genres" autocomplete="off" />
              <datalist id="ads-genres">
                <option v-for="g in genres" :key="g" :value="g" />
              </datalist>
            </div>
          </div>

          <p id="ads-status" class="ads-status" :class="{ 'is-trouble': trouble }" role="status" aria-live="polite">
            <template v-if="busy"><span class="spinner h-4 w-4" />{{ t('radio.checkingLink') }}</template>
            <template v-else-if="trouble"><Icon icon="ph:warning-circle" class="h-4 w-4 shrink-0" />{{ trouble }}</template>
            <template v-else-if="foundLine"><Icon icon="ph:check-circle" class="h-4 w-4 shrink-0 text-accent" />{{ foundLine }}</template>
          </p>

          <div class="ads-actions">
            <button type="button" class="btn btn-pill ads-btn" :disabled="busy || !link.trim()" @click="tryIt">
              <Icon icon="ph:play" class="h-5 w-5" />
              {{ t('radio.tryIt') }}
            </button>
            <button type="submit" class="btn btn-accent btn-pill ads-btn" :disabled="busy || !link.trim()">
              {{ t('radio.save') }}
            </button>
          </div>
        </form>
      </section>
    </div>
  </Transition>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { useI18n } from '/src/i18n'
import { useUi } from '/src/model/ui'
import { rememberFocus, trapTab } from '/src/model/focusTrap'
import { usePlayer } from '/src/model/player'
import { radioApi } from '/src/model/radio/api'
import { GENRES, countryName, genreName, soundOf } from '/src/model/radio/catalog'
import { lookAt, myStation, troubleWord } from '/src/model/radio/mine'
import { keepMine, playStation, updatePlaying } from '/src/model/radio/playback'

const props = defineProps({
  // A link to start from (typed into the search, say).
  link: { type: String, default: '' },
  // The country the radio page is about, picked to start with.
  country: { type: String, default: '' },
})
const emit = defineEmits(['close', 'saved'])

const { t, locale } = useI18n()
const ui = useUi()
const player = usePlayer()
const phone = computed(() => ui.isCompact.value)

const link = ref(props.link)
const name = ref('')
const country = ref(/^[A-Z]{2}$/.test(props.country) ? props.country : '')
const genre = ref('')
const busy = ref(false)
const trouble = ref('')
// What the link was found to play, and for which link.
const found = shallowRef(null)
const foundFor = ref('')

const genres = computed(() => GENRES.map((g) => genreName(g, t)))
const countries = shallowRef([])
const foundLine = computed(() => {
  const got = found.value
  if (!got || foundFor.value !== link.value.trim()) return ''
  return [t('radio.linkPlays'), soundOf(got)].filter(Boolean).join(' · ')
})

watch(link, () => {
  trouble.value = ''
})

/** What the link plays, asked once for each link. */
async function check() {
  const text = link.value.trim()
  if (found.value && foundFor.value === text) return found.value
  busy.value = true
  trouble.value = ''
  try {
    const got = await lookAt(text)
    found.value = got
    foundFor.value = text
    if (!name.value.trim() && got.name) name.value = got.name
    if (!genre.value.trim() && got.genre) genre.value = got.genre
    return got
  } catch (err) {
    found.value = null
    trouble.value = t(troubleWord(err))
    return null
  } finally {
    busy.value = false
  }
}

function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

function station(got) {
  return myStation(got, { name: name.value.trim() || got.name || hostOf(got.url), country: country.value, genre: genre.value })
}

/** Played now, before it is kept. */
async function tryIt() {
  const got = await check()
  if (!got) return
  const s = station(got)
  const cur = player.currentTrack.value
  if (cur && cur.type === 'radio' && cur.station.uuid === s.uuid) {
    if (!player.isPlaying.value) player.toggle()
    return
  }
  playStation([s], 0, { kind: 'radio', name: t('radio.addStation'), path: '/radio' })
}

/** Kept on this device, among "Your stations". */
async function save() {
  const got = await check()
  if (!got) return
  if (!name.value.trim()) {
    trouble.value = t('radio.addNeedName')
    nameField.value && nameField.value.focus()
    return
  }
  const s = station(got)
  keepMine(s)
  // Tried already: the one playing takes the name and place given.
  updatePlaying(s.uuid, s)
  emit('saved', s)
  emit('close')
}

// --- A sheet: Escape (or Android's back) closes it; Tab stays inside -----------
const box = ref(null)
const linkField = ref(null)
const nameField = ref(null)
let giveBack = null
function onKey(e) {
  if (e.key === 'Escape') {
    e.preventDefault()
    e.stopPropagation()
    emit('close')
  } else if (e.key === 'Tab' && box.value) {
    trapTab(e, box.value)
  }
}
onMounted(async () => {
  giveBack = rememberFocus()
  document.addEventListener('keydown', onKey, true)
  await nextTick()
  const first = link.value ? nameField.value : linkField.value
  if (first) first.focus({ preventScroll: true })
  try {
    const res = await radioApi.countries()
    countries.value = (res.data.countries || [])
      .map((c) => ({ code: c.code, label: countryName(c.code, locale.value) }))
      .sort((a, b) => a.label.localeCompare(b.label, locale.value))
  } catch {
    // only the country already picked, if any
    if (country.value) countries.value = [{ code: country.value, label: countryName(country.value, locale.value) }]
  }
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKey, true)
  if (giveBack) giveBack()
})
</script>

<style scoped>
.ads-layer {
  position: fixed;
  inset: 0;
  z-index: 1080;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgb(0 0 0 / 0.55);
}
.ads-layer.is-phone {
  align-items: end;
  padding: 0;
}
.ads {
  position: relative;
  display: flex;
  flex-direction: column;
  width: min(480px, 100%);
  max-height: min(720px, calc(100vh - 48px));
  overflow-y: auto;
  padding: 18px 20px 20px;
  border-radius: 20px;
  outline: none;
}
.ads.is-phone {
  width: 100%;
  max-height: 92vh;
  padding-bottom: calc(20px + var(--inset-bottom, env(safe-area-inset-bottom, 0px)));
  border-radius: 24px 24px 0 0;
}
.ads-grab {
  align-self: center;
  width: 40px;
  height: 4px;
  margin-bottom: 10px;
  border-radius: 999px;
  background: rgb(var(--c-fg) / 0.25);
}
.ads-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}
.ads-title {
  font-size: 19px;
  font-weight: 750;
  color: rgb(var(--c-fg));
}
.ads-form {
  display: flex;
  flex-direction: column;
}
.ads-label {
  margin: 12px 0 6px;
  font-size: 13px;
  font-weight: 650;
  color: rgb(var(--c-fg) / 0.8);
}
.ads-input {
  height: 44px;
  font-size: 15px;
  border-radius: 12px;
}
.ads-hint {
  margin-top: 6px;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.55);
}
.ads-pair {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.ads-cell {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.ads-status {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 40px;
  margin-top: 12px;
  font-size: 13.5px;
  color: rgb(var(--c-fg) / 0.75);
}
.ads-status.is-trouble {
  color: rgb(var(--c-danger, 229 72 77));
}
.ads-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 4px;
}
.ads-btn {
  min-height: 44px;
  gap: 6px;
}
.is-phone .ads-actions .ads-btn {
  flex: 1;
}
.ads-enter-active,
.ads-leave-active {
  transition: opacity 0.2s ease;
}
.ads-enter-active .ads,
.ads-leave-active .ads {
  transition: transform 0.3s cubic-bezier(0.05, 0.7, 0.1, 1);
}
.ads-enter-from,
.ads-leave-to {
  opacity: 0;
}
.ads-enter-from .ads.is-phone,
.ads-leave-to .ads.is-phone {
  transform: translateY(100%);
}
.ads-enter-from .ads:not(.is-phone),
.ads-leave-to .ads:not(.is-phone) {
  transform: scale(0.97);
}
@media (max-width: 380px) {
  .ads-pair {
    grid-template-columns: 1fr;
    gap: 0;
  }
}
@media (prefers-reduced-motion: reduce) {
  .ads-enter-active .ads,
  .ads-leave-active .ads {
    transition: none;
  }
}
</style>
