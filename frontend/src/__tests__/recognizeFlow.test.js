// Name that song from the tap to the answer (model/recognize/flow.js), with
// a stand-in microphone, server and phone: when it asks, what it says when it
// cannot, the microphone on only while it listens, and Android's permission.
import { describe, it, expect, beforeEach } from 'vitest'
import { createRecognizer, createPlan, errorKind, ASK_AT } from '/src/model/recognize/flow'
import { addRecent, readRecent, keepable, RECENT_KEY, RECENT_MOST } from '/src/model/recognize/recent'

function memoryStorage() {
  const m = new Map()
  return {
    getItem: (k) => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)),
    removeItem: (k) => m.delete(k),
    m,
  }
}

const flush = async () => {
  for (let i = 0; i < 5; i++) await Promise.resolve()
}

function rig({ answers = [], micState, askAnswer = 'granted', offline = false, captureFails, hush } = {}) {
  const log = []
  const sent = []
  const haptics = []
  const storage = memoryStorage()
  const mic = { on: false, opened: 0, stopped: 0, onSamples: null }
  const deps = {
    storage,
    hush,
    haptic: (k) => haptics.push(k),
    isOffline: () => offline,
    forget: (s) => log.push(['forget', s]),
    capture: async ({ onSamples }) => {
      log.push(['capture'])
      if (captureFails) throw Object.assign(new Error('x'), { kind: captureFails })
      mic.opened += 1
      mic.onSamples = onSamples
      return { stop: () => (mic.stopped += 1) }
    },
    send: ({ session, pcm, ask }) => {
      sent.push({ session, samples: pcm.length, ask })
      if (!ask) return Promise.resolve({ received: true })
      const next = answers.shift()
      if (next instanceof Error) return Promise.reject(next)
      return Promise.resolve(next || { found: false })
    },
    mic: micState
      ? {
          android: true,
          state: async () => micState.value,
          ask: async () => {
            log.push(['android-ask'])
            micState.value = askAnswer
            return askAnswer
          },
          settings: () => log.push(['settings']),
          listening: (on) => {
            mic.on = on
            log.push(['listening', on])
          },
        }
      : {
          android: false,
          listening: (on) => {
            mic.on = on
            log.push(['listening', on])
          },
        },
  }
  const r = createRecognizer(deps)
  // Seconds of a 48 kHz note through the microphone, a tenth at a time.
  async function hear(seconds, amp = 0.2) {
    const chunk = 4800
    for (let n = 0; n < Math.round(seconds * 10); n++) {
      if (!mic.onSamples) return
      const block = new Float32Array(chunk)
      for (let i = 0; i < chunk; i++) block[i] = amp * Math.sin((2 * Math.PI * 440 * (n * chunk + i)) / 48000)
      mic.onSamples(block, 48000)
      await flush()
    }
  }
  return { r, log, sent, haptics, storage, mic, hear }
}

const httpError = (status, detail) => Object.assign(new Error('x'), { response: { status, data: { detail } } })

describe('when to ask', () => {
  it('sends the sound on its way, asks at 4, 8 and 12 seconds, one at a time', () => {
    const plan = createPlan()
    expect(plan.step(1, false)).toBe('')
    expect(plan.step(2, false)).toBe('send')
    expect(plan.step(3, false)).toBe('')
    expect(plan.step(4, true)).toBe('') // a request on its way: wait
    expect(plan.step(4.1, false)).toBe('ask')
    expect(plan.step(6.2, false)).toBe('send')
    expect(plan.step(8, false)).toBe('ask')
    expect(plan.done).toBe(false)
    expect(plan.step(12, false)).toBe('ask')
    expect(plan.done).toBe(true)
    expect(plan.step(20, false)).toBe('')
    expect(ASK_AT).toEqual([4, 8, 12])
  })

  it('tells why a request failed', () => {
    expect(errorKind(httpError(503, 'offline'))).toBe('offline')
    expect(errorKind(httpError(503, 'busy'))).toBe('busy')
    expect(errorKind(httpError(502, 'unavailable'))).toBe('unavailable')
    expect(errorKind(httpError(403, 'switched_off'))).toBe('off')
    expect(errorKind(httpError(503, 'paused'))).toBe('off')
    expect(errorKind(httpError(400, 'too_short'))).toBe('failed')
    expect(errorKind(new Error('Network Error'))).toBe('failed')
    expect(errorKind(Object.assign(new Error('c'), { name: 'CanceledError' }))).toBe('cancelled')
  })
})

