// Your devices as they are shown (model/devices/view.js): each device's line
// in the picker, what a tap does, the player as shown while another device
// plays, and the pairing dialog's code, picture and words.
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref, computed } from 'vue'

const played = { seek: [], toggleShuffle: 0 }
const local = {
  currentTrack: ref({ title: 'Here', video_id: 'here0000001', duration: 100 }),
  isPlaying: ref(false),
  isBuffering: ref(false),
  currentTime: ref(5),
  duration: ref(100),
  progressPct: computed(() => 5),
  volume: ref(0.9),
  isMuted: ref(false),
  shuffle: ref(false),
  repeatMode: ref('off'),
  currentIndex: ref(0),
  seek: (s) => played.seek.push(s),
  seekRatio: (r) => played.seek.push(['ratio', r]),
  toggleShuffle: () => played.toggleShuffle++,
  cycleRepeat: () => {},
  toggleMute: () => {},
}
vi.mock('/src/model/player', () => ({ usePlayer: () => local }))
vi.mock('/src/model/control', async () => {
  const { ref: r } = await import('vue')
  const off = r({})
  return { isOff: (f) => !!off.value[f], switchedOff: off }
})
const pressed = []
vi.mock('/src/model/devices/engine.js', () => ({ press: (c, args) => pressed.push([c, args]) }))
vi.mock('/src/model/api', () => ({ default: { search: async () => ({ data: [] }) } }))

vi.stubGlobal('localStorage', { getItem: (k) => (k === 'dn.devicesOffered' ? '1' : null), setItem() {}, removeItem() {} })
const { devices, shownOn } = await import('/src/model/devices/state')
const view = { ...(await import('/src/model/devices/view')), ...(await import('/src/model/devices/rows')) }

const NOW = 1_800_000_000_000
const tr = { id: 'abcdefghijk', title: 'Malaika', artist: 'Fadhili William', album: '', cover: 'https://i.ytimg.com/x.jpg', duration: 200 }

beforeEach(() => {
  devices.list = []
  devices.target = ''
  pressed.length = 0
  played.seek.length = 0
})

describe('the devices button', () => {
  it('shows at once when the relay offered device control the last time', () => {
    expect(shownOn.value).toBe(true)
  })
})

describe('a device’s line in the picker', () => {
  const base = { d: 'a1a1a1a1a1a1a1a1', name: 'Living room PC', plat: 'windows', online: true, ready: 'yes', room: '' }
  it('playing, with the song and who sings it', () => {
    expect(view.rowWords({ ...base, state: { tr, pl: true } })).toEqual({
      key: 'devices.playing',
      params: { title: 'Malaika', artist: 'Fadhili William' },
    })
    expect(view.rowWords({ ...base, state: { tr: { ...tr, artist: '' }, pl: true } }).key).toBe('devices.playingSong')
  })
  it('paused, or ready with nothing', () => {
    expect(view.rowWords({ ...base, state: { tr, pl: false } }).key).toBe('devices.paused')
    expect(view.rowWords({ ...base, state: { tr: null, pl: false } }).key).toBe('devices.ready')
    expect(view.rowWords(base).key).toBe('devices.ready')
  })
  it('a phone that has to be opened to play, and one in a listening room', () => {
    expect(view.rowWords({ ...base, ready: 'open-app' }).key).toBe('devices.openApp')
    expect(view.rowWords({ ...base, room: 'guest', state: { tr, pl: true } }).key).toBe('devices.inRoom')
  })
  it('one away: when it was last seen, dimmed', () => {
    const away = view.rowWords({ ...base, online: false, last: NOW / 1000 - 2 * 86400 }, NOW)
    expect(away).toMatchObject({ key: 'devices.lastSeen', dim: true })
    expect(view.agoText(away.since, 'en')).toBe('2 days ago')
    expect(view.rowWords({ ...base, online: false, last: 0 }, NOW)).toMatchObject({ key: 'devices.notSeen', dim: true })
  })
  it('each kind of device has its picture', () => {
    expect(view.platIcon('android')).toBe('ph:device-mobile')
    expect(view.platIcon('windows')).toBe('ph:desktop')
    expect(view.platIcon('???')).toBe('ph:devices')
  })
})

