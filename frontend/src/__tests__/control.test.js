// The owner's pause and switches, as the window learns and says them
// (model/control.js). The server is what enforces them; these are about the
// window knowing at once and saying it calmly, once.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

const toasts = []
vi.mock('/src/model/toast', () => ({ toast: (msg, opts) => toasts.push({ msg, opts }) }))
const away = []
vi.mock('/src/model/notify', () => ({ notifyAway: (opts) => away.push(opts) }))
vi.mock('/src/i18n', async () => {
  const { ref } = await import('vue')
  return {
    t: (key, args) => (args ? `${key} ${JSON.stringify(args)}` : key),
    currentLocale: ref('fr-FR'),
  }
})

const { createClient } = await import('/src/model/http')
const control = await import('/src/model/control')

function answer(status, body) {
  return { ok: status < 400, status, headers: new Map(), text: async () => JSON.stringify(body) }
}

beforeEach(() => {
  toasts.length = 0
  control.applyControl({})
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-10-25T12:00:00Z'))
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('what the live file says', () => {
  it('takes the pause and the switches', () => {
    control.applyControl({ pause: { id: 'p', text: { en: 'Back soon' } }, off: { downloads: { text: {} } } })
    expect(control.paused.value).toEqual({ id: 'p', text: { en: 'Back soon' } })
    expect(control.isOff('downloads')).toBe(true)
    expect(control.isOff('streaming')).toBe(false)
    control.applyControl({ pause: null, off: {} })
    expect(control.paused.value).toBe(null)
    expect(control.isOff('downloads')).toBe(false)
  })

  it('says the owner’s words in the person’s language when they wrote it', () => {
    expect(control.ownerWords({ en: 'Back soon', fr: 'Bientôt' })).toBe('Bientôt')
    expect(control.ownerWords({ en: 'Back soon' })).toBe('Back soon')
    expect(control.ownerWords(null)).toBe('')
  })
})

describe('told while out of sight', () => {
  it('the system says the pause began, with the owner’s words, and that it ended', async () => {
    away.length = 0
    control.applyControl({ pause: { id: 'p2', text: { en: 'Back at six' } } })
    await vi.dynamicImportSettled()
    expect(away).toEqual([{ title: 'ownerPause.noticeTitle', text: 'Back at six', tag: 'owner-pause' }])
    control.applyControl({ pause: null })
    await vi.dynamicImportSettled()
    expect(away[1]).toMatchObject({ title: 'welcomeBack.title', tag: 'owner-pause' })
  })
})

describe('the owner’s limits', () => {
  it('are taken when sensible, and the built-in ones hold otherwise', () => {
    expect(control.limits.value.edit_window).toBe(60)
    control.applyControl({ limits: { edit_window: 120, image_max: -5, file_max: 'big', idle_end: 900 } })
    expect(control.limits.value).toMatchObject({ edit_window: 120, idle_end: 900, image_max: 1_500_000, file_max: 8_000_000 })
    control.applyControl({ limits: { edit_window: 30 } })
    expect(control.limits.value.edit_window).toBe(30)
    expect(control.limits.value.idle_end).toBe(1800)
  })
})

describe('a part switched off', () => {
  it('is said once, with the owner’s words, and stops what was about to start', () => {
    control.applyControl({ off: { downloads: { text: { en: 'Back tomorrow' } } } })
    expect(control.stopIfOff('downloads')).toBe(true)
    expect(control.stopIfOff('downloads')).toBe(true)
    expect(toasts).toHaveLength(1)
    expect(toasts[0].msg).toContain('control.offToast')
    expect(toasts[0].msg).toContain('Back tomorrow')
    expect(control.stopIfOff('streaming')).toBe(false)
    vi.advanceTimersByTime(9000)
    control.stopIfOff('downloads')
    expect(toasts).toHaveLength(2)
  })
})

describe('a request the server refused for the owner', () => {
  it('shows the pause at once', async () => {
    vi.stubGlobal('fetch', async () => answer(503, { detail: 'paused', pause: { id: 'security-1', text: {} } }))
    const api = createClient()
    const err = await api.get('/api/library').catch((e) => e)
    expect(err.ownerRefused).toBe(true)
    expect(control.paused.value.id).toBe('security-1')
  })

  it('learns a switch it did not know of, and says so', async () => {
    vi.stubGlobal('fetch', async () => answer(403, { detail: 'switched_off', feature: 'share', text: { en: 'Soon' } }))
    const err = await createClient().post('/api/share/image', {}).catch((e) => e)
    expect(err.ownerRefused).toBe(true)
    expect(control.isOff('share')).toBe(true)
    expect(toasts.at(-1).msg).toContain('Soon')
  })

  it('leaves every other refusal alone', async () => {
    vi.stubGlobal('fetch', async () => answer(503, { detail: 'busy' }))
    const err = await createClient().get('/api/library').catch((e) => e)
    expect(err.ownerRefused).toBe(false)
    expect(control.paused.value).toBe(null)
  })
})

// --- 4.18: the window's own clock, and the welcome back -------------------------

function memoryStorage() {
  const data = new Map()
  return {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: (k) => data.delete(k),
    clear: () => data.clear(),
  }
}

function liveAnswers(...bodies) {
  const asked = []
  vi.stubGlobal('fetch', async (url) => {
    asked.push(String(url))
    const body = bodies.length > 1 ? bodies.shift() : bodies[0]
    return answer(200, typeof body === 'function' ? body() : body)
  })
  return asked
}

const settle = async () => {
  for (let i = 0; i < 6; i += 1) await Promise.resolve()
  await vi.advanceTimersByTimeAsync(0)
}

describe('the pause’s own clock', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', memoryStorage())
    control.dismissCelebration()
  })

  it('lifts on time by itself, without waiting for the server', async () => {
    const now = Date.now() / 1000
    const asked = liveAnswers({ pause: null, now: now + 31 })
    control.applyControl({ pause: { id: 'p', text: {}, until: now + 30 }, now })
    expect(control.paused.value.id).toBe('p')
    await vi.advanceTimersByTimeAsync(29000)
    expect(control.paused.value).not.toBe(null)
    await vi.advanceTimersByTimeAsync(1200)
    expect(control.paused.value).toBe(null)
    // It asks after, for the owner's welcome; it did not wait for it.
    expect(asked.length).toBeGreaterThan(0)
    await settle()
    expect(control.celebration.value).toMatchObject({ text: null })
  })

  it('falls on time by itself for a pause set for later, by the server’s clock', async () => {
    const serverNow = Date.now() / 1000 + 3600 // the server's clock is an hour ahead
    liveAnswers({ pause: { id: 'later', text: {}, from: serverNow + 20, until: serverNow + 80 }, now: serverNow + 21 })
    control.applyControl({ upcoming: { id: 'later', text: {}, from: serverNow + 20, until: serverNow + 80 }, now: serverNow })
    expect(control.paused.value).toBe(null)
    expect(control.upcoming.value.id).toBe('later')
    await vi.advanceTimersByTimeAsync(19000)
    expect(control.paused.value).toBe(null)
    await vi.advanceTimersByTimeAsync(1500)
    expect(control.paused.value).toMatchObject({ id: 'later', until: serverNow + 80 })
    expect(control.upcoming.value).toBe(null)
  })

  it('says a pause set for later once, a while before it', () => {
    const now = Date.now() / 1000
    control.applyControl({ upcoming: { id: 'm', text: { en: 'Maintenance' }, from: now + 600, until: now + 1200 }, now })
    control.applyControl({ upcoming: { id: 'm', text: { en: 'Maintenance' }, from: now + 600, until: now + 1200 }, now })
    const said = toasts.filter((x) => x.msg.includes('ownerPause.soonUntil'))
    expect(said).toHaveLength(1)
    expect(said[0].msg).toContain('Maintenance')
  })

  it('does not believe a pause from the server whose end has already come', () => {
    const now = Date.now() / 1000
    control.applyControl({ pause: { id: 'p', text: {}, until: now - 2 }, now })
    expect(control.paused.value).toBe(null)
  })
})

