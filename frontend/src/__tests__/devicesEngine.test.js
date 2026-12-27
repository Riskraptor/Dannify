// Your devices, live (model/devices/engine.js): another device's commands and
// moves run here, and this device controls another, over a stand-in for the
// backend (/api/devices) and the window messages it sends.
import { describe, it, expect, vi, beforeAll, beforeEach, afterEach } from 'vitest'
import { ref } from 'vue'

const ME = 'e0e0e0e0e0e0e0e0'
const LIVING = 'a1a1a1a1a1a1a1a1'
const PHONE = 'b2b2b2b2b2b2b2b2'

const sent = []
let sendWorks = true
let found = []
let lastId = 0
let attaches = 0
const off = new Set()
const toasts = []
vi.mock('/src/model/api', () => ({
  default: {
    devicesStatus: async () => ({ data: status() }),
    devicesAttach: async () => {
      attaches++
      return { data: status() }
    },
    devicesSend: async (to, k, body) => {
      if (!sendWorks) return { data: { sent: false, i: '' } }
      const i = (++lastId).toString(16).padStart(16, '0')
      sent.push({ to, k, body, i, when: Date.now() })
      return { data: { sent: true, i } }
    },
    search: async () => ({ data: found }),
  },
}))
vi.mock('/src/model/toast', () => ({ toast: (msg, opts) => toasts.push({ msg, opts }) }))
vi.mock('/src/i18n', () => ({ t: (key, args) => (args ? `${key} ${JSON.stringify(args)}` : key) }))
vi.mock('/src/model/control', () => ({ isOff: (f) => off.has(f), stopIfOff: (f) => off.has(f) }))
vi.mock('/src/desktop/bridge', () => ({ isAndroid: false }))

const here = { pos: 0 }
const player = {
  playlist: ref([]),
  currentTrack: ref(null),
  currentIndex: ref(-1),
  isPlaying: ref(false),
  isBuffering: ref(false),
  currentTime: ref(0),
  upcoming: ref([]),
  volume: ref(0.8),
  isMuted: ref(false),
  shuffle: ref(false),
  repeatMode: ref('off'),
  playbackRate: ref(1),
  seeks: ref(0),
  done: [],
  play() {
    this.done.push('play')
  },
  pause() {
    this.done.push('pause')
  },
  next() {
    this.done.push('next')
  },
  prev() {
    this.done.push('prev')
  },
  seek(s) {
    this.done.push(['seek', s])
  },
  setVolume(v) {
    this.done.push(['volume', v])
  },
  toggleMute() {
    this.done.push('mute')
  },
  setShuffle(on) {
    this.done.push(['shuffle', on])
  },
  setRepeat(mode) {
    this.done.push(['repeat', mode])
  },
  enqueue(tracks, opts) {
    this.done.push(['enqueue', tracks, opts])
  },
  playAt(i, opts) {
    this.done.push(['playAt', i, opts])
  },
  setPlaylist(tracks, opts = {}) {
    this.done.push(['list', tracks, opts])
    this.playlist.value = tracks
  },
}
vi.mock('/src/model/player', () => ({
  usePlayer: () => player,
  songToTrack: (s) => ({
    type: 'stream',
    video_id: s.video_id,
    song_id: s.song_id,
    title: s.name,
    artist: (s.artists || []).join(', '),
    album: s.album_name,
    cover: s.cover_url,
    duration: s.duration,
    _song: s,
  }),
}))
const hooks = { remote: null }
vi.mock('/src/model/player/transport', () => ({
  exactTime: () => here.pos,
  setRemoteHook: (fn) => {
    hooks.remote = fn
  },
}))

function status() {
  return {
    on: true,
    paired: true,
    line: 'up',
    joined: true,
    me: { d: ME, name: 'Desk', plat: 'windows', ver: '5.0.0' },
    list: [
      { d: LIVING, name: 'Living room PC', plat: 'windows', last: 0, online: true },
      { d: PHONE, name: 'Pixel 8', plat: 'android', last: 0, online: true },
    ],
    pair: null,
    error: '',
  }
}

const kept = new Map()
vi.stubGlobal('localStorage', {
  getItem: (k) => kept.get(k) ?? null,
  setItem: (k, v) => kept.set(k, String(v)),
  removeItem: (k) => kept.delete(k),
})

