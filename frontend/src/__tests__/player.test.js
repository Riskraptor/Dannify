import { describe, expect, it, beforeEach, vi } from 'vitest'

// These tests drive the real player model (src/model/player.js) with the
// browser pieces it touches replaced by small fakes: an <audio> element that
// records what it was told, a window that collects listeners, and in-memory
// storage. Every test gets a fresh copy of the module, so queue and shuffle
// state never leak from one test into the next.

const api = vi.hoisted(() => ({
  downloadFileURL: (f) => `/downloads/${f}`,
  coverFileURL: (f) => `/cover/${f}`,
  streamURL: (id) => `/api/stream?id=${id}`,
  streamURLFromLink: (u) => `/api/stream?url=${u}`,
  getLyrics: null,
  getLyricVersions: null,
  getStreamInfo: null,
  getRadio: null,
  resolveStream: null,
  saveLyricsOffset: null,
  download: null,
}))

vi.mock('/src/model/api', () => ({ default: api }))
vi.mock('/src/model/libraryIndex', () => ({
  useLibraryIndex: () => ({ load: () => {}, localFileFor: () => null }),
}))
vi.mock('/src/model/ui', async () => {
  const { ref } = await import('vue')
  return {
    useUi: () => ({
      autoOpenLyrics: ref(false),
      panel: ref(null),
      panelFloating: ref(false),
      openPanel: () => {},
    }),
  }
})
vi.mock('/src/model/recent', () => ({ rememberPlayed: () => {} }))
vi.mock('/src/model/connectivity', () => ({
  reportNetworkFailure: () => Promise.resolve(true),
  useConnectivity: () => ({}),
  whenOnline: () => {},
}))
vi.mock('/src/model/toast', () => ({ toast: () => {} }))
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
    this.playCalls = 0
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
    this.playCalls += 1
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
}

const store = new Map()
const winListeners = {}
globalThis.Audio = FakeAudio
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
}
globalThis.window = {
  addEventListener: (type, fn) => (winListeners[type] ||= []).push(fn),
  removeEventListener: () => {},
  location: { href: 'http://localhost/' },
}

