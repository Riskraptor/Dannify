import { beforeEach, describe, expect, it, vi } from 'vitest'

// Live radio's model: a station as the player holds it, how it is kept
// between runs, the ways to play it tried in turn, what a station says it is
// playing, and the lines the pages show. And where a long play or a
// podcast's episode was left (player/resume.js).

const stored = vi.hoisted(() => {
  const data = new Map()
  const storage = {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: (k) => data.delete(k),
    clear: () => data.clear(),
  }
  globalThis.localStorage = storage
  return storage
})

const calls = vi.hoisted(() => ({ playAt: [], toasts: [], online: true, played: [], menu: null, shared: [], copied: [], opened: [], pushed: [], sleep: { value: 'off' }, cancelled: 0, android: false }))

vi.mock('/src/model/api', () => ({
  default: {
    downloadFileURL: (f) => `/downloads/${f}`,
    coverFileURL: (f) => `/cover/${f}`,
    streamURL: (id) => `/api/stream?video_id=${id}`,
    streamURLFromLink: (u) => `/api/stream?url=${u}`,
  },
}))
vi.mock('/src/config', () => ({ default: { BASEURL: '', PROTOCOL: 'http:', BACKEND: '127.0.0.1', PORT: '' } }))
vi.mock('/src/model/toast', () => ({ toast: (text, opts) => calls.toasts.push({ text, opts }) }))
vi.mock('/src/model/connectivity', () => ({
  reportNetworkFailure: () => Promise.resolve(calls.online),
  whenOnline: (fn) => fn(),
}))
vi.mock('/src/model/player/transport', () => ({ playAt: (i, opts) => calls.playAt.push({ i, opts }) }))
vi.mock('/src/model/player/decks', () => ({ pauseQuietly: () => {} }))
vi.mock('/src/model/player/mediaSession', () => ({ syncMediaSession: () => {} }))
vi.mock('/src/model/player', () => ({ usePlayer: () => ({ playAt: () => {}, removeFromQueue: () => {}, setPlaylist: () => {}, toggle: () => {} }) }))
vi.mock('/src/router', () => ({ default: { push: (to) => calls.pushed.push(to) } }))
vi.mock('/src/model/tracks', () => ({ setStationMenu: (fn) => (calls.menu = fn) }))
vi.mock('/src/model/clipboard', () => ({ copyText: (text) => (calls.copied.push(text), Promise.resolve(true)) }))
vi.mock('/src/desktop/bridge', () => ({
  desktop: { openExternal: (url) => calls.opened.push(url) },
  shareText: (text) => (calls.shared.push(text), Promise.resolve(calls.android)),
}))
vi.mock('/src/model/player/sleep', () => ({ sleepMode: calls.sleep, cancelSleep: () => (calls.cancelled += 1) }))
vi.mock('/src/model/radio/api', () => ({
  radioApi: { played: (uuid) => (calls.played.push(uuid), Promise.resolve()), now: () => Promise.resolve({ data: { title: '' } }) },
}))

const { stationTrack, waysToPlay, isRadio } = await import('/src/model/radio/station')
const { pack, unpack, packSession, readSessionFrom } = await import('/src/model/player/sessionFormat')
const catalog = await import('/src/model/radio/catalog')
const state = await import('/src/model/player/state')
const playback = await import('/src/model/radio/playback')
const saved = await import('/src/model/radio/saved')
const resume = await import('/src/model/player/resume')
const places = await import('/src/model/player/places')

const KISS = {
  uuid: '11111111-1111-1111-1111-111111111111',
  name: 'Kiss FM 100',
  urls: ['https://kiss.example/live', 'http://kiss.example/live.pls'],
  favicon: 'https://kiss.example/logo.png',
  countrycode: 'KE',
  state: 'Nairobi',
  codec: 'AAC',
  bitrate: 64,
  tags: ['pop', 'hits', 'kenya'],
  hls: false,
  distance_km: 1.04,
}

beforeEach(() => {
  calls.playAt.length = 0
  calls.toasts.length = 0
  calls.played.length = 0
  calls.online = true
})

