import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

// The home screen player's shortcuts (model/widgetPicks.js): the songs
// played last, then the artists played most, eight in all; and what a tap on
// one does.

const env = vi.hoisted(() => ({ played: [], pushed: [], plays: [], store: {} }))
vi.mock('/src/model/api', () => ({ default: {} }))
vi.mock('/src/router', () => ({ default: { push: (to) => env.pushed.push(to) } }))
vi.mock('/src/desktop/bridge', () => ({ desktop: { isAndroid: false }, sendWidgetPicks: () => {} }))
vi.mock('/src/model/listens', () => ({ fetchStats: () => Promise.resolve({ top_artists: [] }), listensEpoch: ref(0) }))
vi.mock('/src/model/artistLinks', () => ({ artistPhoto: () => '', useArtistLinks: () => ({}) }))
vi.mock('/src/model/library', () => ({ useLibrary: () => ({ artists: ref([{ name: 'Sauti Sol' }]) }) }))
vi.mock('/src/model/playlists', () => ({ coverURL: (c) => (c ? `cover:${c}` : '') }))
vi.mock('/src/model/player', () => ({ usePlayer: () => ({ currentTrack: ref(null) }) }))
vi.mock('/src/model/tracks', () => ({
  queueRow: (t) => ({ title: t.title, cover: t.cover || '' }),
  playRows: (rows) => env.plays.push(rows[0].title),
}))

beforeEach(() => {
  env.pushed.length = 0
  env.plays.length = 0
  env.store = {}
  vi.stubGlobal('localStorage', {
    getItem: (k) => env.store[k] ?? null,
    setItem: (k, v) => (env.store[k] = String(v)),
    removeItem: (k) => delete env.store[k],
  })
})

const song = (n) => ({ title: `Song ${n}`, video_id: `vid${String(n).padStart(8, '0')}`, cover: `c${n}` })
const artist = (n, extra = {}) => ({ name: `Artist ${n}`, cover: `a${n}`, ...extra })

describe('the shortcuts', () => {
  it('are four songs, then artists, eight in all', async () => {
    const { pickList } = await import('../model/widgetPicks.js')
    const list = pickList([1, 2, 3, 4, 5].map(song), [1, 2, 3, 4, 5].map((n) => artist(n)))
    expect(list.map((p) => p.title)).toEqual([
      'Song 1', 'Song 2', 'Song 3', 'Song 4', 'Artist 1', 'Artist 2', 'Artist 3', 'Artist 4',
    ])
    expect(list[0]).toMatchObject({ kind: 'song', round: false, cover: 'c1' })
    expect(list[4]).toMatchObject({ kind: 'artist', round: true, cover: 'cover:a1' })
  })

  it('fill with artists when few songs were played, and never twice the same song', async () => {
    const { pickList } = await import('../model/widgetPicks.js')
    const list = pickList([song(1), song(1)], [1, 2, 3, 4, 5, 6, 7, 8].map((n) => artist(n)))
    expect(list.filter((p) => p.kind === 'song')).toHaveLength(1)
    expect(list).toHaveLength(8)
  })

  it('leave out the song playing, which the player shows', async () => {
    const { pickList } = await import('../model/widgetPicks.js')
    const { trackKey } = await import('../model/recent.js')
    const list = pickList([song(1), song(2)], [], () => '', trackKey(song(1)))
    expect(list.map((p) => p.title)).toEqual(['Song 2'])
  })

  it("take an artist's own picture when there is one", async () => {
    const { pickList } = await import('../model/widgetPicks.js')
    const list = pickList([], [artist(1)], (name) => `photo:${name}`)
    expect(list[0].cover).toBe('photo:Artist 1')
  })
})

describe('a tap on one', () => {
  it('plays a song and shows it playing', async () => {
    const { pickList, openPick } = await import('../model/widgetPicks.js')
    env.store['dn.widgetPicks'] = JSON.stringify(pickList([song(2)], []))
    openPick(pickList([song(2)], [])[0].id)
    expect(env.plays).toEqual(['Song 2'])
    expect(env.pushed).toEqual([{ name: 'NowPlaying' }])
  })

  it("opens an artist's page: the library's, YouTube Music's, or a search", async () => {
    const { pickList, openPick } = await import('../model/widgetPicks.js')
    const list = pickList([], [{ name: 'Sauti Sol' }, artist(2, { id: 'UC2' }), artist(3)])
    env.store['dn.widgetPicks'] = JSON.stringify(list)
    for (const p of list) openPick(p.id)
    expect(env.pushed).toEqual([
      { name: 'Artist', params: { name: 'Sauti Sol' } },
      { name: 'ExploreArtist', params: { id: 'UC2' } },
      { name: 'Search', params: { query: 'Artist 3' } },
    ])
  })

  it('does nothing for a shortcut no longer known', async () => {
    const { openPick } = await import('../model/widgetPicks.js')
    openPick('s:gone')
    expect(env.pushed).toEqual([])
  })
})
