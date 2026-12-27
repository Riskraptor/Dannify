import { beforeEach, describe, expect, it, vi } from 'vitest'

// "Add a station": a station added on this device by its stream link. Its
// link goes with every request for it (the backend keeps none), it is kept
// here only (saved.js), renamed or removed here, and a play of it is never
// told to anyone.

const stored = vi.hoisted(() => {
  const data = new Map()
  globalThis.localStorage = {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: (k) => data.delete(k),
    clear: () => data.clear(),
  }
  return data
})
const calls = vi.hoisted(() => ({ played: [], probed: [], probe: null, toasts: [], prompt: null, confirm: true }))

vi.mock('/src/config', () => ({ default: { BASEURL: '', PROTOCOL: 'http:', BACKEND: '127.0.0.1', PORT: '' } }))
vi.mock('/src/model/toast', () => ({ toast: (text, opts) => calls.toasts.push({ text, opts }) }))
vi.mock('/src/model/connectivity', () => ({ reportNetworkFailure: () => Promise.resolve(true), whenOnline: (fn) => fn() }))
vi.mock('/src/model/player/transport', () => ({ playAt: () => {} }))
vi.mock('/src/model/player/decks', () => ({ pauseQuietly: () => {} }))
vi.mock('/src/model/player/mediaSession', () => ({ syncMediaSession: () => {} }))
vi.mock('/src/model/player', () => ({ usePlayer: () => ({ playAt: () => {}, removeFromQueue: () => {}, setPlaylist: () => {}, toggle: () => {} }) }))
vi.mock('/src/router', () => ({ default: { push: () => {} } }))
vi.mock('/src/model/tracks', () => ({ setStationMenu: () => {} }))
vi.mock('/src/model/clipboard', () => ({ copyText: () => Promise.resolve(true) }))
vi.mock('/src/desktop/bridge', () => ({ desktop: { openExternal: () => {} }, shareText: () => Promise.resolve(false) }))
vi.mock('/src/model/player/sleep', () => ({ sleepMode: { value: 'off' }, cancelSleep: () => {} }))
vi.mock('/src/model/dialog', () => ({
  promptDialog: () => Promise.resolve(calls.prompt),
  confirmDialog: () => Promise.resolve(calls.confirm),
}))
vi.mock('/src/model/radio/api', () => ({
  radioApi: {
    played: (uuid) => (calls.played.push(uuid), Promise.resolve()),
    now: () => Promise.resolve({ data: { title: '' } }),
    probe: (u) => (calls.probed.push(u), calls.probe(u)),
  },
}))

const station = await import('/src/model/radio/station')
const saved = await import('/src/model/radio/saved')
const mine = await import('/src/model/radio/mine')
const playback = await import('/src/model/radio/playback')

const LINK = 'https://stream.example/live.mp3?x=1&y=2'
const FOUND = { uuid: 'my-0123456789abcdef0123', url: LINK, name: 'Kiss Mix', genre: 'Pop', bitrate: 128, codec: 'MP3', hls: false, homepage: '' }

beforeEach(() => {
  calls.played.length = 0
  calls.probed.length = 0
  calls.toasts.length = 0
  for (const list of [saved.myStations, saved.favourites, saved.recentStations]) list.value = []
  stored.clear()
})

describe('a station added by its link', () => {
  it('is made from what the link plays and what was typed', () => {
    const s = mine.myStation(FOUND, { name: '  My   Kiss ', country: 'KE', genre: '' })
    expect(s).toMatchObject({ uuid: FOUND.uuid, name: 'My Kiss', urls: [LINK], countrycode: 'KE', tags: ['Pop'], bitrate: 128, codec: 'MP3', hls: false })
    expect(mine.myStation(FOUND, { country: 'Kenya' }).countrycode).toBe('')
    expect(mine.myStation(FOUND).name).toBe('Kiss Mix')
  })

  it('carries its link to the backend every time, and its name for its picture', () => {
    const s = mine.myStation(FOUND)
    const link = encodeURIComponent(LINK)
    expect(station.waysToPlay(s, false)).toEqual([`/api/stream/radio?uuid=${FOUND.uuid}&u=${link}&n=0`])
    expect(station.waysToPlay({ ...s, hls: true }, true)[0]).toBe(`/api/stream/radio-hls?uuid=${FOUND.uuid}&u=${link}&n=0`)
    expect(station.logoURL(s)).toBe(`/api/radio/logo?uuid=${FOUND.uuid}&u=${link}&name=Kiss%20Mix`)
    expect(station.logoURL(s, true)).toBe(`/api/radio/logo?uuid=${FOUND.uuid}&u=${link}&name=Kiss%20Mix&png=1`)
    expect(station.stationTrack(s).cover).toBe(station.logoURL(s))
    // Radio Browser's stations go by their id alone, as before.
    const listed = { uuid: '11111111-1111-1111-1111-111111111111', name: 'Kiss', urls: ['https://k.example/a'] }
    expect(station.logoURL(listed)).toBe('/api/radio/logo?uuid=11111111-1111-1111-1111-111111111111')
    expect(station.waysToPlay(listed, false)).toEqual(['/api/stream/radio?uuid=11111111-1111-1111-1111-111111111111&n=0'])
  })

  it('is never told as played; only Radio Browser\'s own are', () => {
    playback.stationStarted(station.stationTrack(mine.myStation(FOUND)))
    playback.stationStarted(station.stationTrack({ uuid: 'dn-ke-nrg-radio', name: 'NRG', urls: ['https://n.example/'] }))
    playback.stationStarted(station.stationTrack({ uuid: '11111111-1111-1111-1111-111111111111', name: 'Kiss', urls: ['https://k.example/a'] }))
    expect(calls.played).toEqual(['11111111-1111-1111-1111-111111111111'])
    // Played lately keeps it all the same.
    expect(saved.recentStations.value.map((s) => s.uuid)).toContain(FOUND.uuid)
  })
})

