<template>
  <div class="radio pb-12">
    <ViewHeader :title="t('radio.title')" :subtitle="t('radio.intro')" :tile="{ icon: 'ph:radio-fill', kind: 'tile-radio' }" />

    <div class="rd-top view-pad">
      <label class="rd-search">
        <Icon icon="ph:magnifying-glass" class="h-5 w-5 shrink-0 text-fg/50" />
        <input
          v-model="query"
          type="search"
          enterkeyhint="search"
          autocomplete="off"
          :placeholder="filtering ? t('radio.searchCountries') : t('radio.searchPlaceholder')"
          :aria-label="filtering ? t('radio.searchCountries') : t('radio.searchPlaceholder')"
        />
        <button v-if="query" class="rd-clear" :aria-label="t('search.clear')" @click="query = ''">
          <Icon icon="ph:x" class="h-4 w-4" />
        </button>
      </label>
      <div class="rd-chips" role="tablist">
        <button
          v-for="c in chips"
          :key="c.id"
          class="chip rd-chip"
          role="tab"
          :aria-selected="chipOf(view) === c.id"
          :class="{ 'is-active': chipOf(view) === c.id && !searching }"
          @click="go(c.id)"
        >
          <Icon :icon="c.icon" class="h-4 w-4" />
          {{ c.label }}
        </button>
        <!-- A station not found anywhere, added by its stream link. -->
        <button class="chip rd-chip" @click="openAdd()">
          <Icon icon="ph:plus" class="h-4 w-4" />
          {{ t('radio.addStation') }}
        </button>
      </div>
    </div>

    <!-- Searching: stations anywhere, by name, city, genre or language. -->
    <section v-if="searching" class="view-pad rd-section">
      <h2 class="section-title">{{ t('radio.results') }}</h2>
      <StationState
        :load="load"
        :count="load.stations.length"
        :empty="t('radio.noResults')"
        :empty-hint="t('radio.noResultsHint')"
        add
        @retry="refresh"
        @add="openAdd(query)"
      >
        <StationList :stations="load.stations" :from="fromList(t('radio.results'))" show-country />
      </StationState>
    </section>

    <!-- Near you: nearest first, then the rest of the country. -->
    <section v-else-if="view === 'near'" class="view-pad rd-section">
      <!-- Where the stations are from, once that is known (never "everywhere" while it is asked). -->
      <div v-if="!load.busy || load.place || shownCountryCode" class="rd-where">
        <Icon icon="ph:map-pin-fill" class="h-4 w-4 shrink-0 text-accent" />
        <span class="truncate">{{ whereLine }}</span>
        <button class="rd-link" @click="go('places', { pick: '1' })">{{ t('radio.changeCountry') }}</button>
      </div>
      <StationState :load="load" :count="load.near.length + load.more.length" :empty="t('radio.nothingNear')" places @retry="refresh" @places="go('places', { pick: '1' })">
        <template v-if="load.near.length">
          <h2 class="section-title">{{ nearTitle }}</h2>
          <StationList :stations="load.near" :from="fromList(nearTitle)" :town="load.place && load.place.city" />
        </template>
        <template v-if="load.more.length">
          <h2 class="section-title rd-gap">{{ moreTitle }}</h2>
          <StationList :stations="load.more" :from="fromList(moreTitle)" :more="!load.done" :loading-more="load.moreBusy" @more="loadMore" />
        </template>
      </StationState>
    </section>

    <!-- Favourites: the stations added here first ("Your stations"), then the hearted ones. -->
    <section v-else-if="view === 'favourites'" class="view-pad rd-section">
      <template v-if="myStations.length">
        <h2 class="section-title">{{ t('radio.yourStations') }}</h2>
        <StationList :stations="myStations" :from="fromList(t('radio.yourStations'))" show-country />
      </template>
      <template v-if="favourites.length">
        <h2 v-if="myStations.length" class="section-title rd-gap">{{ t('radio.favourites') }}</h2>
        <StationList :stations="favourites" :from="fromList(t('radio.favourites'))" show-country />
      </template>
      <EmptyState v-if="!favourites.length && !myStations.length" icon="ph:heart" :title="t('radio.noFavourites')" :text="t('radio.noFavouritesHint')" />
      <div class="rd-add-row">
        <button class="btn btn-pill rd-add-btn" @click="openAdd()">
          <Icon icon="ph:plus" class="h-5 w-5" />
          {{ t('radio.addStation') }}
        </button>
      </div>
    </section>

    <section v-else-if="view === 'recent'" class="view-pad rd-section">
      <StationList v-if="recentStations.length" :stations="recentStations" :from="fromList(t('radio.recent'))" show-country />
      <EmptyState v-else icon="ph:clock-counter-clockwise" :title="t('radio.noRecent')" />
    </section>

    <section v-else-if="view === 'popular'" class="view-pad rd-section">
      <div class="seg rd-seg">
        <button class="seg-item" :class="{ 'is-active': order === 'clickcount' }" @click="go('popular')">{{ t('radio.mostPlayed') }}</button>
        <button class="seg-item" :class="{ 'is-active': order === 'clicktrend' }" @click="go('popular', { order: 'clicktrend' })">{{ t('radio.trending') }}</button>
      </div>
      <StationState :load="load" :count="load.stations.length" :empty="t('radio.noResults')" @retry="refresh">
        <StationList :stations="load.stations" :from="fromList(popularTitle)" show-country :more="!load.done" :loading-more="load.moreBusy" @more="loadMore" />
      </StationState>
    </section>

    <section v-else-if="view === 'genres'" class="view-pad rd-section">
      <div class="rd-genres">
        <button
          v-for="(g, i) in GENRES"
          :key="g.tag"
          class="rd-genre press"
          :style="{ '--hue': (i * 47 + 10) % 360 }"
          @click="go('tag', { tag: g.tag })"
        >
          <span>{{ genreName(g, t) }}</span>
        </button>
      </div>
    </section>

    <section v-else-if="view === 'tag'" class="view-pad rd-section">
      <h2 class="section-title">{{ tagTitle }}</h2>
      <StationState :load="load" :count="load.stations.length" :empty="t('radio.noResults')" @retry="refresh">
        <StationList :stations="load.stations" :from="fromList(tagTitle)" show-country :more="!load.done" :loading-more="load.moreBusy" @more="loadMore" />
      </StationState>
    </section>

    <!-- Places: around here first, then every country with its stations. -->
    <section v-else-if="view === 'places'" class="view-pad rd-section">
      <p v-if="picking" class="rd-note">{{ t('radio.pickCountry') }}</p>
      <button v-if="picking" class="rd-country is-auto" @click="pick('auto')">
        <Icon icon="ph:map-pin" class="h-5 w-5 shrink-0" />
        <span class="rd-country-name">{{ t('radio.automatic', { country: autoName || '…' }) }}</span>
        <Icon v-if="radioCountryChoice === 'auto'" icon="ph:check" class="h-5 w-5 text-accent" />
      </button>
      <button v-else class="rd-around press" @click="go('near')">
        <span class="rd-around-icon"><Icon icon="ph:map-pin-fill" class="h-6 w-6" /></span>
        <span class="rd-around-words">
          <span class="rd-around-name">{{ aroundName }}</span>
          <span class="rd-around-sub">{{ t('radio.aroundLine') }}</span>
        </span>
        <Icon icon="ph:caret-right" class="h-5 w-5 shrink-0 text-fg/50" />
      </button>
      <h2 class="section-title rd-gap">{{ t('radio.countries') }}</h2>
      <StationState :load="load" :count="load.countries.length" :empty="t('radio.noResults')" @retry="refresh">
        <div class="rd-countries">
          <button v-for="c in shownCountries" :key="c.code" class="rd-country" @click="picking ? pick(c.code) : go('country', { code: c.code })">
            <span class="rd-flag" aria-hidden="true">{{ flag(c.code) }}</span>
            <span class="rd-country-name">{{ c.label }}</span>
            <span class="rd-country-count">{{ t('radio.stationCount', { count: c.stations }) }}</span>
            <Icon v-if="picking && radioCountryChoice === c.code" icon="ph:check" class="h-5 w-5 text-accent" />
          </button>
        </div>
      </StationState>
    </section>

    <!-- A country: its regions and cities, then its stations. -->
    <section v-else-if="view === 'country'" class="view-pad rd-section">
      <template v-if="load.regions.length">
        <h2 class="section-title">{{ t('radio.regions') }}</h2>
        <div class="rd-regions">
          <button v-for="r in shownRegions" :key="r.name" class="rd-region press" @click="go('region', { code: route.query.code, region: r.name })">
            <span class="rd-region-name">{{ r.name }}</span>
            <span class="rd-region-count">{{ r.stations }}</span>
          </button>
          <button v-if="load.regions.length > REGIONS_SHOWN && !allRegions" class="rd-region is-more press" @click="allRegions = true">
            {{ t('radio.showAll', { count: load.regions.length }) }}
          </button>
        </div>
      </template>
      <h2 class="section-title" :class="{ 'rd-gap': load.regions.length }">{{ countryTitle }}</h2>
      <StationState :load="load" :count="load.stations.length" :empty="t('radio.noResults')" @retry="refresh">
        <StationList :stations="load.stations" :from="fromList(countryTitle)" :more="!load.done" :loading-more="load.moreBusy" @more="loadMore" />
      </StationState>
    </section>

    <section v-else-if="view === 'region'" class="view-pad rd-section">
      <h2 class="section-title">{{ regionTitle }}</h2>
      <StationState :load="load" :count="load.stations.length" :empty="t('radio.noResults')" @retry="refresh">
        <StationList :stations="load.stations" :from="fromList(regionTitle)" :more="!load.done" :loading-more="load.moreBusy" @more="loadMore" />
      </StationState>
    </section>

    <p class="rd-credit view-pad">{{ t('radio.credit') }}</p>

    <AddStationSheet v-if="adding" :link="addingLink" :country="shownCountryCode" @close="adding = false" @saved="onSaved" />
  </div>