describe('what a tap does', () => {
  const pc = { d: 'a1a1a1a1a1a1a1a1', online: true, room: '', state: null }
  it('with music playing where it plays now: moves it there, asking first over something else', () => {
    expect(view.tapAction(pc, { playing: true })).toBe('move')
    expect(view.tapAction({ ...pc, state: { tr, pl: false } }, { playing: true })).toBe('move')
    expect(view.tapAction({ ...pc, state: { tr, pl: true } }, { playing: true })).toBe('ask')
  })
  it('with nothing playing: controls that device', () => {
    expect(view.tapAction(pc, { playing: false })).toBe('control')
  })
  it('this device, while controlling another: pulls the music here', () => {
    expect(view.tapAction(null, { me: true, target: pc.d })).toBe('pull')
    expect(view.tapAction(null, { me: true, target: '' })).toBe('none')
  })
  it('the one already controlled, one away, and listening rooms', () => {
    expect(view.tapAction(pc, { target: pc.d })).toBe('none')
    expect(view.tapAction({ ...pc, online: false }, { playing: true })).toBe('offline')
    expect(view.tapAction(pc, { playing: true, inRoom: true })).toBe('leaveRoom')
    expect(view.tapAction({ ...pc, room: 'host' }, { playing: true })).toBe('room')
  })
})

describe('the player as shown while another device plays', () => {
  it('is this device’s own without one', () => {
    const shown = view.useShownPlayer()
    expect(shown.remote.value).toBe(false)
    expect(shown.currentTrack.value.title).toBe('Here')
    expect(shown.volume.value).toBe(0.9)
    shown.toggleShuffle()
    expect(played.toggleShuffle).toBe(1)
    expect(pressed).toEqual([])
  })

  it('shows that device’s song, where it is, its volume, shuffle and repeat', () => {
    const at = Date.now() - 4000
    devices.list = [{ d: 'a1a1a1a1a1a1a1a1', name: 'Living room PC', online: true, state: { tr, pl: true, bf: false, pos: 30, rate: 1, vol: 0.4, mu: false, sh: true, rp: 'all', at } }]
    devices.target = 'a1a1a1a1a1a1a1a1'
    const shown = view.useShownPlayer()
    expect(shown.remote.value).toBe(true)
    expect(shown.remoteName.value).toBe('Living room PC')
    expect(shown.currentTrack.value).toMatchObject({ title: 'Malaika', artist: 'Fadhili William', video_id: 'abcdefghijk', cover: 'https://i.ytimg.com/x.jpg' })
    expect(shown.isPlaying.value).toBe(true)
    expect(shown.duration.value).toBe(200)
    expect(view.whereNow(devices.list[0].state, at + 4000)).toBeCloseTo(34)
    expect(shown.volume.value).toBe(0.4)
    expect(shown.shuffle.value).toBe(true)
    expect(shown.repeatMode.value).toBe('all')
  })

  it('sends shuffle, repeat and mute there, and seeks by that song’s length', async () => {
    devices.list = [{ d: 'a1a1a1a1a1a1a1a1', name: 'Living room PC', online: true, state: { tr, pl: false, pos: 0, rate: 1, vol: 0.4, mu: false, sh: false, rp: 'one', at: Date.now() } }]
    devices.target = 'a1a1a1a1a1a1a1a1'
    const shown = view.useShownPlayer()
    shown.toggleShuffle()
    shown.cycleRepeat()
    shown.toggleMute()
    shown.seekRatio(0.5)
    await new Promise((r) => setTimeout(r, 20))
    expect(pressed).toEqual([
      ['shuffle', { on: true }],
      ['repeat', { mode: 'off' }],
      ['vol', { mu: true }],
    ])
    expect(played.seek).toEqual([100])
    expect(played.toggleShuffle).toBe(1)
  })

  it('gives the lyrics that device’s song and where it is there, and this device’s back after', async () => {
    const { lyricsElsewhere } = await import('/src/model/player/state')
    devices.list = [{ d: 'a1a1a1a1a1a1a1a1', name: 'Living room PC', online: true, state: { tr, pl: true, bf: false, pos: 30, rate: 1, at: Date.now() } }]
    devices.target = 'a1a1a1a1a1a1a1a1'
    await new Promise((r) => setTimeout(r, 300))
    const first = lyricsElsewhere.value
    expect(first.track).toMatchObject({ title: 'Malaika', artist: 'Fadhili William' })
    expect(first.at).toBeGreaterThanOrEqual(30)
    expect(first.playing).toBe(true)
    await new Promise((r) => setTimeout(r, 300))
    // A little further on, the same song: the same track, so no new fetch.
    expect(lyricsElsewhere.value.at).toBeGreaterThan(first.at)
    expect(lyricsElsewhere.value.track).toBe(first.track)
    devices.target = ''
    await new Promise((r) => setTimeout(r, 10))
    expect(lyricsElsewhere.value).toBe(null)
  })

  it('never shows a place past the end of the song', () => {
    expect(view.whereNow({ tr, pl: true, pos: 199, rate: 1, at: 1000 }, 61_000)).toBe(200)
    expect(view.whereNow({ tr, pl: true, bf: true, pos: 50, rate: 1, at: 1000 }, 61_000)).toBe(50)
    expect(view.whereNow({ tr, pl: false, pos: 50, rate: 1, at: 1000 }, 61_000)).toBe(50)
  })
})