// A seeded Math.random, so a shuffle is the same on every run.
function seeded(seed) {
  let s = seed >>> 0
  return () => {
    s = (s + 0x6d2b79f5) >>> 0
    let t = s
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const vid = (i) => `vid${String(i).padStart(8, '0')}` // 11 chars, like a YouTube id
const track = (i) => ({
  type: 'stream',
  url: `/api/stream?id=${vid(i)}`,
  video_id: vid(i),
  song_id: vid(i),
  title: `Song ${i}`,
  artist: 'Artist',
  duration: 200,
})
const tracks = (n) => Array.from({ length: n }, (_, i) => track(i))
const flush = () => new Promise((r) => setTimeout(r, 0))

let P
let audio
const titleAt = (i) => P.playlist.value[i] && P.playlist.value[i].title
const currentTitle = () => P.currentTrack.value && P.currentTrack.value.title

// A fresh copy of the player module, with Math.random seeded so that two
// copies given the same steps deal the same shuffle. That is how a test can
// know the order a queue edit must leave alone: play it out on a copy that
// was not edited.
async function freshPlayer() {
  Math.random.mockImplementation(seeded(12345))
  store.clear()
  vi.resetModules()
  const mod = await import('/src/model/player.js')
  return mod.usePlayer()
}

beforeEach(async () => {
  vi.restoreAllMocks()
  vi.spyOn(Math, 'random')
  for (const k of Object.keys(winListeners)) delete winListeners[k]
  api.getLyrics = vi.fn(() => Promise.resolve({ data: {} }))
  api.getLyricVersions = vi.fn(() => Promise.resolve({ data: { versions: [] } }))
  api.getStreamInfo = vi.fn(() => Promise.resolve({ data: {} }))
  api.getRadio = vi.fn(() => Promise.resolve({ data: { songs: [] } }))
  api.resolveStream = vi.fn(() => Promise.reject(new Error('offline')))
  api.saveLyricsOffset = vi.fn(() => Promise.resolve())
  api.download = vi.fn(() => Promise.resolve())
  P = await freshPlayer()
})

function start(n, { shuffle = false, repeat = 'off', at = 0 } = {}) {
  P.setRepeat(repeat)
  P.setShuffle(shuffle)
  P.setPlaylist(tracks(n), { startIndex: at })
  audio = FakeAudio.last
}

// Press Next *n* times and say what played.
function playThrough(n) {
  const out = []
  for (let k = 0; k < n; k++) {
    P.next()
    out.push(currentTitle())
  }
  return out
}

describe('shuffle respects repeat (item 2)', () => {
  it('with repeat off the shuffled queue ends after every track has played once', () => {
    start(6, { shuffle: true, at: 2 })
    const played = [currentTitle()]
    for (let k = 0; k < 5; k++) {
      P.next()
      played.push(currentTitle())
    }
    expect([...played].sort()).toEqual(tracks(6).map((t) => t.title).sort())
    const last = currentTitle()
    const calls = audio.playCalls
    P.next()
    expect(currentTitle()).toBe(last)
    expect(audio.playCalls).toBe(calls)
  })

  it('autoplay radio starts at the end of a shuffled queue, as it does in order', async () => {
    start(4, { shuffle: true, at: 0 })
    for (let k = 0; k < 3; k++) P.next()
    const lastId = P.currentTrack.value.video_id
    api.getRadio = vi.fn(() =>
      Promise.resolve({ data: { songs: [{ song_id: vid(90), name: 'Radio 90', artists: ['R'] }] } })
    )
    P.next()
    expect(api.getRadio).toHaveBeenCalledWith(lastId)
    await flush()
    expect(currentTitle()).toBe('Radio 90')
  })

  it('Previous on the first shuffled track with repeat off does not wrap to the end', () => {
    start(5, { shuffle: true, at: 1 })
    P.prev()
    expect(currentTitle()).toBe('Song 1')
  })

  it('with repeat all the shuffled queue still goes around', () => {
    start(4, { shuffle: true, repeat: 'all', at: 0 })
    const first = currentTitle()
    for (let k = 0; k < 4; k++) P.next()
    expect(currentTitle()).toBe(first)
  })
})

describe('autoplay without a connection (4.11)', () => {
  async function libraryOf(rows) {
    const { useLibrary } = await import('/src/model/library')
    useLibrary().tracks.value = rows
  }

  it('carries on from the library, same artist first, when the mix cannot be had', async () => {
    await libraryOf([
      { file: 'other.mp3', title: 'Other', artist: 'Someone', album: 'Y', added: 2 },
      { file: 'same.mp3', title: 'Same Artist', artist: 'Artist', album: 'X', added: 1 },
    ])
    start(2, { at: 1 })
    api.getRadio = vi.fn(() => Promise.reject(new Error('offline')))
    P.next()
    await flush()
    await flush()
    expect(currentTitle()).toBe('Same Artist')
    expect(P.currentTrack.value.type).toBe('local')
    expect(P.currentTrack.value.url).toBe('/downloads/same.mp3')
    expect(P.playlist.value.map((t) => t.title)).toEqual(['Song 0', 'Song 1', 'Same Artist', 'Other'])
  })

  it('still stops at the end when there is nothing new in the library either', async () => {
    await libraryOf([])
    start(2, { at: 1 })
    api.getRadio = vi.fn(() => Promise.reject(new Error('offline')))
    P.next()
    await flush()
    await flush()
    expect(currentTitle()).toBe('Song 1')
    expect(P.playlist.value).toHaveLength(2)
  })

  it('stays put when autoplay is off', async () => {
    await libraryOf([{ file: 'same.mp3', title: 'Same Artist', artist: 'Artist', added: 1 }])
    P.setAutoplayRadio(false)
    start(2, { at: 1 })
    P.next()
    await flush()
    expect(api.getRadio).not.toHaveBeenCalled()
    expect(P.playlist.value).toHaveLength(2)
  })
})

describe('Up next and Clear follow the play order (item 3)', () => {
  it('Up next lists exactly what next() goes on to play under shuffle', () => {
    start(8, { shuffle: true, at: 3 })
    P.next()
    P.next()
    const shown = P.upcoming.value.map(titleAt)
    expect(shown).toHaveLength(5)
    expect(playThrough(shown.length)).toEqual(shown)
  })

  it('Up next follows queue edits under shuffle', () => {
    start(6, { shuffle: true, at: 1 })
    const before = P.upcoming.value.map(titleAt)
    P.enqueue([track(80)], { next: true })
    P.enqueue([track(81)])
    P.removeFromQueue(P.upcoming.value[3])
    const shown = P.upcoming.value.map(titleAt)
    expect(shown).toEqual(['Song 80', ...before.filter((_, i) => i !== 2), 'Song 81'])
    expect(playThrough(shown.length)).toEqual(shown)
  })

  it('Up next is the rest of the list when shuffle is off', () => {
    start(5, { at: 1 })
    expect(P.upcoming.value.map(titleAt)).toEqual(['Song 2', 'Song 3', 'Song 4'])
  })

  it('clearUpcoming under shuffle removes what would play next and keeps what played', () => {
    start(8, { shuffle: true, at: 5 })
    const played = [currentTitle()]
    P.next()
    played.push(currentTitle())
    P.next()
    played.push(currentTitle())
    const now = currentTitle()
    P.clearUpcoming()
    expect(currentTitle()).toBe(now)
    expect(P.playlist.value.map((t) => t.title).sort()).toEqual([...played].sort())
    const calls = audio.playCalls
    P.next()
    expect(currentTitle()).toBe(now)
    expect(audio.playCalls).toBe(calls)
  })
})

describe('dragging a song in Up next (4.3)', () => {
  it('moves it in the list when shuffle is off, and that is the order played', () => {
    start(6, { at: 1 })
    // Up next: 2 3 4 5. Song 2 dragged to the end, then Song 5 to the top.
    P.moveUpcoming(0, 3)
    expect(P.upcoming.value.map(titleAt)).toEqual(['Song 3', 'Song 4', 'Song 5', 'Song 2'])
    P.moveUpcoming(2, 0)
    const shown = P.upcoming.value.map(titleAt)
    expect(shown).toEqual(['Song 5', 'Song 3', 'Song 4', 'Song 2'])
    expect(currentTitle()).toBe('Song 1')
    expect(playThrough(shown.length)).toEqual(shown)
  })

  it('moves it in the play order under shuffle, leaving the list alone', () => {
    start(7, { shuffle: true, at: 2 })
    const listed = P.playlist.value.map((t) => t.title)
    const before = P.upcoming.value.map(titleAt)
    P.moveUpcoming(0, before.length - 1)
    const shown = P.upcoming.value.map(titleAt)
    expect(shown).toEqual([...before.slice(1), before[0]])
    expect(P.playlist.value.map((t) => t.title)).toEqual(listed)
    expect(playThrough(shown.length)).toEqual(shown)
  })

  it('ignores a drop where it started, or out of range', () => {
    start(4, { at: 0 })
    const before = P.upcoming.value.map(titleAt)
    P.moveUpcoming(1, 1)
    P.moveUpcoming(0, 9)
    P.moveUpcoming(-1, 0)
    expect(P.upcoming.value.map(titleAt)).toEqual(before)
  })
})

describe('queue edits keep the shuffle order (item 4)', () => {
  it('"Play next" under shuffle is actually next', () => {
    start(8, { shuffle: true, at: 0 })
    P.next()
    P.enqueue([track(50)], { next: true })
    P.next()
    expect(currentTitle()).toBe('Song 50')
  })

  it('"Add to queue" goes after the rest of the shuffled order, which stays as it was', async () => {
    const setup = () => {
      start(6, { shuffle: true, at: 4 })
      P.next()
    }
    setup()
    const before = playThrough(4)
    P = await freshPlayer()
    setup()
    const played = [titleAt(4), currentTitle()]
    P.enqueue([track(60)])
    const rest = playThrough(5)
    expect(rest).toEqual([...before, 'Song 60'])
    // Nothing that already played comes round again, and then it ends.
    for (const title of played) expect(rest).not.toContain(title)
    const calls = audio.playCalls
    P.next()
    expect(currentTitle()).toBe('Song 60')
    expect(audio.playCalls).toBe(calls)
  })

  it('removing a track still to come takes it out of the order and changes nothing else', async () => {
    const setup = () => {
      start(7, { shuffle: true, at: 2 })
      P.next()
    }
    setup()
    const before = playThrough(5)
    P = await freshPlayer()
    setup()
    P.removeFromQueue(P.playlist.value.findIndex((t) => t.title === before[1]))
    expect(playThrough(4)).toEqual(before.filter((_, i) => i !== 1))
  })

  it('Previous goes back to what actually played, after queue edits', () => {
    start(8, { shuffle: true, at: 6 })
    const a = currentTitle()
    P.next()
    const b = currentTitle()
    P.next()
    const c = currentTitle()
    P.enqueue([track(70)])
    P.enqueue([track(71)], { next: true })
    P.removeFromQueue(
      P.playlist.value.findIndex((t) => ![a, b, c, 'Song 70', 'Song 71'].includes(t.title))
    )
    P.moveInQueue(0, 5)
    expect(currentTitle()).toBe(c)
    P.prev()
    expect(currentTitle()).toBe(b)
    P.prev()
    expect(currentTitle()).toBe(a)
  })
})

describe('removing the playing track (item 5)', () => {
  it('keeps a paused player paused: the next track is loaded, not started', () => {
    start(4, { at: 1 })
    P.pause()
    expect(P.isPlaying.value).toBe(false)
    const calls = audio.playCalls
    P.removeFromQueue(1)
    expect(currentTitle()).toBe('Song 2')
    expect(audio.src).toBe(track(2).url)
    expect(audio.playCalls).toBe(calls)
    expect(P.isPlaying.value).toBe(false)
  })

  it('keeps a playing player playing, on the next track', async () => {
    start(4, { at: 1 })
    await flush()
    const calls = audio.playCalls
    P.removeFromQueue(1)
    await flush() // the next song's level is looked up before it starts
    expect(currentTitle()).toBe('Song 2')
    expect(audio.playCalls).toBe(calls + 1)
    expect(P.isPlaying.value).toBe(true)
  })

  it('does not go back to the track before and start it when the last one is removed', () => {
    start(3, { at: 2 })
    const calls = audio.playCalls
    P.removeFromQueue(2)
    expect(P.currentTrack.value).toBe(null)
    expect(audio.playCalls).toBe(calls)
    expect(P.isPlaying.value).toBe(false)
    expect(P.playlist.value.map((t) => t.title)).toEqual(['Song 0', 'Song 1'])
  })

  it('under shuffle the next track in the shuffled order takes over', async () => {
    start(6, { shuffle: true, at: 0 })
    const [expected] = playThrough(1)
    P = await freshPlayer()
    start(6, { shuffle: true, at: 0 })
    P.removeFromQueue(P.currentIndex.value)
    expect(currentTitle()).toBe(expected)
  })
})

describe('seeking before the length is known (item 6)', () => {
  it('moves the playhead instead of going back to the start', () => {
    P.setPlaylist([{ ...track(1), duration: 0 }], { startIndex: 0 })
    audio = FakeAudio.last
    expect(P.duration.value).toBe(0)
    P.seek(42)
    expect(audio.currentTime).toBe(42)
    expect(P.currentTime.value).toBe(42)
  })

  it('still clamps to a known length', () => {
    start(1)
    P.seek(500)
    expect(audio.currentTime).toBe(200)
    P.seek(-5)
    expect(audio.currentTime).toBe(0)
  })
})

describe('the global Space shortcut (item 7)', () => {
  const keydown = () => winListeners.keydown[winListeners.keydown.length - 1]
  const el = (tagName, role = null) => ({
    tagName,
    isContentEditable: false,
    getAttribute: (name) => (name === 'role' ? role : null),
  })
  const press = (target) => {
    const e = {
      code: 'Space',
      key: ' ',
      target,
      defaultPrevented: false,
      metaKey: false,
      ctrlKey: false,
      altKey: false,
      shiftKey: false,
      preventDefault: vi.fn(),
    }
    keydown()(e)
    return e
  }

  it('leaves Space to a focused button, link, checkbox or slider', async () => {
    start(2)
    await flush()
    for (const target of [
      el('BUTTON'),
      el('A'),
      el('SUMMARY'),
      el('DIV', 'button'),
      el('DIV', 'checkbox'),
      el('DIV', 'slider'),
      el('SPAN', 'switch'),
    ]) {
      const e = press(target)
      expect(e.preventDefault).not.toHaveBeenCalled()
      expect(P.isPlaying.value).toBe(true)
    }
  })

  it('still toggles playback when nothing in particular has focus', async () => {
    start(2)
    await flush()
    const e = press(el('BODY'))
    expect(e.preventDefault).toHaveBeenCalled()
    expect(P.isPlaying.value).toBe(false)
  })
})

describe('lyrics fetched again', () => {
  it('keeps the words on screen until the new ones come, and when none do', async () => {
    api.getLyrics = vi.fn(() => Promise.resolve({ data: { synced: [{ time: 0, text: 'old words' }] } }))
    start(1)
    await flush()
    let answer
    api.getLyrics = vi.fn(() => new Promise((r) => (answer = r)))
    const refreshing = P.refreshLyrics()
    // No blink to the loading look while it is asked again.
    expect(P.lyricsLines.value.map((l) => l.text)).toEqual(['old words'])
    answer({ data: { synced: [{ time: 0, text: 'new words' }] } })
    expect(await refreshing).toBe(true)
    expect(P.lyricsLines.value.map((l) => l.text)).toEqual(['new words'])

    api.getLyrics = vi.fn(() => Promise.resolve({ data: {} }))
    expect(await P.refreshLyrics()).toBe(false)
    expect(P.lyricsLines.value.map((l) => l.text)).toEqual(['new words'])
    api.getLyrics = vi.fn(() => Promise.reject(new Error('offline')))
    await P.refreshLyrics()
    expect(P.lyricsLines.value.map((l) => l.text)).toEqual(['new words'])
  })
})

describe('switching lyric versions (item 8)', () => {
  it('drops a version list that arrives after the track changed', async () => {
    api.getLyrics = vi.fn((params) =>
      Promise.resolve({
        data: { synced: [{ time: 0, text: `lyrics of ${params.title}` }], version_count: 2 },
      })
    )
    start(2)
    await flush()
    let deliver
    api.getLyricVersions = vi.fn(() => new Promise((r) => (deliver = r)))
    const switching = P.switchLyricVersion(1)
    P.next()
    await flush()
    expect(P.lyricsLines.value.map((l) => l.text)).toEqual(['lyrics of Song 1'])
    deliver({
      data: {
        versions: [
          { synced: [{ time: 0, text: 'old song, version 1' }] },
          { synced: [{ time: 0, text: 'old song, version 2' }] },
        ],
      },
    })
    await switching
    expect(P.lyricsLines.value.map((l) => l.text)).toEqual(['lyrics of Song 1'])
    // And the new song fetches its own versions next time, not the old list.
    api.getLyricVersions = vi.fn(() => Promise.resolve({ data: { versions: [] } }))
    await P.switchLyricVersion(1)
    expect(api.getLyricVersions).toHaveBeenCalledWith(
      expect.objectContaining({ title: 'Song 1' })
    )
  })

  it('marks the version on screen, and keeps the one picked by its fingerprint', async () => {
    const best = [{ time: 1, text: 'the best match' }]
    api.getLyrics = vi.fn(() =>
      Promise.resolve({ data: { synced: best, version_count: -1, title: 'Song 0', artist: 'Artist' } })
    )
    start(1)
    await flush()
    api.getLyricVersions = vi.fn(() =>
      Promise.resolve({
        data: {
          version: 0,
          versions: [
            { synced: [{ time: 1, text: 'another upload' }], pick: 'aaaa' },
            { synced: best, pick: 'bbbb' },
          ],
        },
      })
    )
    await P.loadLyricVersions()
    expect(P.lyricVersionIndex.value).toBe(1) // the one showing, not the first
    await P.chooseLyricVersion(0)
    expect(api.saveLyricsOffset).toHaveBeenLastCalledWith('Song 0', 'Artist', 0, 0, 'aaaa')
  })
})


describe('each song starts at its own level (4.3)', () => {
  it('waits for the song measurement before the first note, briefly', async () => {
    let answer
    api.getStreamInfo = vi.fn(() => new Promise((r) => (answer = r)))
    P.setPlaylist(tracks(2), { startIndex: 0 })
    audio = FakeAudio.last
    expect(audio.playCalls).toBe(0) // not at full level first
    answer({ data: { loudness_db: 20 } }) // 6 dB over: turned down
    await flush()
    expect(audio.playCalls).toBe(1)
    expect(audio.volume).toBeLessThan(P.volume.value)
  })

  it('does not hold a song back for long when the network is slow', async () => {
    vi.useFakeTimers()
    try {
      api.getStreamInfo = vi.fn(() => new Promise(() => {}))
      P.setPlaylist(tracks(1), { startIndex: 0 })
      audio = FakeAudio.last
      expect(audio.playCalls).toBe(0)
      await vi.advanceTimersByTimeAsync(750)
      expect(audio.playCalls).toBe(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it('starts at once when the level is already known', async () => {
    api.getStreamInfo = vi.fn(() => Promise.resolve({ data: { loudness_db: 20 } }))
    P.setPlaylist(tracks(2), { startIndex: 0 })
    await flush()
    P.next()
    P.prev()
    // Song 0 was measured when it first played: known now, no wait.
    expect(FakeAudio.last.playCalls).toBeGreaterThan(0)
    expect(currentTitle()).toBe('Song 0')
  })

  it('only turns songs down without the sound engine (no limiter to catch a boost)', async () => {
    api.getStreamInfo = vi.fn(() => Promise.resolve({ data: { loudness_db: 2 } })) // quiet
    P.setPlaylist(tracks(1), { startIndex: 0 })
    audio = FakeAudio.last
    await flush()
    expect(audio.volume).toBeCloseTo(P.volume.value, 5)
  })
})

describe('the sleep timer (4.3)', () => {
  it('stops after this song instead of going on to the next', async () => {
    start(3)
    await flush()
    P.setSleepAfterTrack()
    expect(P.sleepMode.value).toBe('track')
    audio.paused = true
    audio.emit('ended')
    expect(currentTitle()).toBe('Song 0')
    expect(P.isPlaying.value).toBe(false)
    expect(P.sleepMode.value).toBe('off')
  })

  it('fades out and pauses when the time is up', async () => {
    vi.useFakeTimers()
    try {
      api.getStreamInfo = vi.fn(() => Promise.resolve({ data: {} }))
      start(2)
      await vi.advanceTimersByTimeAsync(10)
      expect(P.isPlaying.value).toBe(true)
      P.setSleepTimer(1)
      await vi.advanceTimersByTimeAsync(55000)
      expect(P.isPlaying.value).toBe(true) // still going, fading from 50 s
      await vi.advanceTimersByTimeAsync(6000)
      expect(P.isPlaying.value).toBe(false)
      expect(P.sleepMode.value).toBe('off')
      // The level comes back for the next time someone presses play.
      expect(audio.volume).toBeGreaterThan(0)
    } finally {
      vi.useRealTimers()
    }
  })

  it('pressing play while it fades out cancels it', async () => {
    vi.useFakeTimers()
    try {
      api.getStreamInfo = vi.fn(() => Promise.resolve({ data: {} }))
      start(2)
      await vi.advanceTimersByTimeAsync(10)
      P.setSleepTimer(1)
      await vi.advanceTimersByTimeAsync(52000)
      P.pause()
      P.play()
      expect(P.sleepMode.value).toBe('off')
      await vi.advanceTimersByTimeAsync(20000)
      expect(P.isPlaying.value).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('the volume level for evened-out songs (4.5)', () => {
  it('quiet, normal and loud move the target, and are kept', async () => {
    start(1)
    expect(P.volumeLevel.value).toBe('normal')
    P.setVolumeLevel('quiet')
    expect(P.volumeLevel.value).toBe('quiet')
    expect(store.get('dannify-level')).toBe('quiet')
    P.setVolumeLevel('nonsense')
    expect(P.volumeLevel.value).toBe('quiet')
  })

  it('keeps balance in range and remembers mono', () => {
    P.setBalance(-3)
    expect(P.balance.value).toBe(-1)
    P.setBalance(0.256)
    expect(P.balance.value).toBe(0.26)
    P.setMono(true)
    expect(P.mono.value).toBe(true)
    expect(store.get('dannify-mono')).toBe('1')
  })
})

describe('the mixer (4.6)', () => {
  it('saves your own equalizer settings by name, and loads and deletes them', () => {
    P.setEqBand(0, 5)
    P.setEqBand(9, -3)
    expect(P.saveEqPreset('My bass')).toBe(true)
    expect(P.eq.value.preset).toBe('user:My bass')
    P.setEqPreset('flat')
    expect(P.eq.value.gains.every((g) => g === 0)).toBe(true)
    P.setEqPreset('user:My bass')
    expect(P.eq.value.gains[0]).toBe(5)
    expect(P.eq.value.gains[9]).toBe(-3)
    expect(JSON.parse(store.get('dannify-eq-user'))[0].name).toBe('My bass')
    P.deleteEqPreset('My bass')
    expect(P.eqUserPresets.value).toEqual([])
    expect(P.eq.value.preset).toBe('custom')
  })

  it('takes a pre-amp of your own, or works it out', () => {
    P.setEqPreamp(-4.3)
    expect(P.eq.value.preamp).toBe(-4.5)
    P.setEqPreamp(40)
    expect(P.eq.value.preamp).toBe(12)
    P.setEqPreamp('auto')
    expect(P.eq.value.preamp).toBe('auto')
  })

  it('remembers the listening speed and plays at it', () => {
    start(2)
    P.setSpeed(1.27)
    expect(P.speed.value).toBe(1.25)
    expect(audio.playbackRate).toBe(1.25)
    expect(store.get('dannify-speed')).toBe('1.25')
    P.setPlaybackRate(0.5) // the lyrics editor's slow motion
    P.restoreSpeed()
    expect(audio.playbackRate).toBe(1.25)
    P.setSpeed(9)
    expect(P.speed.value).toBe(2)
  })
})

describe('a run of skips fetches only the song it stops on (4.16)', () => {
  async function playing(n) {
    start(n)
    await vi.advanceTimersByTimeAsync(10)
    api.getStreamInfo.mockClear()
    api.getLyrics.mockClear()
  }
  const askedFor = (fn) => fn.mock.calls.map((c) => (c[0] && c[0].video_id) || c[0])

  it('shows each song it passes and fetches the one it stops on, after a moment', async () => {
    // The clock that tells a run of presses too, not only the timers.
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date', 'performance'] })
    try {
      await playing(10)
      P.next() // a single press: fetched at once
      expect(audio.src).toBe(track(1).url)
      P.next()
      P.next()
      P.next()
      expect(currentTitle()).toBe('Song 4')
      // Passed over: not fetched, not asked about.
      expect(audio.src).toBe(track(1).url)
      await vi.advanceTimersByTimeAsync(300)
      expect(audio.src).toBe(track(4).url)
      // The ones passed over are never asked about (a timer an earlier test
      // left behind may still ask about something else in this one).
      const info = askedFor(api.getStreamInfo)
      expect(info).toContain(vid(1))
      expect(info).toContain(vid(4))
      expect(info).not.toContain(vid(2))
      expect(info).not.toContain(vid(3))
      const lyrics = api.getLyrics.mock.calls.map((c) => c[0].title)
      expect(lyrics).toContain('Song 4')
      expect(lyrics).not.toContain('Song 2')
      expect(lyrics).not.toContain('Song 3')
      expect(audio.paused).toBe(false)
    } finally {
      vi.useRealTimers()
    }
  })

  it('Play in that moment fetches it at once, and Pause keeps it from starting', async () => {
    // The clock that tells a run of presses too, not only the timers.
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date', 'performance'] })
    try {
      await playing(10)
      P.next()
      P.next()
      P.play()
      expect(audio.src).toBe(track(2).url)
      P.next()
      P.next()
      P.pause()
      await vi.advanceTimersByTimeAsync(300)
      expect(audio.src).toBe(track(4).url)
      expect(audio.paused).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })

  it('a song that ends, or will not play, moves on at once as before', async () => {
    // The clock that tells a run of presses too, not only the timers.
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date', 'performance'] })
    try {
      await playing(10)
      P.next()
      P.next({ auto: true })
      expect(audio.src).toBe(track(2).url)
      audio.emit('ended')
      expect(audio.src).toBe(track(3).url)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('another of your devices answers for the player (device control)', () => {
  let T
  beforeEach(async () => {
    T = await import('/src/model/player/transport')
  })

  it('a remote hook that answers keeps play, pause, toggle, seek, next, previous and the volume from acting here', async () => {
    start(3, { at: 1 })
    await flush()
    const asked = []
    T.setRemoteHook((kind, detail) => {
      asked.push([kind, detail])
      return true
    })
    try {
      const calls = audio.playCalls
      const pauses = vi.spyOn(audio, 'pause')
      const volume = P.volume.value
      P.pause()
      P.play()
      P.toggle()
      P.seek(50)
      P.next()
      P.prev()
      P.setVolume(volume > 0.5 ? 0.1 : 0.9)
      expect(asked.map(([kind]) => kind)).toEqual(['pause', 'play', 'toggle', 'seek', 'next', 'prev', 'volume'])
      expect(asked[3][1]).toEqual({ seconds: 50 })
      expect(asked[6][1]).toEqual({ v: volume > 0.5 ? 0.1 : 0.9 })
      expect(pauses).not.toHaveBeenCalled()
      expect(audio.playCalls).toBe(calls)
      expect(currentTitle()).toBe('Song 1')
      expect(P.currentTime.value).toBe(0)
      expect(P.volume.value).toBe(volume)
    } finally {
      T.setRemoteHook(null)
    }
  })

  it('a song ending moves on without asking it about next', () => {
    start(3)
    const asked = []
    T.setRemoteHook((kind) => {
      asked.push(kind)
      return false
    })
    try {
      P.next({ auto: true })
      expect(asked).not.toContain('next')
      expect(currentTitle()).toBe('Song 1')
      P.next()
      expect(asked).toContain('next')
      expect(currentTitle()).toBe('Song 2')
    } finally {
      T.setRemoteHook(null)
    }
  })

  it('hears whether what is queued goes next, and whether a song picked is to play', () => {
    start(3)
    const asked = []
    T.setRemoteHook((kind, detail) => {
      asked.push([kind, detail])
      return true
    })
    try {
      P.enqueue([track(7)], { next: true })
      P.playAt(2, { autoplay: false })
      expect(asked[0][0]).toBe('enqueue')
      expect(asked[0][1].next).toBe(true)
      expect(asked[1]).toEqual(['playAt', { index: 2, byHand: false, autoplay: false }])
    } finally {
      T.setRemoteHook(null)
    }
  })

  it('what the remote hook declines still goes to a listening room, and what it takes does not', () => {
    start(3)
    const room = []
    T.setRoomHook((kind) => {
      room.push(kind)
      return kind === 'seek'
    })
    T.setRemoteHook((kind) => kind === 'pause')
    try {
      P.pause()
      P.seek(30)
      expect(room).toEqual(['seek'])
      expect(P.currentTime.value).toBe(0)
      // The room's own moves are never asked about, of either.
      T.asRoom(() => P.seek(40))
      expect(P.currentTime.value).toBe(40)
    } finally {
      T.setRemoteHook(null)
      T.setRoomHook(null)
    }
  })
})

describe('the mix after the last song, asked for while it plays', () => {
  // Songs no other test plays: a player from an earlier test can still have
  // a timer running, and what it asks is not this test's.
  const mine = (n, at = 0) => {
    const list = Array.from({ length: n }, (_, i) => track(700 + i))
    P.setPlaylist(list, { startIndex: at })
    audio = FakeAudio.last
    return list.map((t) => t.video_id)
  }
  const asked = (ids) => api.getRadio.mock.calls.filter((c) => ids.includes(c[0]))

  it('is ready when the song ends, and its first song is found ahead', async () => {
    vi.useFakeTimers()
    try {
      api.prefetchStream = vi.fn(() => Promise.resolve({ data: {} }))
      api.getRadio = vi.fn(() =>
        Promise.resolve({ data: { songs: [{ song_id: vid(790), video_id: vid(790), name: 'Radio 790', artists: ['R'] }] } })
      )
      const ids = mine(2, 1)
      await vi.advanceTimersByTimeAsync(6500)
      expect(asked(ids)).toEqual([[ids[1]]])
      expect(api.prefetchStream).toHaveBeenCalledWith(vid(790))
      P.next({ auto: true })
      await vi.advanceTimersByTimeAsync(10)
      expect(currentTitle()).toBe('Radio 790')
      expect(asked(ids)).toEqual([[ids[1]]]) // not asked again
    } finally {
      vi.useRealTimers()
    }
  })

  it('is not asked for while more of the queue is still to come', async () => {
    vi.useFakeTimers()
    try {
      const ids = mine(3, 0)
      await vi.advanceTimersByTimeAsync(6500)
      expect(asked(ids)).toEqual([])
    } finally {
      vi.useRealTimers()
    }
  })

  it('is asked for again at the end when the early ask failed', async () => {
    vi.useFakeTimers()
    try {
      api.prefetchStream = vi.fn(() => Promise.resolve({ data: {} }))
      api.getRadio = vi.fn(() => Promise.reject(new Error('blip')))
      const ids = mine(1)
      await vi.advanceTimersByTimeAsync(6500)
      expect(asked(ids)).toEqual([[ids[0]]])
      api.getRadio = vi.fn(() =>
        Promise.resolve({ data: { songs: [{ song_id: vid(791), video_id: vid(791), name: 'Radio 791', artists: ['R'] }] } })
      )
      P.next({ auto: true })
      await vi.advanceTimersByTimeAsync(10)
      expect(asked(ids)).toEqual([[ids[0]]])
      expect(currentTitle()).toBe('Radio 791')
    } finally {
      vi.useRealTimers()
    }
  })

  it('is not asked for with autoplay off', async () => {
    vi.useFakeTimers()
    try {
      P.setAutoplayRadio(false)
      const ids = mine(1)
      await vi.advanceTimersByTimeAsync(6500)
      expect(asked(ids)).toEqual([])
    } finally {
      P.setAutoplayRadio(true)
      vi.useRealTimers()
    }
  })
})