</template>

<script setup>
import { computed, defineAsyncComponent, defineComponent, h, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Icon } from '@iconify/vue'
import ViewHeader from '/src/components/ui/ViewHeader.vue'
import EmptyState from '/src/components/ui/EmptyState.vue'
import OfflineCard from '/src/components/ui/OfflineCard.vue'
import StationList from '/src/components/radio/StationList.vue'
import { nearStations, radioApi } from '/src/model/radio/api'
import { GENRES, countryName, genreName, radioCountry, radioCountryChoice, setRadioCountry } from '/src/model/radio/catalog'
import { favourites, myStations, recentStations } from '/src/model/radio/saved'
import { looksLikeLink } from '/src/model/radio/mine'
import { region, regionChoice } from '/src/model/occasions'
import { useI18n } from '/src/i18n'

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()

const VIEWS = ['near', 'favourites', 'recent', 'popular', 'genres', 'tag', 'places', 'country', 'region']
const view = computed(() => {
  const asked = route.query.view === 'countries' ? 'places' : route.query.view
  if (VIEWS.includes(asked)) return asked
  return (favourites.value.length || myStations.value.length) && !asked ? 'favourites' : 'near'
})
const picking = computed(() => view.value === 'places' && route.query.pick === '1')
const order = computed(() => (route.query.order === 'clicktrend' ? 'clicktrend' : 'clickcount'))
const chips = computed(() => [
  { id: 'near', icon: 'ph:map-pin', label: t('radio.near') },
  { id: 'favourites', icon: 'ph:heart', label: t('radio.favourites') },
  { id: 'recent', icon: 'ph:clock-counter-clockwise', label: t('radio.recent') },
  { id: 'popular', icon: 'ph:fire', label: t('radio.popular') },
  { id: 'genres', icon: 'ph:tag', label: t('radio.genres') },
  { id: 'places', icon: 'ph:globe-hemisphere-west', label: t('radio.places') },
])
// The chip a view is under (a genre's stations under Genres, a country's under Places).
function chipOf(v) {
  return v === 'tag' ? 'genres' : v === 'country' || v === 'region' ? 'places' : v
}

