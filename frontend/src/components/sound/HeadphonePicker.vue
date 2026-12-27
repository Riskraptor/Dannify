<template>
  <!-- Your headphones' correction, from AutoEq's measurements: search for
       the model, pick one, and it is heard at once. The list and each model
       are fetched by Dannify's own server and kept there, so what was found
       once is found again offline (Backend/dannify/autoeq.py); the chosen
       model's filters are kept here too, and play with no connection. -->
  <div class="hpk">
    <div class="hpk-head">
      <button class="hpk-back" :aria-label="t('nav.back')" @click="emit('back')">
        <Icon icon="ph:arrow-left" class="h-5 w-5" />
      </button>
      <p class="hpk-title">{{ t('audio.headphones') }}</p>
    </div>
    <p class="hpk-hint">{{ t('audio.headphonesHint') }}</p>

    <div v-if="hp" class="hpk-now">
      <div class="hpk-line">
        <span class="hpk-name">
          <b>{{ hp.name }}</b>
          <small>{{ t('audio.measuredBy', { source: hp.source }) }}</small>
        </span>
        <input
          type="checkbox"
          class="switch"
          :checked="hp.on"
          :aria-label="t('audio.correction')"
          @change="setHeadphonesOn($event.target.checked)"
        />
      </div>
      <div class="hpk-acts">
        <button class="hpk-act" @click="toBands">
          <Icon icon="ph:sliders-horizontal" class="h-4 w-4" />{{ t('audio.toBands') }}
        </button>
        <button class="hpk-act" @click="setHeadphones(null)">
          <Icon icon="ph:x" class="h-4 w-4" />{{ t('playlists.remove') }}
        </button>
      </div>
    </div>

    <label class="hpk-search">
      <Icon icon="ph:magnifying-glass" class="h-4 w-4 flex-none opacity-60" />
      <input
        ref="field"
        v-model="query"
        type="search"
        enterkeyhint="search"
        autocomplete="off"
        spellcheck="false"
        :placeholder="t('audio.searchHeadphones')"
        :aria-label="t('audio.searchHeadphones')"
        @keydown.stop
      />
      <span v-if="busy" class="spinner flex-none opacity-60" />
    </label>

    <p v-if="problem" class="hpk-note is-problem" role="status">{{ t(`audio.${problem}`) }}</p>
    <p v-else-if="query.trim().length > 1 && !busy && !results.length" class="hpk-note" role="status">{{ t('audio.noModels') }}</p>

    <ul v-if="results.length" class="hpk-list">
      <li v-for="r in results" :key="r.path">
        <button class="hpk-item" :class="{ 'is-on': hp && hp.name === r.name && hp.source === r.source }" :disabled="!!loading" @click="choose(r)">
          <span class="hpk-name">
            <b>{{ r.name }}</b>
            <small>{{ r.source }}{{ r.rig ? ` · ${r.rig}` : '' }} · {{ t(`audio.${FORMS[r.form] || 'overEar'}`) }}</small>
          </span>
          <span v-if="loading === r.path" class="spinner flex-none opacity-60" />
          <Icon v-else-if="hp && hp.name === r.name && hp.source === r.source" icon="ph:check-bold" class="h-4 w-4 flex-none text-accent" />
        </button>
      </li>
    </ul>

    <button class="hpk-credit" @click="desktop.openExternal('https://github.com/jaakkopasanen/AutoEq')">
      {{ t('audio.credit') }}
      <Icon icon="ph:arrow-square-out" class="h-3.5 w-3.5" />
    </button>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { Icon } from '@iconify/vue'
import config from '/src/config.js'
import { createClient } from '/src/model/http'
import { headphones, setHeadphones } from '/src/model/player/mixer'
import { headphonesToBands, setHeadphonesOn } from '/src/model/player/soundMore'
import { desktop } from '/src/desktop/bridge'
import { useI18n } from '/src/i18n'
import { useUi } from '/src/model/ui'

const emit = defineEmits(['back'])
const { t } = useI18n()
const ui = useUi()
const client = createClient({ baseURL: `${config.PROTOCOL}//${config.BACKEND}:${config.PORT}${config.BASEURL}` })
const FORMS = { 'in-ear': 'inEar', 'over-ear': 'overEar', earbud: 'earbud' }

