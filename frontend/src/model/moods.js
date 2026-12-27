import { ref } from 'vue'
import API from '/src/model/api'
import { failedForNetwork, whenOnline } from '/src/model/connectivity'

// Moods and genres from YouTube Music, for Search before anything is typed
// (and each one's page of playlists). Read once a session; the server keeps
// them for half a day.

const sections = ref([])
const loaded = ref(false)
const failed = ref(false)
// Failed for want of a connection: loaded again by itself once it is back.
const offline = ref(false)
let loading = null

export function loadMoods() {
  if (loaded.value && sections.value.length) return Promise.resolve()
  if (!loading) {
    loading = API.getMoods()
      .then((res) => {
        sections.value = (res.data && res.data.sections) || []
        failed.value = false
        offline.value = false
      })
      .catch(async (err) => {
        failed.value = true
        offline.value = await failedForNetwork(err)
        if (offline.value) whenOnline(() => loadMoods())
      })
      .finally(() => {
        loaded.value = true
        loading = null
      })
  }
  return loading
}

// Bold, distinct colours, each mood keeping the same one every time, and each
// dark enough for the white words on it to be read (4.5:1).
export const COLOURS = [
  '#de3200', '#1e3264', '#8c65aa', '#148808', '#e31159', '#467c93', '#b55b07',
  '#0d71e9', '#af2896', '#e71429', '#0d71e7', '#8400e7', '#7155ff', '#268368',
  '#d53f00', '#503750', '#056952', '#ac6038', '#de118b', '#283ea8',
]

export function moodColour(title) {
  let h = 0
  for (const ch of String(title || '')) h = (h * 31 + ch.codePointAt(0)) >>> 0
  return COLOURS[h % COLOURS.length]
}

// A picture for the tile, by what the mood is called.
const GLYPHS = [
  [/chill|relax|calm/i, 'ph:coffee'],
  [/commute|drive|road/i, 'ph:car-profile'],
  [/energ|power|pump/i, 'ph:lightning'],
  [/feel good|happy|good vibes/i, 'ph:smiley'],
  [/focus|study|concentr/i, 'ph:target'],
  [/gaming|game/i, 'ph:game-controller'],
  [/party|club|dance/i, 'ph:confetti'],
  [/romance|love/i, 'ph:heart'],
  [/sad|heartbreak|melanchol/i, 'ph:cloud-rain'],
  [/sleep|night/i, 'ph:moon-stars'],
  [/workout|fitness|gym/i, 'ph:barbell'],
  [/classical|piano|orchestr/i, 'ph:piano-keys'],
  [/gospel|christian|worship/i, 'ph:church'],
  [/hip.?hop|rap/i, 'ph:microphone'],
  [/rock|metal|indie|alternative/i, 'ph:guitar'],
  [/pop/i, 'ph:star'],
  [/african|afro|amapiano/i, 'ph:globe-hemisphere-east'],
  [/jazz|blues|soul/i, 'ph:vinyl-record'],
  [/electronic|edm|house|techno/i, 'ph:wave-sine'],
  [/reggae|caribbean|latin/i, 'ph:sun'],
  [/country|folk/i, 'ph:leaf'],
  [/r&b|r and b/i, 'ph:headphones'],
  [/decade|throwback|[0-9]0s/i, 'ph:radio'],
]

export function moodGlyph(title) {
  const found = GLYPHS.find(([re]) => re.test(String(title || '')))
  return found ? found[1] : 'ph:music-notes'
}

export function useMoods() {
  return { sections, loaded, failed, offline, load: loadMoods }
}