function go(id, extra = {}) {
  query.value = ''
  router.push({ name: 'Radio', query: { view: id, ...extra } })
}

const query = ref('')
// On Places, typing finds a country in the list; anywhere else, stations.
const filtering = computed(() => view.value === 'places')
const searching = computed(() => query.value.trim().length >= 2 && !filtering.value)
const country = computed(() => radioCountry(regionChoice.value))

// What the page shows from the network, how far it has got, and the next page.
const fresh = () => ({ busy: false, error: '', stations: [], near: [], more: [], place: null, country: '', countries: [], regions: [], offset: 0, done: true, moreBusy: false })
const load = reactive(fresh())
let asked = 0

// A page of a list: its stations, and where the next starts (null at the end).
async function page(v, offset) {
  let res = null
  if (v === 'popular') res = await radioApi.popular('', offset, order.value)
  else if (v === 'tag') res = await radioApi.tag(String(route.query.tag || ''), '', offset)
  else if (v === 'country') res = await radioApi.popular(String(route.query.code || ''), offset)
  else if (v === 'region') res = await radioApi.region(String(route.query.code || ''), String(route.query.region || ''), offset)
  else if (v === 'near') res = await radioApi.popular(load.country || country.value, offset)
  const data = (res && res.data) || {}
  return { got: data.stations || [], next: data.next ?? null }
}