const hp = computed(() => headphones.value)
const field = ref(null)
const query = ref('')
const results = ref([])
const busy = ref(false)
const loading = ref('')
// 'offline' or 'failed', said in place of the list.
const problem = ref('')
let timer = 0
let asked = 0

// What the server answered no to: offline, or a model it could not read.
const why = (e) => (e && (e.status === 503 || !e.status) ? 'offline' : 'failed')

watch(query, (q) => {
  clearTimeout(timer)
  problem.value = ''
  const words = q.trim()
  if (words.length < 2) {
    results.value = []
    busy.value = false
    return
  }
  busy.value = true
  timer = setTimeout(async () => {
    const mine = ++asked
    try {
      const res = await client.get('/api/autoeq/search', { params: { q: words }, timeout: 30000 })
      if (mine === asked) results.value = (res.data && res.data.results) || []
    } catch (e) {
      if (mine === asked) {
        results.value = []
        problem.value = why(e)
      }
    } finally {
      if (mine === asked) busy.value = false
    }
  }, 280)
})

async function choose(r) {
  loading.value = r.path
  problem.value = ''
  try {
    const res = await client.get('/api/autoeq/profile', { params: { path: r.path }, timeout: 30000 })
    setHeadphones(res.data)
  } catch (e) {
    problem.value = why(e)
  } finally {
    loading.value = ''
  }
}

function toBands() {
  headphonesToBands()
  emit('back')
}

onMounted(() => {
  // A keyboard is there to type with; a phone's would cover the list.
  if (!ui.isTouch.value && field.value) field.value.focus({ preventScroll: true })
})
onBeforeUnmount(() => clearTimeout(timer))
</script>

<style scoped>
.hpk-head {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0 0 2px -6px;
}
.hpk-back {
  display: inline-grid;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 999px;
}
.hpk-back:hover {
  background: rgb(var(--c-tint) / 0.08);
}
html.is-touch .hpk-back {
  width: 44px;
  height: 44px;
}
.hpk-title {
  font-size: 15px;
  font-weight: 700;
}
.hpk-hint,
.hpk-note {
  margin: 2px 0 10px;
  font-size: 12px;
  line-height: 1.45;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.hpk-note.is-problem {
  color: rgb(var(--c-fg) / 0.85);
}
.hpk-now {
  margin-bottom: 12px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgb(var(--c-accent) / 0.1);
}
.hpk-line {
  display: flex;
  align-items: center;
  gap: 10px;
}
.hpk-name {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  text-align: left;
}
.hpk-name b {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13.5px;
  font-weight: 650;
}
.hpk-name small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11.5px;
  color: rgb(var(--c-fg) / var(--fg-55));
}
.hpk-acts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.hpk-act {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 12.5px;
  font-weight: 600;
  background: rgb(var(--c-tint) / 0.08);
}
.hpk-act:hover {
  background: rgb(var(--c-tint) / 0.14);
}
html.is-touch .hpk-act {
  min-height: 40px;
}
.hpk-search {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 40px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid rgb(var(--c-tint) / 0.12);
  background: rgb(var(--c-tint) / 0.05);
}
.hpk-search:focus-within {
  border-color: rgb(var(--c-accent) / 0.7);
}
html.is-touch .hpk-search {
  height: 48px;
}
.hpk-search input {
  flex: 1;
  min-width: 0;
  background: transparent;
  outline: none;
  font-size: 14px;
  color: rgb(var(--c-fg));
}
.hpk-search input::placeholder {
  color: rgb(var(--c-fg) / 0.42);
}
.hpk-list {
  margin: 8px -4px 0;
}
.hpk-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 48px;
  padding: 6px 8px;
  border-radius: 10px;
}
.hpk-item:hover,
.hpk-item.is-on {
  background: rgb(var(--c-tint) / 0.07);
}
html.is-touch .hpk-item {
  min-height: 56px;
}
.hpk-credit {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-top: 12px;
  font-size: 11px;
  text-align: left;
  color: rgb(var(--c-fg) / var(--fg-50));
}
.hpk-credit:hover {
  color: rgb(var(--c-fg));
}
html.is-touch .hpk-credit {
  min-height: 44px;
  margin-top: 4px;
}
</style>