describe('a station in the player', () => {
  it('is a track of its own kind, live, with nothing a song is counted by', () => {
    const track = stationTrack(KISS)
    expect(isRadio(track)).toBe(true)
    expect(track).toMatchObject({ type: 'radio', title: 'Kiss FM 100', duration: 0, file: null, way: 0 })
    expect(track.video_id).toBeUndefined()
    expect(track.url).toBe(`/api/stream/radio?uuid=${KISS.uuid}&n=0`)
    expect(track.cover).toBe(`/api/radio/logo?uuid=${KISS.uuid}`)
  })

  it('has a way to play from each address, an HLS one first by the window where it can', () => {
    expect(waysToPlay(KISS, false)).toEqual([
      `/api/stream/radio?uuid=${KISS.uuid}&n=0`,
      `/api/stream/radio?uuid=${KISS.uuid}&n=1`,
    ])
    const hls = { ...KISS, hls: true, urls: ['https://h.example/live/playlist.m3u8'] }
    expect(waysToPlay(hls, true)).toEqual([
      `/api/stream/radio-hls?uuid=${KISS.uuid}&n=0`,
      `/api/stream/radio?uuid=${KISS.uuid}&n=0`,
    ])
    expect(waysToPlay(hls, false)).toEqual([`/api/stream/radio?uuid=${KISS.uuid}&n=0`])
    const many = { ...KISS, urls: ['a', 'b', 'c', 'd', 'e', 'f'] }
    expect(waysToPlay(many, false)).toHaveLength(4)
  })

  it('is kept between runs as the station itself, and comes back from the top', () => {
    const track = stationTrack(KISS)
    track.title = 'Suzanna'
    track.way = 1
    const entry = pack(track)
    expect(entry.type).toBe('radio')
    expect(entry.station).toMatchObject({ uuid: KISS.uuid, name: 'Kiss FM 100', urls: KISS.urls, codec: 'AAC' })
    expect(entry.station.distance_km).toBeUndefined()
    // Put back without reading radio's own code: the same address and picture.
    const back = unpack(JSON.parse(JSON.stringify(entry)))
    expect(back).toMatchObject({ type: 'radio', title: 'Kiss FM 100', way: 0, url: stationTrack(KISS).url, cover: stationTrack(KISS).cover })
    expect(back.video_id).toBeUndefined()
    // Once radio's part comes, it says what it is.
    back.artist = ''
    playback.restored(back)
    expect(back.artist).toMatch(/Live radio|radio\.liveRadio/)
    expect(unpack({ type: 'radio', station: { uuid: 'x', urls: [] } })).toBeNull()
    const blob = packSession([track, stationTrack({ ...KISS, uuid: '22222222-2222-2222-2222-222222222222' })], 0, 125)
    const storage = { getItem: (k) => (k === 'dannify.session.v2' ? blob : null) }
    const session = readSessionFrom(storage)
    expect(session.tracks.map((t) => t.type)).toEqual(['radio', 'radio'])
    expect(session.index).toBe(0)
  })
})

describe('a station that will not play', () => {
  function playing(station) {
    const track = stationTrack(station)
    state.playlist.value = [track]
    state.currentIndex.value = 0
    return state.currentTrack.value
  }

  it('tries its next way to play, then says so plainly and stops', async () => {
    const track = playing(KISS)
    state.isPlaying.value = true
    playback.stationFailed(track)
    await Promise.resolve()
    await Promise.resolve()
    expect(track.way).toBe(1)
    expect(track.url).toBe(`/api/stream/radio?uuid=${KISS.uuid}&n=1`)
    expect(calls.playAt).toEqual([{ i: 0, opts: { again: true } }])

    playback.stationFailed(track)
    await Promise.resolve()
    await Promise.resolve()
    expect(calls.playAt).toHaveLength(1)
    expect(state.isPlaying.value).toBe(false)
    expect(track.way).toBe(0)
    expect(calls.toasts[0].text).toMatch(/Kiss FM 100|radio.cantPlay/)
    expect(calls.toasts[0].opts.tone).toBe('error')
  })

  it('waits for the connection when the line is down, then plays again', async () => {
    calls.online = false
    const track = playing(KISS)
    playback.stationFailed(track)
    await Promise.resolve()
    await Promise.resolve()
    expect(calls.toasts[0].opts.icon).toBe('ph:wifi-slash')
    expect(calls.playAt).toEqual([{ i: 0, opts: { again: true } }])
    expect(track.way).toBe(0)
  })

  it('is kept among the stations played lately, and the play is reported once', () => {
    const track = stationTrack(KISS)
    playback.stationStarted(track)
    playback.stationStarted(track)
    expect(saved.recentStations.value.map((s) => s.uuid)).toEqual([KISS.uuid])
    expect(calls.played).toEqual([KISS.uuid, KISS.uuid])
  })

  it('keeps favourites on the device', () => {
    expect(saved.isFavourite(KISS.uuid)).toBe(false)
    expect(saved.toggleFavourite(KISS)).toBe(true)
    expect(JSON.parse(stored.getItem('dn.radio.favourites'))[0].name).toBe('Kiss FM 100')
    expect(saved.toggleFavourite(KISS)).toBe(false)
    expect(saved.favourites.value).toEqual([])
  })
})