describe('listening', () => {
  it('found at the first ask: the microphone goes off and the song is kept', async () => {
    const song = { found: true, title: 'Blinding Lights', artist: 'The Weeknd', cover: 'https://x/y.jpg', match: { video_id: 'v1' } }
    const { r, sent, haptics, mic, hear, log, storage } = rig({ answers: [song] })
    await r.start()
    expect(r.phase.value).toBe('listening')
    expect(mic.on).toBe(true)
    // Said before the microphone was opened.
    expect(log.slice(0, 2)).toEqual([['listening', true], ['capture']])
    await hear(5)
    expect(r.phase.value).toBe('found')
    expect(r.result.value.title).toBe('Blinding Lights')
    expect(mic.stopped).toBe(1)
    expect(mic.on).toBe(false)
    expect(haptics).toEqual(['tap', 'confirm'])
    // On its way at 2 s, asked at 4 s with all of it.
    expect(sent.map((s) => s.ask)).toEqual([false, true])
    expect(sent[1].samples).toBeGreaterThanOrEqual(4 * 16000)
    expect(sent[1].samples).toBeLessThan(4.2 * 16000)
    expect(new Set(sent.map((s) => s.session)).size).toBe(1)
    expect(r.recent.value[0].title).toBe('Blinding Lights')
    expect(JSON.parse(storage.getItem(RECENT_KEY))[0].match).toEqual({ video_id: 'v1' })
  })

  it('asks again with more, then says it could not find it', async () => {
    const { r, sent, mic, hear, haptics, log } = rig({ answers: [{ found: false }, { found: false }, { found: false }] })
    await r.start()
    await hear(14)
    expect(r.phase.value).toBe('notfound')
    const asks = sent.filter((s) => s.ask)
    expect(asks.length).toBe(3)
    expect(asks[2].samples).toBeGreaterThanOrEqual(12 * 16000)
    expect(mic.stopped).toBe(1)
    expect(mic.on).toBe(false)
    expect(haptics.at(-1)).toBe('reject')
    expect(log.some(([k]) => k === 'forget')).toBe(true)
  })

  it('found at the second ask', async () => {
    const { r, sent, hear } = rig({ answers: [{ found: false }, { found: true, title: 'X', artist: 'Y' }] })
    await r.start()
    await hear(10)
    expect(r.phase.value).toBe('found')
    expect(sent.filter((s) => s.ask).length).toBe(2)
  })

  it('nothing heard at all is said plainly', async () => {
    const { r, hear } = rig({ answers: [{ found: false }, { found: false }, { found: false }] })
    await r.start()
    await hear(13, 0.0005)
    expect(r.phase.value).toBe('error')
    expect(r.error.value).toBe('quiet')
  })

  it('no internet: says so, and stops listening', async () => {
    const { r, hear, mic } = rig({ answers: [httpError(503, 'offline')] })
    await r.start()
    await hear(5)
    expect(r.phase.value).toBe('error')
    expect(r.error.value).toBe('offline')
    expect(mic.stopped).toBe(1)
  })

  it('offline before it starts: the microphone is never opened', async () => {
    const { r, log } = rig({ offline: true })
    await r.start()
    expect(r.error.value).toBe('offline')
    expect(log.some(([k]) => k === 'capture')).toBe(false)
  })

  it('the lookup down, or the owner switching it off', async () => {
    for (const [err, kind] of [[httpError(502, 'unavailable'), 'unavailable'], [httpError(403, 'switched_off'), 'off']]) {
      const { r, hear } = rig({ answers: [err] })
      await r.start()
      await hear(5)
      expect(r.error.value).toBe(kind)
    }
  })

  it('a microphone that cannot be opened', async () => {
    for (const kind of ['denied', 'nomic', 'micbusy', 'unsupported']) {
      const { r, mic } = rig({ captureFails: kind })
      await r.start()
      expect(r.phase.value).toBe('error')
      expect(r.error.value).toBe(kind)
      expect(mic.on).toBe(false)
    }
  })

  it('put away while listening: the microphone goes off at once', async () => {
    const { r, hear, mic, log } = rig()
    await r.start()
    await hear(3)
    r.hidden()
    expect(r.phase.value).toBe('idle')
    expect(mic.stopped).toBe(1)
    expect(mic.on).toBe(false)
    expect(log.some(([k]) => k === 'forget')).toBe(true)
    // A late answer changes nothing.
    await hear(3)
    expect(r.phase.value).toBe('idle')
  })
})

