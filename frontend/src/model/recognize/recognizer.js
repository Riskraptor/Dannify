import { ref } from 'vue'
import config from '/src/config.js'
import { createClient } from '/src/model/http'
import { isAndroid, haptic, microphone } from '/src/desktop/bridge'
import { useConnectivity } from '/src/model/connectivity'
import { inRoom } from '/src/model/room/state'
import { currentTrack, isPlaying } from '/src/model/player/state'
import { pause, play, soundingHere } from '/src/model/player/transport'
import { createRecognizer } from './flow'
import { openMicrophone } from './capture'

// Name that song (flow.js), with the real microphone, the app's own server
// (Backend/dannify/routes/recognize.py) and, on a phone, Android's
// permission (desktop/bridge.js microphone). Opened from the phone's top bar
// on Home and Search, and from Search on a computer (RecognizeButton.vue).
//
// The sheet is an app of its own, made the first time it is opened and kept:
// it belongs to no page, so going from page to page never takes it away.

const client = createClient({
  baseURL: `${config.PROTOCOL}//${config.BACKEND}:${config.PORT}${config.BASEURL}`,
})

function timeZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || ''
  } catch {
    return ''
  }
}

const connectivity = useConnectivity()

// Which song a note is of: its id, or for a file its address.
const songKey = (track) => (track && (track.id || track.url)) || ''

// Dannify's own song would drown the room's: paused while listening, played
// on when the sheet closes. Only music playing on this device alone: in a
// room a pause is everyone's, so the room plays on.
const hush = {
  quiet() {
    if (inRoom.value || !soundingHere()) return null
    const key = songKey(currentTrack.value)
    pause()
    return { key }
  },
  back(note) {
    // Not if another song has been chosen, or it is already playing again.
    if (isPlaying.value || !note.key || songKey(currentTrack.value) !== note.key) return
    play()
  },
}

export const recognizer = createRecognizer({
  capture: openMicrophone,
  send: ({ session, pcm, ask, signal }) =>
    client
      .post('/api/recognize', new Blob([pcm], { type: 'application/octet-stream' }), {
        params: { session, ask: ask ? 1 : 0, zone: timeZone() },
        headers: { 'Content-Type': 'application/octet-stream' },
        timeout: ask ? 35000 : 15000,
        signal,
      })
      .then((res) => res.data),
  forget: (session) => {
    client.delete('/api/recognize', { params: { session }, timeout: 5000 }).catch(() => {})
  },
  mic: isAndroid ? { android: true, ...microphone } : { android: false, listening: () => {} },
  hush,
  isOffline: () => connectivity.isOffline.value,
  haptic,
})

export { recognizeShown } from './shown'

export const sheetOpen = ref(false)

let host = null
async function mountSheet() {
  if (host) return host
  host = (async () => {
    const [{ createApp }, { default: Sheet }] = await Promise.all([
      import('vue'),
      import('/src/components/recognize/RecognizeSheet.vue'),
    ])
    const el = document.createElement('div')
    el.className = 'recognize-host'
    document.body.appendChild(el)
    createApp(Sheet).mount(el)
  })().catch((err) => {
    host = null
    throw err
  })
  return host
}

/** The sheet, listening at once. */
export async function openRecognize() {
  await mountSheet()
  sheetOpen.value = true
  recognizer.start()
}

export function closeRecognize() {
  recognizer.stop()
  recognizer.release()
  sheetOpen.value = false
}

// Never listening out of sight: put away (a phone's home button, another
// window over a minimised one), the microphone goes off at once.
if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'hidden') recognizer.hidden()
  })
}
if (typeof window !== 'undefined') {
  // Android says so itself (MainActivity.onPause): the page may stay
  // "visible" behind another app.
  window.addEventListener('dannify:app-hidden', () => recognizer.hidden())
  // Back from Android's settings with the microphone allowed: it listens.
  window.addEventListener('dannify:app-resumed', () => {
    if (sheetOpen.value) recognizer.resumed()
  })
}