describe('looking at a link', () => {
  it('refuses what is not a web link before asking', async () => {
    for (const bad of ['', 'kiss.example/live', 'ftp://x.example/a', 'javascript:alert(1)', 'https:// spaced']) {
      const err = await mine.lookAt(bad).catch((e) => e)
      expect(mine.troubleWord(err)).toBe('radio.addNotWeb')
    }
    expect(calls.probed).toEqual([])
  })

  it('says plainly why a link was not added', async () => {
    const said = (detail) => mine.troubleWord({ response: { status: 422, data: { detail } } })
    expect(said('not_audio')).toBe('radio.addDoesNotPlay')
    expect(said('no_sound')).toBe('radio.addDoesNotPlay')
    expect(said('refused')).toBe('radio.addRefused')
    expect(said('gone')).toBe('radio.addGone')
    expect(said('timeout')).toBe('radio.addNoAnswer')
    expect(mine.troubleWord(new Error('Network Error'))).toBe('radio.addOffline')
    calls.probe = () => Promise.resolve({ data: FOUND })
    expect(await mine.lookAt(`  ${LINK} `)).toEqual(FOUND)
    expect(calls.probed).toEqual([LINK])
  })
})

describe('your stations, on this device', () => {
  it('are kept between runs, renamed and removed everywhere they are', async () => {
    const s = mine.myStation(FOUND)
    playback.keepMine(s)
    saved.toggleFavourite(s)
    saved.notePlayedStation(s)
    expect(saved.isSavedMine(s.uuid)).toBe(true)
    expect(JSON.parse(stored.get('dn.radio.mine'))[0]).toMatchObject({ uuid: s.uuid, urls: [LINK] })
    expect(calls.toasts.at(-1).text).toBe('Saved to your stations')

    calls.prompt = 'Kiss Mix Nairobi'
    await playback.renameMine(s)
    for (const list of [saved.myStations, saved.favourites, saved.recentStations]) expect(list.value[0].name).toBe('Kiss Mix Nairobi')

    calls.confirm = false
    await playback.removeMine(saved.myStations.value[0])
    expect(saved.myStations.value).toHaveLength(1)
    calls.confirm = true
    await playback.removeMine(saved.myStations.value[0])
    expect([saved.myStations.value, saved.favourites.value, saved.recentStations.value]).toEqual([[], [], []])
    expect(JSON.parse(stored.get('dn.radio.mine'))).toEqual([])
  })

  it('offers saving to one tried but not kept, and renaming or removing to one kept', () => {
    const s = mine.myStation(FOUND)
    const labels = () => playback.stationMenu(s).filter(Boolean).map((i) => i.label).filter(Boolean)
    expect(labels()).toContain('Save to your stations')
    expect(labels()).not.toContain('Rename')
    saved.saveMyStation(s)
    expect(labels()).toEqual(expect.arrayContaining(['Rename', 'Remove from your stations']))
    expect(labels()).not.toContain('Save to your stations')
    // Radio Browser's stations have none of these.
    const listed = playback.stationMenu({ uuid: '11111111-1111-1111-1111-111111111111', name: 'Kiss', urls: [] })
    expect(listed.filter(Boolean).map((i) => i.label)).not.toEqual(expect.arrayContaining(['Rename']))
  })
})