const { devices, deviceOf } = await import('/src/model/devices/state')
const { room } = await import('/src/model/room/state')
const eng = await import('/src/model/devices/engine')

const song = (n, id = `vid${String(n).padStart(8, '0')}`) => ({
  id,
  title: `Song ${n}`,
  artist: 'Artist',
  album: '',
  cover: 'https://i.ytimg.com/vi/x/hq.jpg',
  duration: 200,
})

let seq = 0
// A message from another device, as the backend hands it to the window.
function hear(k, body = {}, { from = LIVING, at = Date.now(), ts = Date.now(), to = ME } = {}) {
  const i = (0xf000 + ++seq).toString(16).padStart(16, '0')
  eng.onDevice({ type: 'device', ev: 'frame', d: from, c: 'c0ffee00', at, msg: { v: 1, i, f: from, ts, k, to, ...body } })
  return i
}
const acks = (re) => sent.filter((m) => m.k === 'ack' && m.body.re === re).map((m) => m.body)
const cmds = (to = LIVING) => sent.filter((m) => m.k === 'cmd' && m.to === to).map((m) => m.body)
const flush = async (times = 6) => {
  for (let n = 0; n < times; n++) await Promise.resolve()
}
async function until(check, ms = 2000) {
  const end = Date.now() + ms
  while (!check()) {
    if (Date.now() > end) throw new Error('waited too long')
    await new Promise((r) => setTimeout(r, 2))
  }
}

beforeAll(async () => {
  await eng.start()
})

beforeEach(() => {
  sent.length = 0
  toasts.length = 0
  player.done.length = 0
  player.isPlaying.value = false
  player.isBuffering.value = false
  player.currentTime.value = 0
  player.currentTrack.value = null
  player.playlist.value = []
  player.upcoming.value = []
  sendWorks = true
  found = []
  here.pos = 0
  off.clear()
  room.status = 'idle'
  room.role = ''
  eng.backHere()
  devices.note = null
})
afterEach(() => vi.useRealTimers())

describe('the household as the backend says it', () => {
  it('knows the line, this device and the others', () => {
    expect(devices.on).toBe(true)
    expect(devices.me.d).toBe(ME)
    expect(devices.list.map((x) => x.name)).toEqual(['Living room PC', 'Pixel 8'])
  })

  it('remembers whether the relay offers device control, for the button at the next start', () => {
    expect(kept.get('dn.devicesOffered')).toBe('1')
    eng.onDevice({ type: 'device', ev: 'line', status: { ...status(), on: false, line: 'down' } })
    expect(devices.offered).toBe(true) // the line coming back: the button stays
    expect(kept.get('dn.devicesOffered')).toBe('1')
    eng.onDevice({ type: 'device', ev: 'line', status: { ...status(), on: false, line: 'old' } })
    expect(devices.offered).toBe(false)
    expect(kept.get('dn.devicesOffered')).toBe('0')
    eng.onDevice({ type: 'device', ev: 'line', status: status() })
    expect(devices.offered).toBe(true)
  })

  it('takes what a device says of itself, and forgets one that left the household', () => {
    hear('here', { name: 'Living room PC', plat: 'windows', ver: '5.0.0', caps: ['cmd', 'vol', 'move', 'queue'], ready: 'yes', room: '' })
    expect(devices.list.find((x) => x.d === LIVING)).toMatchObject({ ready: 'yes', room: '', online: true })
    hear('bye', {}, { from: PHONE, to: '*' })
    expect(devices.list.map((x) => x.d)).toEqual([LIVING])
    eng.onDevice({ type: 'device', ev: 'line', status: status() })
    expect(devices.list).toHaveLength(2)
  })

  it('hears each message once, however often it comes', () => {
    const msg = { v: 1, i: 'dddd000000000001', f: LIVING, ts: Date.now(), k: 'cmd', to: ME, c: 'next' }
    eng.onDevice({ type: 'device', ev: 'frame', d: LIVING, at: Date.now(), msg })
    eng.onDevice({ type: 'device', ev: 'frame', d: LIVING, at: Date.now(), msg })
    expect(player.done.filter((x) => x === 'next')).toHaveLength(1)
  })
})