describe('what a station says it is playing', () => {
  it('splits an artist from a title, and ignores what is not a song', () => {
    expect(catalog.splitTitle('Sauti Sol - Suzanna', 'Kiss FM')).toEqual({ artist: 'Sauti Sol', title: 'Suzanna' })
    expect(catalog.splitTitle('Morning Drive with Jalang’o', 'Kiss FM')).toEqual({ artist: '', title: 'Morning Drive with Jalang’o' })
    for (const nothing of ['', ' - ', '-', 'Kiss FM', 'www.kissfm.co.ke', 'Advert: Safaricom', 'Unknown']) {
      expect(catalog.splitTitle(nothing, 'Kiss FM')).toBeNull()
    }
  })

  it('leaves a tagline after a bar out, and never fills the player', () => {
    // As At254 Radio sent it.
    expect(
      catalog.splitTitle('JAZZ GROOVE 🟡 Still Thinking About It | Late-Night Vocal Jazz for Overthinking & Quiet Thoughts', 'At254 Radio')
    ).toEqual({ artist: '', title: 'JAZZ GROOVE 🟡 Still Thinking About It' })
    const long = catalog.splitTitle(`Sauti Sol - ${'Suzanna and a very long song name '.repeat(4)}`, 'Kiss FM')
    expect(long.artist).toBe('Sauti Sol')
    expect(long.title.length).toBeLessThanOrEqual(catalog.LONGEST)
    expect(long.title.endsWith('…')).toBe(true)
  })

  it('names a long station by its name before its tagline', () => {
    expect(catalog.shortName('Elixir.fm - The Uncompromised Signal')).toBe('Elixir.fm')
    expect(catalog.shortName('Kiss FM 100')).toBe('Kiss FM 100')
    expect(catalog.shortName('Radio Generation Kenya 88.8')).toBe('Radio Generation Kenya 88.8')
    const huge = catalog.shortName('The Very Long Name Of A Community Radio Station Somewhere Far Away')
    expect(huge.length).toBeLessThanOrEqual(40)
    expect(huge.endsWith('…')).toBe(true)
  })
})

describe('the lines the pages show', () => {
  it('says how far, how it sounds and what it plays', () => {
    expect(catalog.stationLine(KISS)).toBe('1.0 km · AAC 64 kbps · Nairobi · pop, hits')
    const inTown = { ...KISS, in_town: true, distance_km: 5 }
    expect(catalog.stationLine(inTown, { inTown: 'In Nairobi' })).toBe('In Nairobi · AAC 64 kbps · pop, hits')
    expect(catalog.stationLine({ name: 'x', tags: [] })).toBe('')
  })

  it('measures distance as people say it', () => {
    expect(catalog.distanceText(0.4, 'Under 1 km')).toBe('Under 1 km')
    expect(catalog.distanceText(4.25)).toBe('4.3 km')
    expect(catalog.distanceText(37.6)).toBe('38 km')
  })

  it('draws a station without a picture from its name', () => {
    expect(catalog.initials('Radio Jambo')).toBe('RJ')
    expect(catalog.initials('ኢትዮጵያ ሬዲዮ')).toHaveLength(2)
    expect(catalog.stationHue(KISS.uuid)).toBe(catalog.stationHue(KISS.uuid))
  })

  it('goes by the country picked for radio, else the one Dannify keeps', () => {
    expect(catalog.radioCountry('KE')).toBe('KE')
    catalog.setRadioCountry('DE')
    expect(catalog.radioCountry('KE')).toBe('DE')
    catalog.setRadioCountry('auto')
    expect(catalog.radioCountry('')).toBe('')
    expect(catalog.genreName({ tag: 'news', word: true }, (k) => `[${k}]`)).toBe('[radio.genre.news]')
    expect(catalog.genreName({ tag: 'hiphop', name: 'Hip hop' })).toBe('Hip hop')
  })
})