describe('the welcome back', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', memoryStorage())
    control.applyControl({})
    control.dismissCelebration()
  })

  it('is said once per pause that ended, and remembered', async () => {
    liveAnswers({ pause: null })
    control.applyControl({ pause: { id: 'p1', text: {}, until: 2_000_000_000 } })
    control.applyControl({ pause: null })
    await settle()
    expect(control.celebration.value).toMatchObject({ key: 'pause:p1:2000000000', text: null })
    control.dismissCelebration()
    // The same pause seen ending again (a second window, a late answer): not again.
    control.applyControl({ pause: { id: 'p1', text: {}, until: 2_000_000_000 } })
    control.applyControl({ pause: null })
    await settle()
    expect(control.celebration.value).toBe(null)
  })

  it('carries the owner’s words, once per id', async () => {
    liveAnswers({ pause: null, welcome: { id: 'w1', text: { en: 'We are back!' } } })
    control.applyControl({ pause: { id: 'p2', text: {} } })
    control.applyControl({ pause: null, welcome: { id: 'w1', text: { en: 'We are back!' } } })
    await settle()
    expect(control.celebration.value).toMatchObject({ key: 'welcome:w1', text: { en: 'We are back!' } })
    control.dismissCelebration()
    control.applyControl({ pause: null, welcome: { id: 'w1', text: { en: 'We are back!' } } })
    expect(control.celebration.value).toBe(null)
  })

  it('celebrates a pause that ended while Dannify was closed', () => {
    localStorage.setItem('dannify-paused', JSON.stringify({ id: 'p3', since: Date.now() - 60000 }))
    control.applyControl({ pause: null })
    expect(control.celebration.value).toMatchObject({ text: null })
    expect(localStorage.getItem('dannify-paused')).toBe(null)
  })

  it('waits while a pause is still to come: the owner’s words are for after it', () => {
    const now = Date.now() / 1000
    control.applyControl({ upcoming: { id: 'u', text: {}, from: now + 999 }, welcome: { id: 'w2', text: { en: 'Back!' } }, now })
    expect(control.celebration.value).toBe(null)
  })

  it('takes the owner’s words if they come while Dannify’s own welcome is up', () => {
    control.celebrate('pause:x:1')
    expect(control.celebration.value.text).toBe(null)
    control.applyControl({ pause: null, welcome: { id: 'late', text: { en: 'Hello again' } } })
    expect(control.celebration.value).toMatchObject({ key: 'welcome:late', text: { en: 'Hello again' } })
  })

  it('does not raise the gate again for a refusal sent before the pause ended', async () => {
    liveAnswers({ pause: null })
    control.applyControl({ pause: { id: 'p4', text: {} } })
    control.applyControl({ pause: null })
    vi.stubGlobal('fetch', async () => answer(503, { detail: 'paused', pause: { id: 'p4', text: {} } }))
    await createClient().get('/api/library').catch(() => null)
    expect(control.paused.value).toBe(null)
  })
})