describe('commands from another device (target side)', () => {
  it('run the player and are answered done', async () => {
    const i = hear('cmd', { c: 'pause' })
    await flush()
    expect(player.done).toContain('pause')
    expect(acks(i)).toEqual([{ re: i, ok: true, step: 'done' }])
    const j = hear('cmd', { c: 'seek', pos: 42 })
    hear('cmd', { c: 'vol', vol: 0.3 })
    hear('cmd', { c: 'shuffle', on: true })
    hear('cmd', { c: 'repeat', mode: 'all' })
    await flush()
    expect(player.done).toEqual(expect.arrayContaining([['seek', 42], ['volume', 0.3], ['shuffle', true], ['repeat', 'all']]))
    expect(acks(j)[0].ok).toBe(true)
  })

  it('an unknown one is answered unknown, and nothing is done', async () => {
    const i = hear('cmd', { c: 'dance' })
    await flush()
    expect(acks(i)).toEqual([{ re: i, ok: false, why: 'unknown' }])
    expect(player.done).toEqual([])
  })

  it('switched off by the owner, every one is answered off', async () => {
    off.add('devices')
    const i = hear('cmd', { c: 'play' })
    const j = hear('move', { tracks: [song(1)], idx: 0, pos: 0, pl: true, sh: false, rp: 'off', by: Date.now() + 20_000 })
    await flush()
    expect(acks(i)[0]).toMatchObject({ ok: false, why: 'off' })
    expect(acks(j)[0]).toMatchObject({ ok: false, why: 'off' })
    expect(player.done).toEqual([])
  })

  it('a device controlling another drops back to itself before it plays', async () => {
    eng.control(PHONE)
    expect(devices.target).toBe(PHONE)
    hear('cmd', { c: 'play' })
    await flush()
    expect(devices.target).toBe('')
    expect(player.done).toContain('play')
    expect(cmds(PHONE).filter((c) => c.c === 'play')).toEqual([])
  })
})

describe('music moved here from another device (target side)', () => {
  it('builds the queue, starts where it was, and says got then done', async () => {
    const at = Date.now() - 1500
    const i = hear('move', { tracks: [song(1), song(2)], idx: 1, pos: 30, pl: true, sh: false, rp: 'all', by: Date.now() + 20_000 }, { at })
    await until(() => acks(i).length === 1)
    expect(acks(i)[0]).toEqual({ re: i, ok: true, step: 'got' })
    const listed = player.done.find((x) => x[0] === 'list')
    expect(listed[1].map((t) => t.video_id)).toEqual(['vid00000001', 'vid00000002'])
    expect(listed[1][0]).toMatchObject({ title: 'Song 1', cover: 'https://i.ytimg.com/vi/x/hq.jpg' })
    expect(listed[2]).toMatchObject({ startIndex: 1 })
    const seek = player.done.find((x) => x[0] === 'seek')
    expect(seek[1]).toBeGreaterThan(31.4)
    expect(seek[1]).toBeLessThan(32.5)
    expect(player.done).toContainEqual(['repeat', 'all'])
    // Done once it plays.
    expect(acks(i)).toHaveLength(1)
    here.pos = 31.6
    player.isPlaying.value = true
    await until(() => acks(i).length === 2)
    expect(acks(i)[1]).toEqual({ re: i, ok: true, step: 'done' })
    expect(toasts.some((x) => x.msg.startsWith('devices.playingHere'))).toBe(true)
  })

  it('finds a song that came without an id by its name, and says no-song when none is found', async () => {
    found = [{ video_id: 'foundit0001' }]
    const i = hear('move', { tracks: [song(1, '')], idx: 0, pos: 0, pl: false, sh: false, rp: 'off', by: Date.now() + 20_000 })
    await until(() => acks(i).length === 2)
    expect(acks(i)[1]).toMatchObject({ ok: true, step: 'done' })
    expect(player.done.find((x) => x[0] === 'list')[1][0].video_id).toBe('foundit0001')

    found = []
    player.done.length = 0
    const j = hear('move', { tracks: [song(1, '')], idx: 0, pos: 0, pl: true, sh: false, rp: 'off', by: Date.now() + 20_000 })
    await until(() => acks(j).length === 2)
    expect(acks(j)[1]).toEqual({ re: j, ok: false, why: 'no-song' })
    expect(player.done.find((x) => x[0] === 'list')).toBeUndefined()
  })

  it('one past its deadline is answered late, and nothing starts', async () => {
    const i = hear('move', { tracks: [song(1)], idx: 0, pos: 0, pl: true, sh: false, rp: 'off', by: Date.now() - 1 })
    await flush()
    expect(acks(i)).toEqual([{ re: i, ok: false, why: 'late' }])
    expect(player.done).toEqual([])
  })

  it('one that cannot start by its deadline does not start later', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
    const i = hear('move', { tracks: [song(1)], idx: 0, pos: 0, pl: true, sh: false, rp: 'off', by: Date.now() + 3000 })
    await vi.advanceTimersByTimeAsync(3100)
    expect(acks(i).map((a) => a.step || a.why)).toEqual(['got', 'late'])
    expect(player.done).toContain('pause')
  })

  it('in a listening room as a guest: moves and lists are refused with room, and pause still reaches the player', async () => {
    room.status = 'in'
    room.role = 'guest'
    const i = hear('move', { tracks: [song(1)], idx: 0, pos: 0, pl: true, sh: false, rp: 'off', by: Date.now() + 20_000 })
    const j = hear('cmd', { c: 'list', tracks: [song(1)], idx: 0 })
    const k = hear('cmd', { c: 'pause' })
    await flush()
    expect(acks(i)).toEqual([{ re: i, ok: false, why: 'room' }])
    expect(acks(j)).toEqual([{ re: j, ok: false, why: 'room' }])
    expect(acks(k)[0].ok).toBe(true)
    expect(player.done).toEqual(['pause'])
  })
})

