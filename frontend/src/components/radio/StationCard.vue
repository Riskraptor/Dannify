<template>
  <!-- A station where a song would have its words: what it is, what it says
       it is playing now, where it is and how it sounds, and what can be done
       with it. -->
  <section class="sc">
    <CoverImage :src="track.cover" radius="lg" class="sc-logo" />
    <p class="sc-live"><span class="sc-badge">{{ t('radio.live') }}</span></p>
    <h2 class="sc-name">{{ station.name }}</h2>
    <p v-if="onAir" class="sc-now">
      <span class="sc-now-label">{{ t('radio.onAir') }}</span>
      <span class="sc-now-song">{{ onAir }}</span>
    </p>
    <dl class="sc-facts">
      <template v-for="f in rows" :key="f.label">
        <dt>{{ f.label }}</dt>
        <dd>{{ f.value }}</dd>
      </template>
    </dl>
    <div class="sc-actions">
      <button class="btn btn-pill sc-btn" :class="{ 'is-on': fav }" :aria-pressed="fav" @click="toggle">
        <Icon :icon="fav ? 'ph:heart-fill' : 'ph:heart'" class="h-5 w-5" />
        {{ fav ? t('radio.removeFavourite') : t('radio.addFavourite') }}
      </button>
      <button v-if="station.homepage" class="btn btn-pill sc-btn" @click="shareStation(station)">
        <Icon icon="ph:share-network" class="h-5 w-5" />
        {{ t('radio.share') }}
      </button>
      <button v-if="station.homepage" class="btn btn-pill sc-btn" @click="desktop.openExternal(station.homepage)">
        <Icon icon="ph:globe" class="h-5 w-5" />
        {{ t('radio.website') }}
      </button>
    </div>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { Icon } from '@iconify/vue'
import CoverImage from '/src/components/ui/CoverImage.vue'
import { favourites, isFavourite, toggleFavourite } from '/src/model/radio/saved'
import { shareStation } from '/src/model/radio/playback'
import { stationFacts } from '/src/model/radio/catalog'
import { desktop } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'

const props = defineProps({
  // The station as the player holds it (type 'radio').
  track: { type: Object, required: true },
})

const { t, locale } = useI18n()
const station = computed(() => props.track.station)
const fav = computed(() => {
  void favourites.value
  return isFavourite(station.value.uuid)
})
// What it says it is playing, when it says (model/radio/playback.js puts it
// in the track's title and line).
const onAir = computed(() => {
  const tr = props.track
  if (!tr.title || tr.title === station.value.name) return ''
  const by = String(tr.artist || '').split(' · ')[0]
  return by && by !== station.value.name ? `${tr.title} · ${by}` : tr.title
})
const rows = computed(() => {
  const f = stationFacts(station.value, locale.value)
  return [
    { label: t('radio.factPlace'), value: f.place },
    { label: t('radio.factGenres'), value: f.genres },
    { label: t('radio.factSound'), value: f.sound },
    { label: t('radio.factLanguage'), value: f.language },
  ].filter((r) => r.value)
})
function toggle() {
  toggleFavourite(station.value)
}
</script>

<style scoped>
.sc {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 24px 18px;
  overflow-y: auto;
  text-align: center;
}
.sc-logo {
  width: min(200px, 60%);
  aspect-ratio: 1;
  box-shadow: 0 10px 28px rgb(0 0 0 / 0.3);
}
.sc-live {
  margin-top: 6px;
}
.sc-badge {
  padding: 2px 10px;
  border-radius: 999px;
  background: #e5484d;
  color: #fff;
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.08em;
}
.sc-name {
  font-size: 20px;
  font-weight: 750;
  line-height: 1.25;
  color: rgb(var(--c-fg));
}
.sc-now {
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-width: 100%;
}
.sc-now-label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: rgb(var(--c-fg) / 0.55);
}
.sc-now-song {
  font-size: 14.5px;
  font-weight: 600;
  color: rgb(var(--c-fg));
  overflow-wrap: anywhere;
}
.sc-facts {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 6px 14px;
  width: 100%;
  max-width: 340px;
  margin-top: 10px;
  text-align: start;
  font-size: 13.5px;
}
.sc-facts dt {
  color: rgb(var(--c-fg) / 0.55);
}
.sc-facts dd {
  min-width: 0;
  color: rgb(var(--c-fg));
  overflow-wrap: anywhere;
}
.sc-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 14px;
}
.sc-btn {
  min-height: 44px;
  gap: 8px;
}
.sc-btn.is-on {
  color: rgb(var(--c-accent));
}
</style>