async function fetchFor() {
  const v = view.value
  const mine = ++asked
  Object.assign(load, fresh(), { countries: load.countries, busy: true })
  try {
    if (searching.value) {
      const res = await radioApi.search(query.value.trim())
      if (mine === asked) load.stations = res.data.stations || []
    } else if (v === 'near') {
      const data = await nearStations()
      if (mine === asked) Object.assign(load, { near: data.near || [], more: data.more || [], place: data.place, country: data.country || '', done: false })
    } else if (['popular', 'tag', 'region'].includes(v)) {
      const { got, next } = await page(v, 0)
      if (mine === asked) Object.assign(load, { stations: got, offset: next || 0, done: next == null })
    } else if (v === 'country') {
      const code = String(route.query.code || '')
      const [regions, { got, next }] = await Promise.all([radioApi.regions(code).then((r) => r.data.regions || []).catch(() => []), page(v, 0)])
      if (mine === asked) Object.assign(load, { regions, stations: got, offset: next || 0, done: next == null })
    } else if (v === 'places' && !load.countries.length) {
      const res = await radioApi.countries()
      if (mine === asked) load.countries = res.data.countries || []
      // Where "around here" is, for its card, from what was asked ahead.
      nearStations().then((data) => mine === asked && (load.place = data.place, load.country = data.country || '')).catch(() => {})
    }
  } catch (err) {
    if (mine !== asked) return
    load.error = !err || !err.response || err.response.status === 503 ? 'offline' : 'failed'
  } finally {
    if (mine === asked) load.busy = false
  }
}
function refresh() {
  fetchFor()
}

// Scrolled to the end: the next page, each station once.
async function loadMore() {
  if (load.moreBusy || load.done || load.busy) return
  const v = view.value
  const mine = asked
  load.moreBusy = true
  try {
    const shown = new Set([...load.near, ...load.more, ...load.stations].map((s) => s.uuid))
    let added = []
    // Near you's "more" starts among stations already shown: a few pages on
    // until something new comes, never for ever.
    for (let tries = 0; tries < 3 && !added.length && !load.done; tries++) {
      const { got, next } = await page(v, load.offset)
      if (mine !== asked) return
      load.offset = next || 0
      load.done = next == null
      added = got.filter((s) => !shown.has(s.uuid))
    }
    if (v === 'near') load.more = [...load.more, ...added]
    else load.stations = [...load.stations, ...added]
  } catch {
    // tried again when the end comes into sight again
  } finally {
    if (mine === asked) load.moreBusy = false
  }
}

watch(
  () => [view.value, route.query.tag, route.query.code, route.query.region, order.value, country.value],
  () => {
    if (route.name === 'Radio' && !searching.value) fetchFor()
  },
  { immediate: true }
)
let typing = 0
watch(query, () => {
  clearTimeout(typing)
  if (filtering.value) return
  if (!searching.value) {
    fetchFor()
    return
  }
  load.stations = []
  load.busy = true
  typing = setTimeout(fetchFor, 350)
})

// --- Words ---------------------------------------------------------------------
const shownCountryCode = computed(() => load.country || country.value)
const autoName = computed(() => countryName(region.value || (radioCountryChoice.value === 'auto' ? load.country : ''), locale.value))
const whereLine = computed(() => {
  const name = countryName(shownCountryCode.value, locale.value)
  const city = load.place && load.place.city
  if (city && name) return t('radio.whereCity', { place: city, country: name })
  return name ? t('radio.whereCountry', { country: name }) : t('radio.whereNowhere')
})
const aroundName = computed(() => {
  const city = load.place && load.place.city
  return t('radio.around', { place: city || countryName(shownCountryCode.value, locale.value) || t('radio.near') })
})
const nearTitle = computed(() => (load.place && load.place.city ? t('radio.nearIn', { place: load.place.city }) : t('radio.near')))
const moreTitle = computed(() => {
  const name = countryName(shownCountryCode.value, locale.value)
  return name ? (load.near.length ? t('radio.moreIn', { country: name }) : t('radio.popularIn', { country: name })) : t('radio.popularWorld')
})
const popularTitle = computed(() => (order.value === 'clicktrend' ? t('radio.trending') : t('radio.popularWorld')))
const tagTitle = computed(() => {
  const g = GENRES.find((x) => x.tag === route.query.tag)
  return g ? genreName(g, t) : String(route.query.tag || '')
})
const countryTitle = computed(() => t('radio.popularIn', { country: countryName(String(route.query.code || ''), locale.value) }))
const regionTitle = computed(() => `${route.query.region || ''}, ${countryName(String(route.query.code || ''), locale.value)}`)
const REGIONS_SHOWN = 12
const allRegions = ref(false)
watch(() => route.query.code, () => (allRegions.value = false))
const shownRegions = computed(() => (allRegions.value ? load.regions : load.regions.slice(0, REGIONS_SHOWN)))
const shownCountries = computed(() => {
  const words = query.value.trim().toLowerCase()
  const list = load.countries.map((c) => ({ ...c, label: countryName(c.code, locale.value) }))
  list.sort((a, b) => a.label.localeCompare(b.label, locale.value))
  return words ? list.filter((c) => c.label.toLowerCase().includes(words) || c.name.toLowerCase().includes(words)) : list
})
function flag(code) {
  return String(code).toUpperCase().replace(/./g, (ch) => String.fromCodePoint(127397 + ch.charCodeAt(0)))
}
function pick(code) {
  setRadioCountry(code)
  router.replace({ name: 'Radio', query: { view: 'near' } })
}
function fromList(name) {
  return { kind: 'radio', name, path: route.fullPath }
}