describe('Android’s permission', () => {
  it('asked in plain words first, then Android’s own question, then listening', async () => {
    const micState = { value: 'ask' }
    const { r, log, mic } = rig({ micState })
    await r.start()
    expect(r.phase.value).toBe('permission')
    expect(r.permission.value).toBe('ask')
    expect(mic.opened).toBe(0)
    await r.allow()
    expect(log.some(([k]) => k === 'android-ask')).toBe(true)
    expect(r.phase.value).toBe('listening')
    expect(mic.opened).toBe(1)
  })

  it('said no: asked again; said no for good: to Settings, and listening when back', async () => {
    const micState = { value: 'ask' }
    const { r, log } = rig({ micState, askAnswer: 'denied' })
    await r.start()
    await r.allow()
    expect(r.phase.value).toBe('permission')
    expect(r.permission.value).toBe('denied')

    const blocked = { value: 'blocked' }
    const two = rig({ micState: blocked })
    await two.r.start()
    expect(two.r.permission.value).toBe('blocked')
    two.r.openSettings()
    expect(two.log.some(([k]) => k === 'settings')).toBe(true)
    blocked.value = 'granted'
    await two.r.resumed()
    expect(two.r.phase.value).toBe('listening')
    expect(log.some(([k]) => k === 'capture')).toBe(false)
  })

  it('allowed already: straight to listening; no microphone at all: says so', async () => {
    const yes = rig({ micState: { value: 'granted' } })
    await yes.r.start()
    expect(yes.r.phase.value).toBe('listening')
    const none = rig({ micState: { value: 'none' } })
    await none.r.start()
    expect(none.r.error.value).toBe('nomic')
  })
})

describe('the songs named lately', () => {
  let storage
  beforeEach(() => (storage = memoryStorage()))

  it('newest first, once each, a dozen at most', () => {
    let list = []
    for (let i = 0; i < 15; i++) list = addRecent(list, { title: `S${i}`, artist: 'A' }, storage)
    list = addRecent(list, { title: 's3', artist: 'a' }, storage)
    expect(list.length).toBe(RECENT_MOST)
    expect(list[0].title).toBe('s3')
    expect(list.filter((x) => x.title.toLowerCase() === 's3').length).toBe(1)
    expect(readRecent(storage).map((x) => x.title)).toEqual(list.map((x) => x.title))
  })

  it('keeps only what it shows, and survives a broken store', () => {
    expect(keepable({ title: '' })).toBe(null)
    expect(keepable({ title: 'T', cover: 'http://x/y.jpg' }).cover).toBe('')
    expect(keepable({ title: 'T', match: { nothing: 1 } }).match).toBe(null)
    storage.setItem(RECENT_KEY, '{not json')
    expect(readRecent(storage)).toEqual([])
  })
})

describe('Dannify’s own music while it listens', () => {
  function player(playing) {
    const log = []
    return {
      log,
      hush: {
        quiet: () => {
          log.push('quiet')
          return playing ? { key: 'song' } : null
        },
        back: (note) => log.push(['back', note.key]),
      },
    }
  }

  it('is paused once while listening, through every try, and plays on when the sheet is done', async () => {
    const p = player(true)
    const { r, hear } = rig({ hush: p.hush })
    await r.start()
    expect(p.log).toEqual(['quiet'])
    await hear(13)
    expect(r.phase.value).toBe('notfound')
    // Try again: still the same pause, not a second one.
    await r.start()
    await hear(2)
    expect(p.log).toEqual(['quiet'])
    r.stop()
    r.release()
    expect(p.log).toEqual(['quiet', ['back', 'song']])
    // Let go once only.
    r.release()
    expect(p.log.length).toBe(2)
  })

  it('stays paused when the named song is played instead', async () => {
    const p = player(true)
    const { r, hear } = rig({ hush: p.hush, answers: [{ found: true, title: 'T', artist: 'A' }] })
    await r.start()
    await hear(4.5)
    expect(r.phase.value).toBe('found')
    r.release(false)
    r.release()
    expect(p.log).toEqual(['quiet'])
  })

  it('touches nothing when nothing of Dannify’s was playing', async () => {
    const p = player(false)
    const { r } = rig({ hush: p.hush })
    await r.start()
    r.stop()
    r.release()
    expect(p.log).toEqual(['quiet'])
  })

  it('never pauses before the microphone is allowed', async () => {
    const p = player(true)
    const { r } = rig({ hush: p.hush, micState: { value: 'ask' } })
    await r.start()
    expect(r.phase.value).toBe('permission')
    expect(p.log).toEqual([])
  })
})
