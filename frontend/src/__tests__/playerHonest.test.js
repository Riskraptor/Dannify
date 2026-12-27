import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// What the player says has to be what is happening: not "playing" while a song
// is loading, has failed, or is paused. And a failure says why, mends what it
// can, and plays the saved copy when there is one. The real player model runs
// against a fake <audio>, the way player.test.js drives it.

const net = vi.hoisted(() => ({ online: true, resume: [], saved: {}, check: null, toasts: [] }))

const api = vi.hoisted(() => ({
  downloadFileURL: (f) => `/downloads/${f}`,
  coverFileURL: (f) => `/cover/${f}`,
  streamURL: (id) => `/api/stream?id=${id}`,
  streamURLFromLink: (u) => `/api/stream?url=${u}`,
  getLyrics: () => Promise.resolve({ data: null }),
  getLyricVersions: () => Promise.resolve({ data: [] }),
  getStreamInfo: () => Promise.resolve({ data: {} }),
  getRadio: () => Promise.resolve({ data: [] }),
  resolveStream: () => Promise.resolve({ data: {} }),
  saveLyricsOffset: () => Promise.resolve(),
  streamCheck: (id) => Promise.resolve({ data: net.check ? net.check(id) : { ok: true } }),
  download: () => {},
}))

vi.mock('/src/model/api', () => ({ default: api }))
vi.mock('/src/model/libraryIndex', () => ({
  useLibraryIndex: () => ({ load: () => {}, localFileFor: (song) => net.saved[song.video_id] || '' }),
}))
vi.mock('/src/model/ui', async () => {
  const { ref } = await import('vue')
  return { useUi: () => ({ autoOpenLyrics: ref(false), panel: ref(null), panelFloating: ref(false), openPanel: () => {} }) }
})
vi.mock('/src/model/recent', () => ({ rememberPlayed: () => {} }))
vi.mock('/src/model/connectivity', () => ({
  reportNetworkFailure: () => Promise.resolve(net.online),
  useConnectivity: () => ({}),
  whenOnline: (fn) => net.resume.push(fn),
}))
vi.mock('/src/model/toast', () => ({ toast: (text) => net.toasts.push(text) }))
vi.mock('/src/model/repair', () => ({ repairFiles: () => {} }))
vi.mock('/src/i18n', () => ({ t: (k) => k }))

class FakeAudio {
  constructor() {
    this.listeners = {}
    this.paused = true
    this.src = ''
    this.currentTime = 0
    this.duration = NaN
    this.volume = 1
    this.muted = false
    this.playbackRate = 1
    this.preload = ''
    this.readyState = 0
    this.seeking = false
    this.ended = false
    this.error = null
    FakeAudio.last = this
  }
  addEventListener(type, fn) {
    ;(this.listeners[type] ||= []).push(fn)
  }
  removeEventListener(type, fn) {
    this.listeners[type] = (this.listeners[type] || []).filter((f) => f !== fn)
  }
  emit(type) {
    for (const fn of [...(this.listeners[type] || [])]) fn()
  }
  play() {
    if (this.paused) {
      this.paused = false
      this.emit('play')
    }
    return Promise.resolve()
  }
  pause() {
    if (!this.paused) {
      this.paused = true
      this.emit('pause')
    }
  }
  load() {}
  removeAttribute(name) {
    if (name === 'src') this.src = ''
  }
}

const store = new Map()
globalThis.Audio = FakeAudio
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
}
globalThis.window = {
  addEventListener: () => {},
  removeEventListener: () => {},
  location: { href: 'http://localhost/' },
}

const vid = (i) => `vid${String(i).padStart(8, '0')}`
const track = (i) => ({
  type: 'stream',
  url: `/api/stream?id=${vid(i)}`,
  video_id: vid(i),
  song_id: vid(i),
  title: `Song ${i}`,
  artist: 'Artist',
  duration: 200,
})

const settle = async () => {
  for (let n = 0; n < 8; n++) await Promise.resolve()
}

let P
let el

async function start(count = 3) {
  P.playlist.value = Array.from({ length: count }, (_, i) => track(i))
  P.playAt(0)
  await settle()
  el = FakeAudio.last
  return el
}