// "Add a station": a sheet of its own, read the first time it opens. A link
// typed into the search goes into it.
const AddStationSheet = defineAsyncComponent(() => import('/src/components/radio/AddStationSheet.vue'))
const adding = ref(false)
const addingLink = ref('')
function openAdd(text = '') {
  addingLink.value = looksLikeLink(text) ? String(text).trim() : ''
  adding.value = true
}
function onSaved() {
  if (view.value !== 'favourites' || searching.value) go('favourites')
}

// Loading, offline, failed, empty, or the list: said the same way everywhere.
// Never an empty space: while a list comes, it says so; empty, it says that
// too, with a way to try again (and, near you, to choose a place).
const StationState = defineComponent({
  props: { load: Object, count: Number, empty: String, emptyHint: String, places: Boolean, add: Boolean },
  emits: ['retry', 'places', 'add'],
  setup(props, { slots, emit }) {
    return () => {
      const l = props.load
      if (props.count) return slots.default ? slots.default() : null
      if (l.busy)
        return h('div', { class: 'rd-skeletons', role: 'status' }, [
          h('p', { class: 'rd-loading' }, [h('span', { class: 'spinner h-4 w-4' }), t('radio.loading')]),
          ...[1, 2, 3, 4, 5, 6].map((n) => h('div', { key: n, class: 'skeleton rd-skeleton' })),
        ])
      if (l.error === 'offline') return h(OfflineCard, { compact: true, text: t('radio.offlineList') })
      const again = h('button', { class: 'btn btn-pill rd-again', onClick: () => emit('retry') }, t('radio.tryAgain'))
      if (l.error) return h('div', { class: 'rd-failed' }, [h('p', t('radio.failedList')), again])
      return h('div', { class: 'rd-failed' }, [
        h(EmptyState, { icon: 'ph:radio', title: props.empty, text: props.emptyHint || '', compact: true }),
        h('div', { class: 'rd-again-row' }, [
          again,
          props.places && h('button', { class: 'btn btn-pill rd-again', onClick: () => emit('places') }, t('radio.choosePlace')),
          props.add && h('button', { class: 'btn btn-pill rd-again', onClick: () => emit('add') }, t('radio.cantFindAdd')),
        ]),
      ])
    }
  },
})
</script>