describe('asking the server', () => {
  it('asks with refresh for "Check now", and says when it was out of sight', async () => {
    const asked = liveAnswers({ pause: null, now: Date.now() / 1000, heard: Date.now() / 1000 - 5 })
    vi.stubGlobal('document', { visibilityState: 'hidden' })
    await control.askLive()
    expect(asked.at(-1)).toContain('away=1')
    vi.stubGlobal('document', { visibilityState: 'visible' })
    expect(await control.checkNow()).toBe(true)
    expect(asked.at(-1)).toContain('refresh=1')
    expect(asked.at(-1)).not.toContain('away')
    expect(Date.now() - control.heardAt.value).toBeLessThan(6000)
  })

  it('hands every answer on to whoever reads it', async () => {
    liveAnswers({ pause: null, required: { version: '9.9.9' } })
    const got = []
    const stop = control.onLive((data) => got.push(data))
    await control.askLive()
    stop()
    expect(got[0].required.version).toBe('9.9.9')
  })
})

describe('saying a time', () => {
  it('says how long is left, short', () => {
    expect(control.timeLeft(4320)).toMatch(/1.*12/)
    expect(control.timeLeft(245)).toMatch(/4.*5/)
    expect(control.timeLeft(35)).toMatch(/35/)
    expect(control.timeLeft(-5)).toMatch(/0/)
    expect(control.timeLeft(2 * 86400 + 3600)).toMatch(/2.*1/)
  })

  it('says when it ends: today by the time, another day with its day', () => {
    control.applyControl({ now: Date.now() / 1000 })
    const soon = Date.now() / 1000 + 60
    expect(control.backAt(soon)).toContain('ownerPause.backAt')
    const later = Date.now() / 1000 + 3 * 86400
    expect(control.backAt(later)).toContain('ownerPause.backOn')
  })
})

describe('asking on the clock while the live channel is open', () => {
  it('asks calmly while the server can nudge it, at once when nudged, and quickly again without it', async () => {
    const win = new EventTarget()
    const doc = Object.assign(new EventTarget(), { visibilityState: 'visible' })
    vi.stubGlobal('window', win)
    vi.stubGlobal('document', doc)
    const asked = liveAnswers({ pause: null })
    const say = (name, detail) => win.dispatchEvent(new CustomEvent(name, { detail }))

    control.watchLive()
    await settle()
    const first = asked.length
    expect(first).toBe(1)
    await vi.advanceTimersByTimeAsync(5100)
    expect(asked.length).toBe(2) // no channel: every few seconds, as before

    say('dannify:live-channel', { open: true })
    await settle()
    expect(asked.length).toBe(3) // what changed while it was down
    await vi.advanceTimersByTimeAsync(25000)
    expect(asked.length).toBe(3) // calm: the server says when to ask

    say('dannify:live')
    await settle()
    expect(asked.length).toBe(4) // nudged: asked at once
    await vi.advanceTimersByTimeAsync(6000)
    expect(asked.length).toBe(5) // and still on the clock now and then

    // Paused: the quick pace, at once (the paused screen says when the
    // owner's files were last checked).
    control.applyControl({ pause: { id: 'p-calm', text: {} } })
    await settle()
    await vi.advanceTimersByTimeAsync(5100)
    expect(asked.length).toBe(6)
    control.applyControl({ pause: null })
    await settle()
    await vi.advanceTimersByTimeAsync(5100)
    expect(asked.length).toBe(6)

    say('dannify:live-channel', { open: false })
    await settle()
    await vi.advanceTimersByTimeAsync(5100)
    expect(asked.length).toBe(7) // the channel down: every few seconds again
  })
})