beforeEach(async () => {
  vi.resetModules()
  vi.useFakeTimers()
  net.online = true
  net.resume = []
  net.saved = {}
  net.check = null
  net.toasts = []
  const mod = await import('/src/model/player.js')
  P = mod.usePlayer()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('what the player says', () => {
  it('is not playing while the song is still loading', async () => {
    await start()
    expect(P.isPlaying.value).toBe(true) // what Pause acts on
    expect(P.isBuffering.value).toBe(true)
    expect(P.isSounding.value).toBe(false)
    el.readyState = 4
    el.emit('canplay')
    expect(P.isSounding.value).toBe(false) // ready is not started
    el.emit('playing')
    expect(P.isSounding.value).toBe(true)
  })

  it('is not playing or loading once paused', async () => {
    await start()
    P.pause()
    expect(P.isPlaying.value).toBe(false)
    expect(P.isBuffering.value).toBe(false)
    expect(P.isSounding.value).toBe(false)
  })

  it('says loading when the song stops moving, even if the element does not', async () => {
    await start()
    el.readyState = 4
    el.emit('playing')
    el.currentTime = 10
    vi.advanceTimersByTime(1000)
    expect(P.isSounding.value).toBe(true)
    vi.advanceTimersByTime(4000) // the clock has not moved
    expect(P.isBuffering.value).toBe(true)
    expect(P.isSounding.value).toBe(false)
    el.currentTime = 11
    vi.advanceTimersByTime(1000)
    expect(P.isSounding.value).toBe(true)
  })

  it('treats a song stuck for long enough as failed, and tries again', async () => {
    await start()
    el.emit('playing')
    const before = P.currentIndex.value
    el.currentTime = 5
    vi.advanceTimersByTime(1000)
    vi.advanceTimersByTime(31000)
    await settle()
    // Being looked into, and it cannot pick up by itself in the meantime.
    expect(P.playState.value).toBe('buffering')
    expect(el.paused).toBe(true)
    expect(P.currentIndex.value).toBe(before)
    await vi.advanceTimersByTimeAsync(2000)
    // A fresh start of the same song, from where it stopped.
    expect(P.playState.value).toBe('buffering')
    expect(FakeAudio.last.paused).toBe(false)
    expect(FakeAudio.last.currentTime).toBe(5)
    expect(P.currentTrack.value.title).toBe('Song 0')
  })

  it('has one word for all of it', async () => {
    await start()
    expect(P.playState.value).toBe('buffering')
    el.readyState = 4
    el.emit('playing')
    expect(P.playState.value).toBe('playing')
    P.pause()
    expect(P.playState.value).toBe('paused')
    P.play()
    expect(P.playState.value).toBe('playing')
    el.emit('waiting')
    expect(P.playState.value).toBe('buffering')
    P.toggle() // the button, while it waits: it pauses
    expect(P.playState.value).toBe('paused')
  })

  it('never says paused on the way from one song to the next', async () => {
    const { watch } = await import('vue')
    await start()
    el.emit('playing')
    const said = []
    const stop = watch(P.playState, (now) => said.push(now))
    // By hand.
    P.next()
    await settle()
    FakeAudio.last.emit('playing')
    await settle()
    // And by itself: the end of a song pauses it first, as the real one does.
    const now = FakeAudio.last
    now.ended = true
    now.paused = true
    now.emit('pause')
    await settle()
    now.emit('ended')
    await settle()
    stop()
    expect(said).not.toContain('paused')
    expect(P.currentIndex.value).toBe(2)
  })

  it('ending with nothing after it is paused', async () => {
    P.playlist.value = [track(0)]
    P.setRepeat && P.setRepeat('off')
    P.playAt(0)
    await settle()
    el = FakeAudio.last
    el.emit('playing')
    api.getRadio = () => Promise.resolve({ data: [] })
    el.ended = true
    el.paused = true
    el.emit('pause')
    el.emit('ended')
    await vi.advanceTimersByTimeAsync(10)
    expect(P.playState.value).toBe('paused')
  })

  it('a browser refusing to play leaves nothing going round', async () => {
    await start()
    P.pause()
    const refused = Object.assign(new Error('no'), { name: 'NotAllowedError' })
    el.play = () => Promise.reject(refused)
    P.play()
    expect(P.playState.value).not.toBe('paused')
    await settle()
    expect(P.playState.value).toBe('paused')
  })
})

describe('starting a song again', () => {
  // What the element is asked, in order, with where it was when asked to play.
  function record() {
    const made = FakeAudio.prototype.play
    const played = []
    FakeAudio.prototype.play = function play() {
      played.push(this.currentTime)
      return made.call(this)
    }
    return { played, stop: () => (FakeAudio.prototype.play = made) }
  }

  it('starts where it stopped, with nothing of anywhere else first', async () => {
    await start()
    el.emit('playing')
    P.currentTime.value = 83.5
    const seen = record()
    el.emit('error')
    await settle()
    await vi.advanceTimersByTimeAsync(2000)
    seen.stop()
    expect(seen.played).toEqual([83.5])
    // And the bar never went back to the top.
    expect(P.currentTime.value).toBe(83.5)
  })

  it('a second failure before it got going still knows where it was', async () => {
    await start()
    el.emit('playing')
    P.currentTime.value = 83.5
    el.emit('error')
    await settle()
    await vi.advanceTimersByTimeAsync(2000)
    FakeAudio.last.emit('error')
    await settle()
    await vi.advanceTimersByTimeAsync(4000)
    expect(FakeAudio.last.currentTime).toBe(83.5)
  })

  it('offline: from where it stopped, when the connection is back', async () => {
    await start()
    el.emit('playing')
    P.currentTime.value = 120
    net.online = false
    const seen = record()
    el.emit('error')
    await settle()
    net.resume[0]()
    await settle()
    seen.stop()
    expect(seen.played).toEqual([120])
  })

  it('keeps the lyrics on screen', async () => {
    await start()
    el.emit('playing')
    P.lyricsLines.value = [{ time: 1, text: 'a line' }]
    el.emit('error')
    await settle()
    await vi.advanceTimersByTimeAsync(2000)
    expect(P.lyricsLines.value.length).toBe(1)
  })
})

describe('when a stream fails', () => {
  it('does not say playing while it is being looked into', async () => {
    await start()
    el.emit('playing')
    el.emit('error')
    expect(P.playState.value).toBe('buffering')
    expect(P.isSounding.value).toBe(false)
  })

  it('plays the saved copy at once and says so', async () => {
    await start()
    net.saved[vid(0)] = 'Artist - Song 0.m4a'
    P.currentTime.value = 42
    el.emit('error')
    await settle()
    const now = P.currentTrack.value
    expect(now.type).toBe('local')
    expect(now.file).toBe('Artist - Song 0.m4a')
    expect(now.url).toBe('/downloads/Artist - Song 0.m4a')
    expect(net.toasts).toEqual(['player.savedCopyPlaying'])
    // No waiting on the network for it.
    expect(net.resume).toEqual([])
    expect(FakeAudio.last.currentTime).toBe(42) // from where it was, at once
  })

  it('offline: nothing skipped, and it carries on by itself', async () => {
    await start()
    net.online = false
    el.emit('error')
    await settle()
    expect(P.playState.value).toBe('buffering')
    expect(P.currentIndex.value).toBe(0)
    expect(net.resume.length).toBe(1)
    net.resume[0]()
    await settle()
    expect(P.isPlaying.value).toBe(true)
    expect(FakeAudio.last.paused).toBe(false)
    expect(P.currentIndex.value).toBe(0)
  })

  it('offline for a long time: nothing goes on going round, and it still carries on by itself', async () => {
    const { WAITS_FOR } = await import('/src/model/player/recovery')
    await start()
    net.online = false
    el.emit('error')
    await settle()
    vi.advanceTimersByTime(WAITS_FOR - 1000)
    expect(P.playState.value).toBe('buffering')
    vi.advanceTimersByTime(2000)
    expect(P.playState.value).toBe('paused')
    net.resume[0]()
    await settle()
    expect(P.playState.value).toBe('buffering')
    expect(FakeAudio.last.paused).toBe(false)
  })

  it('offline for a very long time: it no longer starts by itself, and Play still brings it back', async () => {
    const { RESUMES_WITHIN } = await import('/src/model/player/recovery')
    await start()
    el.emit('playing')
    P.currentTime.value = 30
    net.online = false
    el.emit('error')
    await settle()
    vi.advanceTimersByTime(RESUMES_WITHIN + 1000)
    net.resume[0]()
    await settle()
    expect(P.playState.value).toBe('paused')
    expect(FakeAudio.last.paused).toBe(true)
    P.play()
    await vi.advanceTimersByTimeAsync(800)
    expect(FakeAudio.last.paused).toBe(false)
    expect(FakeAudio.last.currentTime).toBe(30)
  })

  it('offline: Pause is the listener\'s last word, and the connection coming back does not undo it', async () => {
    await start()
    net.online = false
    el.emit('error')
    await settle()
    P.pause()
    expect(P.playState.value).toBe('paused')
    net.resume[0]()
    await settle()
    expect(P.playState.value).toBe('paused')
    expect(FakeAudio.last.paused).toBe(true)
  })

  it('offline: Play tries again now, from where it stopped', async () => {
    await start()
    el.emit('playing')
    P.currentTime.value = 30
    net.online = false
    el.emit('error')
    await settle()
    vi.advanceTimersByTime(3 * 60 * 1000)
    expect(P.playState.value).toBe('paused')
    P.play()
    expect(P.playState.value).toBe('buffering')
    await vi.advanceTimersByTimeAsync(800)
    expect(FakeAudio.last.paused).toBe(false)
    expect(FakeAudio.last.currentTime).toBe(30)
  })

  it('paused while it is being looked into: not started again behind the listener', async () => {
    await start()
    el.emit('error')
    await settle()
    P.pause()
    await vi.advanceTimersByTimeAsync(5000)
    expect(P.playState.value).toBe('paused')
    expect(FakeAudio.last.paused).toBe(true)
    expect(net.toasts).toEqual([])
  })

  it('tries again by itself, quietly, when the backend finds nothing wrong', async () => {
    await start()
    el.emit('error')
    await settle()
    expect(net.toasts).toEqual([])
    expect(P.isBuffering.value).toBe(true)
    await vi.advanceTimersByTimeAsync(1000)
    expect(P.isPlaying.value).toBe(true)
    expect(P.currentIndex.value).toBe(0)
    expect(net.toasts).toEqual([])
  })

  it('backs off between tries, unevenly', async () => {
    const { retryDelay } = await import('/src/model/player/recovery')
    expect(retryDelay(1, () => 0)).toBeLessThan(retryDelay(2, () => 0))
    expect(retryDelay(1, () => 0)).toBeLessThan(retryDelay(1, () => 1))
    expect(retryDelay(9, () => 1)).toBeLessThanOrEqual(4000)
  })

  const words = [
    ['dns', 'player.whyDns'],
    ['timeout', 'player.whyTimeout'],
    ['refused', 'player.whyRefused'],
  ]
  for (const [reason, said] of words) {
    it(`${reason}: tried a few times, then said plainly and moved on`, async () => {
      await start()
      net.check = () => ({ ok: false, reason })
      for (let n = 0; n < 2; n++) {
        FakeAudio.last.emit('error')
        await settle()
        expect(net.toasts).toEqual([])
        await vi.advanceTimersByTimeAsync(4000)
      }
      FakeAudio.last.emit('error')
      await settle()
      expect(net.toasts).toEqual([said])
      expect(P.currentIndex.value).toBe(1)
    })
  }

  it('a song that is gone is said at once, with no retries, and moved on from', async () => {
    await start()
    net.check = () => ({ ok: false, reason: 'unavailable' })
    el.emit('error')
    await settle()
    expect(net.toasts).toEqual(['player.whyUnavailable'])
    expect(P.currentIndex.value).toBe(1)
  })

  it('a song that arrives but cannot be read is told apart', async () => {
    await start()
    el.error = { code: 3 }
    el.emit('error')
    await settle()
    await vi.advanceTimersByTimeAsync(2000)
    const again = FakeAudio.last
    again.error = { code: 3 }
    again.emit('error')
    await settle()
    expect(net.toasts).toEqual(['player.whyUndecodable'])
    expect(P.currentIndex.value).toBe(1)
  })

  it('the backend finding no way out at all waits for the connection', async () => {
    await start()
    net.check = () => ({ ok: false, reason: 'offline' })
    el.emit('error')
    await settle()
    expect(net.toasts).toEqual(['net.offline'])
    expect(P.currentIndex.value).toBe(0)
    expect(net.resume.length).toBe(1)
  })

  it('stops after several in a row rather than walk the whole queue', async () => {
    net.check = () => ({ ok: false, reason: 'unavailable' })
    await start(6)
    for (let n = 0; n < 3; n++) {
      FakeAudio.last.emit('error')
      await settle()
    }
    expect(net.toasts.at(-1)).toBe('player.manyStreamsFailed')
    expect(P.currentIndex.value).toBe(2)
    expect(P.isPlaying.value).toBe(false)
  })

  it('moving to another song drops what was being looked into', async () => {
    await start()
    let answer
    api.streamCheck = () => new Promise((r) => (answer = r))
    el.emit('error')
    await settle()
    P.playAt(1)
    answer({ data: { ok: false, reason: 'unavailable' } })
    await settle()
    expect(net.toasts).toEqual([])
    expect(P.currentIndex.value).toBe(1)
    api.streamCheck = (id) => Promise.resolve({ data: net.check ? net.check(id) : { ok: true } })
  })
})