<style scoped>
/* The header's tile and the colour behind it (ViewHeader). */
.radio :deep(.vh.tile-radio) {
  --band: rgb(229 72 77 / 0.24);
}
.radio :deep(.vh-tile.tile-radio) {
  background: linear-gradient(135deg, #d6334a, #ff9b54);
}
.rd-top {
  position: sticky;
  top: var(--sticky-top, 0px);
  z-index: 3;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 4px;
  padding-bottom: 10px;
  background: rgb(var(--c-panel));
}
.rd-search {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 48px;
  padding: 0 8px 0 14px;
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.07);
  box-shadow: inset 0 0 0 1px rgb(var(--c-tint) / 0.06);
}
.rd-search:focus-within {
  box-shadow: inset 0 0 0 2px rgb(var(--c-accent) / 0.6);
}
.rd-search input {
  flex: 1;
  min-width: 0;
  height: 100%;
  background: transparent;
  font-size: 15px;
  color: rgb(var(--c-fg));
  outline: none;
}
.rd-search input::-webkit-search-cancel-button {
  display: none;
}
.rd-clear {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.6);
}
.rd-chips {
  display: flex;
  gap: 8px;
  margin: 0 -16px;
  padding: 0 16px;
  overflow-x: auto;
  scrollbar-width: none;
}
.rd-chips::-webkit-scrollbar {
  display: none;
}
.rd-chip {
  flex-shrink: 0;
  height: 40px;
  padding: 0 16px;
  font-size: 14px;
}
.rd-section {
  padding-top: 6px;
}
.rd-gap {
  margin-top: 22px;
}
.rd-seg {
  margin-bottom: 10px;
}
.rd-seg .seg-item {
  height: 36px;
  font-size: 14px;
}
.rd-where {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 44px;
  margin-bottom: 6px;
  font-size: 13.5px;
  color: rgb(var(--c-fg) / 0.75);
}
.rd-link {
  flex-shrink: 0;
  min-height: 44px;
  padding: 0 6px;
  margin-inline-start: auto;
  font-weight: 650;
  color: rgb(var(--c-accent));
}
.rd-genres {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 10px;
}
.rd-genre {
  display: flex;
  align-items: flex-end;
  min-height: 84px;
  padding: 14px;
  border-radius: 16px;
  background: linear-gradient(135deg, hsl(var(--hue) 55% 36%), hsl(calc(var(--hue) + 35) 60% 50%));
  color: #fff;
  font-size: 16px;
  font-weight: 750;
  text-align: start;
}
.rd-around {
  display: flex;
  align-items: center;
  gap: 14px;
  width: 100%;
  min-height: 72px;
  padding: 10px 14px;
  border-radius: 18px;
  background: rgb(var(--c-tint) / 0.07);
  text-align: start;
}
.rd-around-icon {
  display: grid;
  place-items: center;
  flex-shrink: 0;
  width: 48px;
  height: 48px;
  border-radius: 14px;
  background: linear-gradient(135deg, #d6334a, #ff9b54);
  color: #fff;
}
.rd-around-words {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
}
.rd-around-name {
  font-size: 16px;
  font-weight: 700;
  color: rgb(var(--c-fg));
}
.rd-around-sub {
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.62);
}
.rd-regions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.rd-region {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 44px;
  padding: 0 14px;
  border-radius: 999px;
  background: rgb(var(--c-tint) / 0.07);
  font-size: 14px;
  font-weight: 600;
  color: rgb(var(--c-fg));
}
.rd-region-count {
  font-size: 12px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.55);
}
.rd-region.is-more {
  color: rgb(var(--c-accent));
}
.rd-countries {
  display: flex;
  flex-direction: column;
}
.rd-country {
  display: flex;
  align-items: center;
  gap: 14px;
  min-height: 56px;
  padding: 0 10px;
  border-radius: 14px;
  text-align: start;
  color: rgb(var(--c-fg));
}
.rd-country:hover,
.rd-country:active {
  background: rgb(var(--c-tint) / 0.06);
}
.rd-country.is-auto {
  margin-bottom: 6px;
  background: rgb(var(--c-tint) / 0.06);
}
.rd-flag {
  width: 28px;
  font-size: 22px;
  text-align: center;
}
.rd-country-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 15px;
  font-weight: 550;
}
.rd-country-count {
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--c-fg) / 0.5);
}
.rd-note {
  margin-bottom: 8px;
  font-size: 13.5px;
  color: rgb(var(--c-fg) / 0.7);
}
.rd-failed {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 32px 16px;
  text-align: center;
  color: rgb(var(--c-fg) / 0.75);
}
.rd-skeletons {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
/* Drawn by StationState: only its outer box carries this page's scope. */
.rd-skeletons :deep(.rd-loading) {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 32px;
  font-size: 13.5px;
  color: rgb(var(--c-fg) / 0.7);
}
.rd-failed :deep(.rd-again-row) {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
}
.rd-failed :deep(.rd-again) {
  min-height: 44px;
}
.rd-skeletons :deep(.rd-skeleton) {
  height: 64px;
  border-radius: 16px;
}
.rd-add-row {
  display: flex;
  justify-content: center;
  margin-top: 24px;
}
.rd-add-btn {
  min-height: 44px;
  gap: 6px;
}
.rd-credit {
  margin-top: 28px;
  font-size: 12px;
  color: rgb(var(--c-fg) / 0.45);
}
</style>