describe('what this device says of itself', () => {
  it('says its state only within two minutes of being looked at', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
    player.currentTrack.value = { video_id: 'vid00000001', title: 'Song 1', artist: 'Artist', duration: 200 }
    player.isPlaying.value = true
    await vi.advanceTimersByTimeAsync(1000)
    expect(sent.filter((m) => m.k === 'state')).toEqual([])

    hear('look', { q: false }, { to: '*' })
    await vi.advanceTimersByTimeAsync(10)
    const first = sent.filter((m) => m.k === 'state')
    expect(first).toHaveLength(1)
    expect(first[0].body).toMatchObject({ tr: { id: 'vid00000001', title: 'Song 1' }, pl: true, vol: 0.8 })
    expect(first[0].body.q).toBeUndefined()

    player.isPlaying.value = false
    await vi.advanceTimersByTimeAsync(400)
    expect(sent.filter((m) => m.k === 'state')).toHaveLength(2)
    expect(sent.filter((m) => m.k === 'state')[1].body.pl).toBe(false)

    await vi.advanceTimersByTimeAsync(121_000)
    player.isPlaying.value = true
    await vi.advanceTimersByTimeAsync(400)
    expect(sent.filter((m) => m.k === 'state')).toHaveLength(2)
  })
})

describe('where this device says its song is', () => {
  it('paused, where its bar shows (a song brought back after a restart is not loaded yet)', async () => {
    player.currentTrack.value = { video_id: 'vid00000001', title: 'Song 1', artist: 'Artist', duration: 200 }
    player.currentTime.value = 141
    here.pos = 0
    hear('look', { q: false }, { to: '*' })
    await flush()
    expect(sent.filter((m) => m.k === 'state').at(-1).body).toMatchObject({ pl: false, pos: 141 })
  })

  it('playing, where the music really is', async () => {
    player.currentTrack.value = { video_id: 'vid00000001', title: 'Song 1', artist: 'Artist', duration: 200 }
    player.isPlaying.value = true
    player.currentTime.value = 141
    here.pos = 141.37
    hear('look', { q: false }, { to: '*' })
    await flush()
    expect(sent.filter((m) => m.k === 'state').at(-1).body).toMatchObject({ pl: true, pos: 141.37 })
  })
})