describe('the pairing dialog', () => {
  it('shows the code in fours', () => {
    expect(view.codeShown('ABCDEFGHJKLMNPQR')).toBe('ABCD-EFGH-JKLM-NPQR')
  })
  it('takes a code typed any way, or from a pair link, and nothing else', () => {
    expect(view.codeFrom('abcd-efgh jklm-npqr')).toBe('ABCDEFGHJKLMNPQR')
    expect(view.codeFrom('https://dannify-app.vercel.app/pair/#ABCD-EFGH-JKLM-NPQR')).toBe('ABCDEFGHJKLMNPQR')
    expect(view.codeFrom('dannify://pair/ABCDEFGHJKLMNPQR')).toBe('ABCDEFGHJKLMNPQR')
    expect(view.codeFrom('ABCDEFGHJKLMNPQ0')).toBe('') // no 0, O, 1 or I
    expect(view.codeFrom('ABCDEFGHJKLMNPQ')).toBe('') // fifteen
    expect(view.isPairLink('dannify://pair/ABCDEFGHJKLMNPQR')).toBe(true)
    expect(view.isPairLink('ABCDEFGHJKLMNPQR')).toBe(false)
  })
  it('shows the QR as a picture, never as markup', () => {
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 41 41"><rect width="41" height="41"/></svg>'
    const src = view.qrSource(svg)
    expect(src.startsWith('data:image/svg+xml;charset=utf-8,')).toBe(true)
    expect(decodeURIComponent(src.split(',')[1])).toBe(svg)
    expect(view.qrSource('<script>alert(1)</script>')).toBe('')
    expect(view.qrSource(null)).toBe('')
  })
  it('says how it is going, on either side', () => {
    expect(view.pairWords({ role: 'door', state: 'open' }).key).toBe('devices.pair.scan')
    expect(view.pairWords({ role: 'door', state: 'choose', name: 'Pixel 8', choices: [12, 40, 77] })).toEqual({ key: 'devices.pair.tapNumber', params: { name: 'Pixel 8' } })
    expect(view.pairWords({ role: 'door', state: 'done', name: 'Pixel 8' })).toEqual({ key: 'devices.pair.added', params: { name: 'Pixel 8' } })
    expect(view.pairWords({ role: 'visitor', state: 'joining', number: 42 }).key).toBe('devices.pair.showNumber')
    expect(view.pairWords({ role: 'visitor', state: 'done', name: 'Desk' }).key).toBe('devices.pair.joined')
    expect(view.pairWords({ role: 'door', state: 'failed', why: 'ended' }).key).toBe('devices.pair.ended')
    expect(view.pairWords({ role: 'visitor', state: 'failed', why: 'used' }).key).toBe('devices.pair.used')
    expect(view.pairWords({ role: 'door', state: 'failed', why: 'wrong' }).key).toBe('devices.pair.wrong')
    expect(view.pairWords({ role: 'door', state: 'failed', why: '???' }).key).toBe('devices.pair.failed')
  })
})

