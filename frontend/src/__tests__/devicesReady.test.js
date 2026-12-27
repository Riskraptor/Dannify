// A phone's readiness (model/devices/engine.js readyNow): put away while
// paused, it says 'open-app' at once (Android freezes it soon after), and the
// other devices are told; back in sight, or playing, it is ready again.
import { describe, it, expect, vi, beforeAll } from 'vitest'
import { ref, nextTick } from 'vue'

const attached = []
vi.mock('/src/model/api', () => ({
  default: {
    devicesStatus: async () => ({ data: { on: true, paired: true, line: 'up', joined: true, me: null, list: [], pair: null, error: '' } }),
    devicesAttach: async (facts) => {
      attached.push(facts)
      return { data: { on: true, paired: true, line: 'up', joined: true, me: null, list: [], pair: null, error: '' } }
    },
    devicesSend: async () => ({ data: { sent: true, i: '1' } }),
  },
}))
vi.mock('/src/model/toast', () => ({ toast: () => {} }))
vi.mock('/src/i18n', () => ({ t: (key) => key }))
vi.mock('/src/model/control', () => ({ isOff: () => false, stopIfOff: () => false }))
vi.mock('/src/desktop/bridge', () => ({ isAndroid: true }))
const player = {
  playlist: ref([]),
  currentTrack: ref(null),
  currentIndex: ref(-1),
  isPlaying: ref(false),
  isBuffering: ref(false),
  currentTime: ref(0),
  upcoming: ref([]),
  volume: ref(1),
  isMuted: ref(false),
  shuffle: ref(false),
  repeatMode: ref('off'),
  playbackRate: ref(1),
  seeks: ref(0),
}
vi.mock('/src/model/player', () => ({ usePlayer: () => player, songToTrack: (s) => s }))
vi.mock('/src/model/player/transport', () => ({ exactTime: () => 0, setRemoteHook: () => {} }))

let visibility = 'visible'
const heard = []
vi.stubGlobal('document', {
  get visibilityState() {
    return visibility
  },
  addEventListener: (type, fn) => type === 'visibilitychange' && heard.push(fn),
  removeEventListener() {},
})
const kept = new Map()
vi.stubGlobal('localStorage', {
  getItem: (k) => kept.get(k) ?? null,
  setItem: (k, v) => kept.set(k, String(v)),
  removeItem: (k) => kept.delete(k),
})

const eng = await import('/src/model/devices/engine')

async function settle() {
  for (let i = 0; i < 5; i++) {
    await nextTick()
    await Promise.resolve()
  }
}

function setShown(state) {
  visibility = state
  for (const fn of heard) fn()
}

describe('a phone put away', () => {
  beforeAll(async () => {
    await eng.start()
    await settle()
  })

  it('is ready on screen', () => {
    expect(eng.readyNow()).toBe('yes')
    expect(attached.at(-1).ready).toBe('yes')
  })

  it('says it needs opening once it is put away paused, and the others are told', async () => {
    const before = attached.length
    setShown('hidden')
    await settle()
    expect(eng.readyNow()).toBe('open-app')
    expect(attached.length).toBe(before + 1)
    expect(attached.at(-1).ready).toBe('open-app')
  })

  it('is ready again while it plays out of sight', async () => {
    player.isPlaying.value = true
    await settle()
    expect(eng.readyNow()).toBe('yes')
    expect(attached.at(-1).ready).toBe('yes')
    player.isPlaying.value = false
    await settle()
    expect(attached.at(-1).ready).toBe('open-app')
  })

  it('is ready again back on screen', async () => {
    setShown('visible')
    await settle()
    expect(eng.readyNow()).toBe('yes')
    expect(attached.at(-1).ready).toBe('yes')
  })
})