describe('controlling another device (controller side)', () => {
  function stateOf(d, s, at = Date.now()) {
    hear('state', { s: ++seq, rate: 1, vol: 0.5, mu: false, sh: false, rp: 'off', ...s }, { from: d, at, to: '*' })
  }

  it('play is sent there, and nothing plays here', async () => {
    eng.control(LIVING)
    expect(sent.find((m) => m.k === 'look' && m.to === LIVING).body).toEqual({ q: true })
    expect(hooks.remote('play')).toBe(true)
    expect(hooks.remote('next')).toBe(true)
    expect(hooks.remote('seek', { seconds: 12 })).toBe(true)
    await flush()
    expect(cmds()).toEqual([{ c: 'play' }, { c: 'next' }, { c: 'seek', pos: 12 }])
    expect(player.done).toEqual([])
  })

  it('play-or-pause follows what plays there', async () => {
    eng.control(LIVING)
    stateOf(LIVING, { tr: song(1), pl: true, pos: 10 })
    hooks.remote('toggle')
    await flush()
    expect(cmds().at(-1)).toEqual({ c: 'pause' })
    // Shown paused at once, before the device says so.
    expect(devices.list.find((x) => x.d === LIVING).state.pl).toBe(false)
  })

  it('a step back or on with the keyboard is from where the song is there, not here', async () => {
    player.currentTime.value = 200
    eng.control(LIVING)
    stateOf(LIVING, { tr: song(1), pl: false, pos: 30 })
    expect(hooks.remote('seekBy', { delta: 10 })).toBe(true)
    expect(hooks.remote('seekBy', { delta: -60 })).toBe(true)
    await flush()
    expect(cmds().slice(-2)).toEqual([{ c: 'seek', pos: 40 }, { c: 'seek', pos: 0 }])
    expect(player.done).toEqual([])
  })

  it('the keyboard’s volume steps, M, S and R change what it is there', async () => {
    eng.control(LIVING)
    stateOf(LIVING, { tr: song(1), pl: true, pos: 5, vol: 0.5, mu: false, sh: true, rp: 'all' })
    expect(hooks.remote('mute')).toBe(true)
    expect(hooks.remote('shuffle')).toBe(true)
    expect(hooks.remote('repeat')).toBe(true)
    expect(hooks.remote('volumeBy', { delta: 0.05 })).toBe(true)
    await new Promise((r) => setTimeout(r, 400))
    await flush()
    const said = cmds()
    expect(said).toContainEqual({ c: 'vol', mu: true })
    expect(said).toContainEqual({ c: 'shuffle', on: false })
    expect(said).toContainEqual({ c: 'repeat', mode: 'one' })
    expect(said.find((m) => m.c === 'vol' && 'vol' in m).vol).toBeCloseTo(0.55)
    expect(player.done).toEqual([])
  })

  it('without a device to control, the hook leaves the player alone', () => {
    expect(hooks.remote('play')).toBe(false)
  })

  it('a volume drag sends at most three a second, and the last one wins', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
    eng.control(LIVING)
    stateOf(LIVING, { tr: song(1), pl: true, pos: 0 })
    for (let n = 1; n <= 20; n++) {
      expect(hooks.remote('volume', { v: n / 20 })).toBe(true)
      await vi.advanceTimersByTimeAsync(50)
    }
    await vi.advanceTimersByTimeAsync(1000)
    const vols = sent.filter((m) => m.k === 'cmd' && m.body.c === 'vol')
    expect(vols.length).toBeGreaterThanOrEqual(2)
    expect(vols.length).toBeLessThanOrEqual(4)
    expect(vols.at(-1).body.vol).toBe(1)
    // Never under a name the backend stamps on every message (v is its version).
    for (const m of vols) for (const name of ['v', 'i', 'f', 'ts', 'k', 'to']) expect(m.body).not.toHaveProperty(name)
    // Never more than three within any second.
    const at = vols.map((m) => m.when)
    for (let n = 3; n < at.length; n++) expect(at[n] - at[n - 3]).toBeGreaterThanOrEqual(1000)
    // Shown at once where it was dragged to.
    expect(devices.list.find((x) => x.d === LIVING).state.vol).toBe(1)
    expect(player.done).toEqual([])
  })

  it('a move pauses here only once the music plays there', async () => {
    player.currentTrack.value = { video_id: 'vid00000001', title: 'Song 1', artist: 'Artist', duration: 200 }
    player.playlist.value = [player.currentTrack.value, { video_id: 'vid00000002', title: 'Song 2', artist: 'Artist', duration: 180 }]
    player.currentIndex.value = 0
    player.upcoming.value = [1]
    player.isPlaying.value = true
    here.pos = 61
    const moving = eng.moveTo(LIVING)
    await until(() => sent.some((m) => m.k === 'move'))
    const move = sent.find((m) => m.k === 'move')
    expect(move.to).toBe(LIVING)
    expect(move.body).toMatchObject({ idx: 0, pos: 61, pl: true, sh: false, rp: 'off' })
    expect(move.body.tracks.map((t) => t.id)).toEqual(['vid00000001', 'vid00000002'])
    expect(move.body.by).toBeGreaterThan(Date.now() + 19_000)
    expect(devices.moving).toBe(LIVING)
    hear('ack', { re: move.i, ok: true, step: 'got' })
    await flush()
    expect(player.done).toEqual([])
    hear('ack', { re: move.i, ok: true, step: 'done' })
    expect(await moving).toBe(true)
    expect(player.done).toEqual(['pause'])
    expect(devices.target).toBe(LIVING)
    expect(devices.moving).toBe('')
  })

  it('a move nobody answers leaves the music playing here', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
    player.currentTrack.value = { video_id: 'vid00000001', title: 'Song 1', artist: 'Artist', duration: 200 }
    player.playlist.value = [player.currentTrack.value]
    player.currentIndex.value = 0
    player.isPlaying.value = true
    const moving = eng.moveTo(LIVING)
    await vi.advanceTimersByTimeAsync(5100)
    expect(await moving).toBe(false)
    expect(player.done).toEqual([])
    expect(devices.note).toMatchObject({ key: 'didNotStart', name: 'Living room PC' })
    expect(devices.target).toBe('')
  })

  it('a move that says got and never done is stopped there, and the music stays here', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
    player.currentTrack.value = { video_id: 'vid00000001', title: 'Song 1', artist: 'Artist', duration: 200 }
    player.playlist.value = [player.currentTrack.value]
    player.currentIndex.value = 0
    player.isPlaying.value = true
    const moving = eng.moveTo(LIVING)
    await vi.advanceTimersByTimeAsync(10)
    const move = sent.find((m) => m.k === 'move')
    hear('ack', { re: move.i, ok: true, step: 'got' })
    await vi.advanceTimersByTimeAsync(20_100)
    expect(await moving).toBe(false)
    expect(player.done).toEqual([])
    expect(cmds()).toEqual([{ c: 'pause' }])
    expect(devices.note).toMatchObject({ key: 'didNotStart' })
  })

  it('a move refused says why, in that device’s name', async () => {
    player.currentTrack.value = { video_id: 'vid00000001', title: 'Song 1', artist: 'Artist', duration: 200 }
    player.playlist.value = [player.currentTrack.value]
    player.currentIndex.value = 0
    player.isPlaying.value = true
    const moving = eng.moveTo(LIVING)
    await until(() => sent.some((m) => m.k === 'move'))
    hear('ack', { re: sent.find((m) => m.k === 'move').i, ok: false, why: 'unknown' })
    expect(await moving).toBe(false)
    expect(devices.note).toMatchObject({ key: 'unknown', name: 'Living room PC' })
  })

  it('in a listening room, a move is not made: leave the room first', async () => {
    room.status = 'in'
    room.role = 'host'
    player.currentTrack.value = { video_id: 'vid00000001', title: 'Song 1', artist: 'Artist', duration: 200 }
    expect(await eng.moveTo(LIVING)).toBe(false)
    expect(devices.note).toMatchObject({ key: 'leaveRoom' })
    expect(sent.filter((m) => m.k === 'move')).toEqual([])
  })

  it('pulling the music here starts where it was there, then pauses it there', async () => {
    eng.control(LIVING)
    stateOf(LIVING, { tr: song(1), pl: true, pos: 50, sh: true, rp: 'one', q: [song(2), song(3)] }, Date.now() - 2000)
    expect(await eng.pullHere()).toBe(true)
    const listed = player.done.find((x) => x[0] === 'list')
    expect(listed[1].map((t) => t.video_id)).toEqual(['vid00000001', 'vid00000002', 'vid00000003'])
    expect(listed[2]).toMatchObject({ startIndex: 0 })
    const seek = player.done.find((x) => x[0] === 'seek')
    expect(seek[1]).toBeGreaterThan(51.9)
    expect(seek[1]).toBeLessThan(53)
    expect(player.done).toContainEqual(['shuffle', true])
    expect(player.done).toContainEqual(['repeat', 'one'])
    expect(cmds()).toContainEqual({ c: 'pause' })
    expect(devices.target).toBe('')
  })

  it('a device controlled that comes back is asked again where it is, and an answer to a look is not', async () => {
    eng.control(LIVING)
    await flush()
    sent.length = 0
    hear('here', { name: 'Living room PC', plat: 'windows', ready: 'yes', room: '' }, { to: ME })
    await flush()
    expect(sent.filter((m) => m.k === 'look')).toEqual([])
    hear('here', { name: 'Living room PC', plat: 'windows', ready: 'yes', room: '' }, { to: '*' })
    await flush()
    expect(sent.filter((m) => m.k === 'look').map((m) => [m.to, m.body])).toEqual([[LIVING, { q: true }]])
  })

  it('a device controlled that goes away hands the controls back here', () => {
    eng.control(LIVING)
    eng.onDevice({ type: 'device', ev: 'left', d: LIVING })
    expect(devices.target).toBe('')
    expect(devices.note).toMatchObject({ key: 'gone', name: 'Living room PC' })
    expect(devices.list.find((x) => x.d === LIVING).online).toBe(false)
  })

  it('a command that is not answered says the device did not answer', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
    const asked = eng.command(LIVING, 'next')
    await vi.advanceTimersByTimeAsync(5100)
    expect(await asked).toEqual({ ok: false, why: 'silent' })
    sendWorks = false
    expect(await eng.command(LIVING, 'next')).toEqual({ ok: false, why: 'offline' })
  })
})

