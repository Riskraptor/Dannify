// Telling someone, the way that reaches them (model/notify.js), and the
// room's small sounds (model/sounds.js).
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

const toasts = []
const bridge = { isApp: false, isAndroid: false, appNotify: vi.fn(async () => false) }
vi.mock('/src/model/toast', () => ({ toast: (msg, opts) => toasts.push({ msg, opts }) }))
vi.mock('/src/desktop/bridge', () => bridge)

const { notify, notifyAway, looking, resetNotify, canAskWeb, previewsOn, setPreviews, pageFor } = await import('/src/model/notify')
const sounds = await import('/src/model/sounds')

let focused = true
let hidden = false
const shown = []
class FakeNotification {
  static permission = 'default'
  constructor(title, opts) {
    shown.push({ title, ...opts })
  }
  close() {}
}

beforeEach(() => {
  toasts.length = 0
  shown.length = 0
  focused = true
  hidden = false
  bridge.appNotify.mockReset()
  bridge.appNotify.mockResolvedValue(false)
  FakeNotification.permission = 'default'
  vi.stubGlobal('document', {
    get visibilityState() {
      return hidden ? 'hidden' : 'visible'
    },
    hasFocus: () => focused,
  })
  vi.stubGlobal('Notification', FakeNotification)
  resetNotify()
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('a notification', () => {
  it('is the app’s toast while the person is looking at Dannify', async () => {
    expect(looking()).toBe(true)
    expect(await notify({ title: 'Ana', text: 'hi', tag: 'room-chat' })).toBe('toast')
    expect(bridge.appNotify).not.toHaveBeenCalled()
    expect(toasts[0].msg).toBe('Ana: hi')
  })

  it('is the system’s own when they are not, through the app', async () => {
    focused = false
    bridge.appNotify.mockResolvedValue(true)
    expect(await notify({ title: 'Ana', text: 'hi', tag: 'room-chat' })).toBe('app')
    expect(bridge.appNotify).toHaveBeenCalledWith({ title: 'Ana', text: 'hi', tag: 'room-chat' })
    expect(toasts).toHaveLength(0)
  })

  it('is the browser’s when the app cannot and the browser was allowed, else a toast', async () => {
    hidden = true
    FakeNotification.permission = 'granted'
    expect(await notify({ title: 'Ana', text: 'hi', tag: 'a' })).toBe('web')
    expect(shown[0]).toMatchObject({ title: 'Ana', body: 'hi', tag: 'a', silent: true })
    FakeNotification.permission = 'denied'
    expect(await notify({ title: 'Ana', text: 'again', tag: 'b' })).toBe('toast')
    bridge.appNotify.mockRejectedValue(new Error('gone'))
    expect(await notify({ title: 'Ana', text: 'and again', tag: 'c' })).toBe('toast')
  })

  it('is one for a burst, the newest, said with how many', async () => {
    vi.useFakeTimers()
    focused = false
    bridge.appNotify.mockResolvedValue(true)
    const summary = (n) => `${n} new`
    await notify({ title: 'Ana', text: 'one', tag: 'room-chat', summary, summaryTitle: 'Room' })
    expect(await notify({ title: 'Juma', text: 'two', tag: 'room-chat', summary, summaryTitle: 'Room' })).toBe('held')
    expect(await notify({ title: 'Juma', text: 'three', tag: 'room-chat', summary, summaryTitle: 'Room' })).toBe('held')
    // Another kind is not held by this one.
    await notify({ title: 'Ana', text: 'mention', tag: 'room-mention' })
    expect(bridge.appNotify).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(4100)
    expect(bridge.appNotify).toHaveBeenCalledTimes(3)
    expect(bridge.appNotify).toHaveBeenLastCalledWith({ title: 'Room', text: '3 new', tag: 'room-chat' })
  })

  it('says where it comes from, outside Dannify', async () => {
    focused = false
    bridge.appNotify.mockResolvedValue(true)
    await notify({ title: 'Ana', text: 'hi', tag: 'room-chat', source: 'Listen together' })
    expect(bridge.appNotify).toHaveBeenCalledWith({ title: 'Ana \u00b7 Listen together', text: 'hi', tag: 'room-chat' })
  })

  it('keeps who and what in Dannify when previews are off', async () => {
    focused = false
    bridge.appNotify.mockResolvedValue(true)
    setPreviews(false)
    try {
      const secret = {
        title: 'Ana',
        text: 'the secret words',
        tag: 'room-chat',
        source: 'Listen together',
        hidden: { title: 'New message in Listen together' },
        conversation: { id: 'm1', from: 'Ana', fromId: 'a1', room: 'Listen together', at: 1, me: 'Me' },
      }
      await notify(secret)
      expect(bridge.appNotify).toHaveBeenCalledWith({ title: 'New message in Listen together', text: '', tag: 'room-chat' })
      expect(JSON.stringify(bridge.appNotify.mock.calls)).not.toContain('secret')
      expect(JSON.stringify(bridge.appNotify.mock.calls)).not.toContain('Ana')

      // The browser's, the same.
      hidden = true
      bridge.appNotify.mockResolvedValue(false)
      FakeNotification.permission = 'granted'
      resetNotify()
      await notify(secret)
      expect(shown[0]).toMatchObject({ title: 'New message in Listen together', body: '' })
    } finally {
      setPreviews(true)
    }
    expect(previewsOn.value).toBe(true)
  })

  it('still shows the words inside Dannify when previews are off', async () => {
    setPreviews(false)
    try {
      await notify({ title: 'Ana', text: 'hi', tag: 'room-mention', hidden: { title: 'A message' } })
      expect(toasts[0].msg).toBe('Ana: hi')
    } finally {
      setPreviews(true)
    }
  })

  it('tells one message once, however often it is heard', async () => {
    focused = false
    bridge.appNotify.mockResolvedValue(true)
    const m1 = { title: 'Ana', text: 'hi', tag: 'room-mention', steady: true, conversation: { id: 'm1' } }
    expect(await notify(m1)).toBe('app')
    expect(await notify(m1)).toBe('told')
    expect(bridge.appNotify).toHaveBeenCalledTimes(1)
  })

  it('is told less and less often while a room keeps talking, and at once again after a quiet spell', async () => {
    vi.useFakeTimers()
    focused = false
    bridge.appNotify.mockResolvedValue(true)
    const say = () => notify({ title: 'Ana', text: 'word', tag: 'room-chat', summary: (n) => `${n} new`, summaryTitle: 'Room' })
    await say()
    // A message every second for a minute and a half.
    for (let i = 0; i < 90; i++) {
      await vi.advanceTimersByTimeAsync(1000)
      await say()
    }
    const told = bridge.appNotify.mock.calls.length
    expect(told).toBeGreaterThan(2)
    expect(told).toBeLessThanOrEqual(6)
    await vi.advanceTimersByTimeAsync(40000)
    const after = bridge.appNotify.mock.calls.length
    await vi.advanceTimersByTimeAsync(3 * 60 * 1000)
    expect(await say()).toBe('app')
    expect(bridge.appNotify).toHaveBeenCalledTimes(after + 1)
  })

  it('keeps every mention, at the short gap', async () => {
    vi.useFakeTimers()
    focused = false
    bridge.appNotify.mockResolvedValue(true)
    const say = (n) => notify({ title: 'Ana', text: `@me ${n}`, tag: 'room-mention', steady: true })
    await say(1)
    for (let i = 2; i <= 4; i++) {
      await vi.advanceTimersByTimeAsync(5000)
      expect(await say(i)).toBe('app')
    }
    expect(bridge.appNotify).toHaveBeenCalledTimes(4)
  })

  it('opens the update’s screen for an update, and the devices’ for a device', () => {
    expect(pageFor('update-ready')).toEqual({ name: 'Settings', query: { pane: 'about' } })
    expect(pageFor('update-failed')).toEqual({ name: 'Settings', query: { pane: 'about' } })
    expect(pageFor('devices-note')).toEqual({ name: 'Settings', query: { pane: 'devices' } })
    expect(pageFor('room-chat')).toBe(null)
    expect(pageFor('')).toBe(null)
  })

  it('tells what is said while out of sight only then, and only once', async () => {
    bridge.appNotify.mockResolvedValue(true)
    const ready = { title: 'Dannify 5.1 is ready', text: 'Restart it', tag: 'update-ready', once: 'update-5.1' }
    expect(await notifyAway(ready)).toBe('looking')
    focused = false
    expect(await notifyAway(ready)).toBe('app')
    expect(await notifyAway(ready)).toBe('told')
    expect(bridge.appNotify).toHaveBeenCalledTimes(1)
    expect(toasts).toHaveLength(0)
  })

  it('is never told while the owner’s pause is up', async () => {
    vi.stubGlobal('document', {
      visibilityState: 'hidden',
      hasFocus: () => false,
      documentElement: { hasAttribute: (name) => name === 'data-gate' },
    })
    bridge.appNotify.mockResolvedValue(true)
    expect(await notify({ title: 'Ana', text: 'hi', tag: 'room-chat' })).toBe('gated')
    expect(bridge.appNotify).not.toHaveBeenCalled()
    expect(toasts).toHaveLength(0)
  })

  it('is asked of a browser only, and only once undecided', () => {
    expect(canAskWeb()).toBe(true)
    FakeNotification.permission = 'granted'
    expect(canAskWeb()).toBe(false)
  })
})

describe('the room’s sounds', () => {
  beforeEach(() => sounds.resetSounds())

  it('are on until switched off, and the choice is kept', () => {
    const kept = new Map()
    vi.stubGlobal('localStorage', { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, String(v)) })
    expect(sounds.soundsOn.value).toBe(true)
    sounds.setSounds(false)
    expect(sounds.soundsOn.value).toBe(false)
    expect(kept.get('dn.roomSounds')).toBe('0')
    sounds.setSounds(true)
    expect(kept.get('dn.roomSounds')).toBe('1')
  })

  it('are never too close together, nor too many at once', () => {
    const t = 1_000_000
    expect(sounds.allowed('message', t)).toBe(true)
    expect(sounds.allowed('message', t + 100)).toBe(false)
    expect(sounds.allowed('reaction', t + 100)).toBe(true)
    expect(sounds.allowed('join', t + 200)).toBe(true)
    // Three in a moment: the fourth waits, whatever it is.
    expect(sounds.allowed('mention', t + 300)).toBe(false)
    expect(sounds.allowed('mention', t + 1700)).toBe(true)
    expect(sounds.allowed('nothing-such', t + 5000)).toBe(false)
  })

  it('are short and soft', () => {
    for (const [kind, sound] of Object.entries(sounds.SOUNDS)) {
      const end = Math.max(...sound.notes.map(([, when, length]) => when + length))
      expect(end, kind).toBeLessThan(0.6)
      for (const [freq, , , loud] of sound.notes) {
        expect(freq).toBeGreaterThan(200)
        expect(loud).toBeLessThanOrEqual(1)
      }
    }
  })

  it('play nowhere and break nothing without WebAudio', () => {
    sounds.setSounds(true)
    expect(sounds.play('message')).toBe(false)
  })

  it('are quiet while the owner’s pause is up, without counting', () => {
    sounds.setSounds(true)
    vi.stubGlobal('document', { documentElement: { hasAttribute: (name) => name === 'data-gate' } })
    expect(sounds.play('message')).toBe(false)
    vi.unstubAllGlobals()
    // Not counted as played: the next one may sound at once.
    expect(sounds.allowed('message')).toBe(true)
  })
})