describe('a row’s state, its buttons, and where the music is', () => {
  const base = { d: 'a'.repeat(16), name: 'Den', plat: 'windows', online: true, last: NOW / 1000 }
  const tr = { id: 'x', title: 'Song', artist: 'Band', cover: 'c.jpg', duration: 100 }

  it('names what each device is doing', () => {
    expect(view.rowState({ ...base, state: { tr, pl: true } }).kind).toBe('playing')
    expect(view.rowState({ ...base, state: { tr, pl: false } })).toMatchObject({ kind: 'paused', key: 'devices.pausedSong', params: { title: 'Song' } })
    expect(view.rowState({ ...base, state: { tr: null } }).kind).toBe('ready')
    expect(view.rowState({ ...base, ready: 'open-app' }).kind).toBe('openApp')
    expect(view.rowState({ ...base, room: 'guest' }).kind).toBe('room')
    expect(view.rowState({ ...base, online: false }, { now: NOW }).kind).toBe('away')
  })
  it('says connecting while the line is back or the device controlled has not answered, and starting for a move', () => {
    expect(view.rowState(base, { target: base.d }).kind).toBe('connecting')
    expect(view.rowState({ ...base, state: { tr, pl: true } }, { linking: true }).kind).toBe('connecting')
    expect(view.rowState(base, { moving: base.d })).toMatchObject({ kind: 'moving', key: 'devices.starting' })
    // Away stays away, whatever the line is doing.
    expect(view.rowState({ ...base, online: false }, { linking: true, now: NOW }).kind).toBe('away')
  })
  it('offers what can be done, the main one first', () => {
    expect(view.rowActions(base, { playing: true })).toEqual(['move', 'control'])
    expect(view.rowActions({ ...base, state: { tr, pl: true } }, { playing: true })).toEqual(['ask', 'control'])
    expect(view.rowActions(base, { playing: false })).toEqual(['control'])
    expect(view.rowActions(base, { target: base.d })).toEqual(['release'])
    expect(view.rowActions(null, { me: true, target: base.d })).toEqual(['pull'])
    expect(view.rowActions(null, { me: true, elsewhere: base.d })).toEqual(['pull'])
    expect(view.rowActions(null, { me: true })).toEqual([])
  })
  it('offers nothing that could not work', () => {
    expect(view.rowActions({ ...base, online: false }, { playing: true })).toEqual([])
    expect(view.rowActions({ ...base, room: 'host' }, { playing: true })).toEqual([])
    expect(view.rowActions({ ...base, ready: 'open-app' }, { playing: true })).toEqual([])
    expect(view.rowActions(base, { playing: true, inRoom: true })).toEqual([])
  })
  it('finds where the music is', () => {
    const song = { title: 'Here', cover: 'h.jpg' }
    const there = { ...base, state: { tr, pl: true } }
    expect(view.whereMusic({ list: [] }, {})).toMatchObject({ kind: 'none', here: true })
    expect(view.whereMusic({ list: [] }, { track: song, playing: true })).toMatchObject({ kind: 'playing', here: true, track: song })
    expect(view.whereMusic({ list: [] }, { track: song, playing: false })).toMatchObject({ kind: 'paused', here: true })
    // A device playing with nothing playing here is where the music is, even
    // with a song paused here.
    expect(view.whereMusic({ list: [there] }, { track: song, playing: false })).toMatchObject({ kind: 'playing', here: false, name: 'Den' })
    expect(view.whereMusic({ list: [there] }, { track: song, playing: true })).toMatchObject({ kind: 'playing', here: true })
    // The device controlled comes first, as it stands.
    expect(view.whereMusic({ list: [base], target: base.d }, { track: song, playing: true })).toMatchObject({ kind: 'connecting', name: 'Den' })
    expect(view.whereMusic({ list: [{ ...base, state: { tr: null } }], target: base.d }, {})).toMatchObject({ kind: 'idle' })
    expect(view.whereMusic({ list: [{ ...base, state: { tr, pl: false } }], target: base.d }, {})).toMatchObject({ kind: 'paused', here: false })
    expect(view.whereMusic({ list: [base], moving: base.d }, { track: song, playing: true })).toMatchObject({ kind: 'moving', track: song, name: 'Den' })
    // One in a room is not the household's music.
    expect(view.whereMusic({ list: [{ ...there, room: 'guest' }] }, {})).toMatchObject({ kind: 'none' })
  })
  it('lifts a tone into a glow, and has none without one', () => {
    expect(view.glowOf('50 20 10')).toBe('129 66 45')
    expect(view.glowOf('')).toBe('')
    expect(view.glowOf('not a colour')).toBe('')
  })
})