describe('staying in touch', () => {
  afterEach(async () => {
    vi.useRealTimers()
    await eng.refresh()
  })

  function online(d = LIVING) {
    devices.list = [{ d, name: 'Living room PC', plat: 'windows', last: 0, online: true }]
    devices.on = true
  }

  it('says plainly that another device removed this one, and lets go of what it controlled', async () => {
    online()
    eng.control(LIVING)
    eng.onDevice({ type: 'device', ev: 'removed', by: 'Living room PC' })
    expect(devices.target).toBe('')
    expect(devices.removedBy).toBe('Living room PC')
    expect(toasts.at(-1).msg).toContain('removedHere')
  })

  it('a beat from a device does not make anyone ask it again', async () => {
    online()
    eng.control(LIVING)
    sent.length = 0
    hear('here', { name: 'Living room PC', hb: 1 }, { to: '*' })
    await flush()
    expect(sent.filter((m) => m.k === 'look')).toEqual([])
    hear('here', { name: 'Living room PC' }, { to: '*' })
    await flush()
    expect(sent.filter((m) => m.k === 'look').length).toBe(1)
  })

  it('a command nobody answers: asked again, then shown as away, and the controls come back', async () => {
    online()
    eng.control(LIVING)
    vi.useFakeTimers()
    const asked = eng.command(LIVING, 'play')
    await vi.advanceTimersByTimeAsync(eng.ACK_WAIT + 1)
    expect((await asked).why).toBe('silent')
    expect(sent.filter((m) => m.k === 'look' && m.to === LIVING).length).toBeGreaterThan(1)
    await vi.advanceTimersByTimeAsync(5001)
    expect(deviceOf(LIVING).online).toBe(false)
    expect(devices.target).toBe('')
  })

  it('a device that answers the second asking is still there', async () => {
    online()
    eng.control(LIVING)
    vi.useFakeTimers()
    const asked = eng.command(LIVING, 'play')
    await vi.advanceTimersByTimeAsync(eng.ACK_WAIT + 1)
    await asked
    hear('here', { name: 'Living room PC' }, { to: ME })
    await vi.advanceTimersByTimeAsync(5001)
    expect(deviceOf(LIVING).online).toBe(true)
    expect(devices.target).toBe(LIVING)
  })

  it('a move runs however far apart the two clocks are', async () => {
    online()
    const i = hear('move', { tracks: [song(1)], idx: 0, pos: 0, pl: false, sh: false, rp: 'off', by: Date.now() - 3_600_000, within: 20_000 })
    await until(() => acks(i).some((m) => m.step === 'done'))
    expect(acks(i).some((m) => m.ok === false)).toBe(false)
  })

  it('coming back checks in, and asks the device controlled where it is', async () => {
    online()
    eng.control(LIVING)
    const before = attaches
    sent.length = 0
    eng.backInTouch()
    await flush()
    expect(attaches).toBeGreaterThan(before)
    expect(sent.filter((m) => m.k === 'look' && m.to === LIVING).length).toBe(1)
  })
})