describe('where a long play was left', () => {
  const episode = (id = 'abcdefghijk') => ({
    type: 'stream',
    video_id: id,
    title: 'Episode 12',
    cover: 'https://i.ytimg.com/x.jpg',
    _song: { podcast: true, album_name: 'The Show', podcast_id: 'MPSPPLshow' },
  })

  it('an episode picks up where it was stopped, with its details to list it by', () => {
    const ep = episode()
    places.notePlace(ep, 10, 1800)
    expect(resume.resumeAt(ep)).toBe(0) // not in the first half minute
    places.notePlace(ep, 600, 1800)
    expect(resume.resumeAt(ep)).toBe(600)
    expect(places.places.value.abcdefghijk.ep).toMatchObject({ t: 'Episode 12', s: 'The Show', p: 'MPSPPLshow' })
    places.notePlace(ep, 1790, 1800)
    expect(resume.resumeAt(ep)).toBe(0) // played to the end: from the top next time
    expect(places.places.value.abcdefghijk.done).toBe(true)
  })

  it('a song does not, a long mix does, and live radio never', () => {
    const song = { type: 'stream', video_id: 'songsongson', title: 'Song' }
    places.notePlace(song, 120, 200)
    expect(resume.resumeAt(song)).toBe(0)
    const mix = { type: 'stream', video_id: 'mixmixmixmi', title: 'Mix' }
    places.notePlace(mix, 900, 3600)
    expect(resume.resumeAt(mix)).toBe(900)
    const station = stationTrack(KISS)
    places.notePlace(station, 900, 3600)
    expect(resume.resumeAt(station)).toBe(0)
    expect([resume.keepsPlace(song), resume.keepsPlace(mix, 3600), resume.keepsPlace(station, 3600)]).toEqual([false, true, false])
    expect(resume.keepsPlace(episode())).toBe(true)
  })

  it('can be marked played, and not played', () => {
    const ep = episode('zzzzzzzzzzz')
    places.notePlace(ep, 300, 1800)
    places.markPlayed('zzzzzzzzzzz', true)
    expect(resume.resumeAt(ep)).toBe(0)
    expect(places.places.value.zzzzzzzzzzz.done).toBe(true)
    places.markPlayed('zzzzzzzzzzz', false)
    expect(places.places.value.zzzzzzzzzzz.done).toBe(false)
  })
})

describe('what a station is, in a few words', () => {
  it('says where it is, what it plays, how it sounds and its language', () => {
    const facts = catalog.stationFacts({ ...KISS, language: 'swahili' }, 'en')
    expect(facts).toEqual({ place: 'Nairobi, Kenya', genres: 'Pop, Hits, Kenya', sound: '64 kbps AAC', language: 'Swahili' })
    expect(catalog.factsLine(KISS, 'en')).toBe('Nairobi, Kenya · Pop, Hits, Kenya · 64 kbps AAC')
    // A town named like its country is said once.
    expect(catalog.stationFacts({ name: 'x', countrycode: 'SG', state: 'Singapore' }, 'en').place).toBe('Singapore')
    expect(catalog.soundOf({ codec: 'MP3' })).toBe('MP3')
    // How it is sent is not a genre.
    expect(catalog.stationFacts({ tags: ['320kbps', 'african', 'mp3', 'afrobeat'] }).genres).toBe('African, Afrobeat')
    expect(catalog.soundOf({})).toBe('')
  })
})

describe("a station's menu", () => {
  const labels = (items) => items.filter(Boolean).filter((i) => i.label).map((i) => i.label)

  it('offers what a station has, and nothing a song has', () => {
    const items = playback.stationMenu({ ...KISS, homepage: 'https://kiss.example' })
    expect(items.filter(Boolean).filter((i) => i.label).map((i) => i.icon)).toEqual(['ph:heart', 'ph:share-network', 'ph:globe', 'ph:radio'])
    expect(labels(items).join(' ')).not.toMatch(/playlist|download|album|artist/i)
    // Without a page of its own, nothing to share or open.
    expect(labels(playback.stationMenu(KISS))).toHaveLength(2)
  })

  it('is the one the player and the queue show for a station', () => {
    expect(typeof calls.menu).toBe('function')
    const track = stationTrack(KISS)
    const items = calls.menu({ track, cover: track.cover, queueIndex: 3 }, { queue: true })
    expect(items[0].sheetHead.title).toBe('Kiss FM 100')
    expect(items.filter(Boolean).some((i) => i.icon === 'ph:x')).toBe(true) // out of the queue
    expect(calls.menu({ track, queueIndex: 0 }, { queue: true, playing: true }).filter(Boolean).some((i) => i.icon === 'ph:x')).toBe(false)
  })

  it('shares the station\'s page: the phone\'s share sheet, else copied', async () => {
    const station = { ...KISS, homepage: 'https://kiss.example' }
    calls.android = true
    await playback.shareStation(station)
    expect(calls.shared.at(-1)).toBe('Kiss FM 100 https://kiss.example')
    expect(calls.copied).toEqual([])
    calls.android = false
    await playback.shareStation(station)
    expect(calls.copied).toEqual(['https://kiss.example'])
    expect(calls.toasts.at(-1).text).toMatch(/copied|support\.linkCopied/i)
    calls.copied.length = 0
    await playback.shareStation(KISS)
    expect(calls.copied).toEqual([])
  })

  it('opens the station\'s website, and lets "stop after this song" go for a station', () => {
    const station = { ...KISS, homepage: 'https://kiss.example' }
    playback.stationMenu(station).filter(Boolean).find((i) => i.icon === 'ph:globe').action()
    expect(calls.opened).toEqual(['https://kiss.example'])
    calls.sleep.value = 'track'
    playback.stationStarted(stationTrack(KISS))
    expect(calls.cancelled).toBe(1)
    calls.sleep.value = 'off'
  })
})
