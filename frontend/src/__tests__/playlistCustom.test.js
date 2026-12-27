import { describe, expect, it, beforeEach, vi } from 'vitest'
import { ref } from 'vue'

// A playlist of the listener's own made theirs: its songs shown in another
// order without the order they arranged being lost (model/playlistSort.js),
// and a picture of their choosing (model/playlistEdit.js, model/coverImage.js).
// The server, the router, the picker and the image work are stand-ins.

const api = vi.hoisted(() => ({
  coverFileURL: (f) => `/cover/${f}`,
  downloadFileURL: (f) => `/downloads/${f}`,
  getPlaylists: null,
  getPlaylist: null,
  updatePlaylist: null,
  setPlaylistCover: null,
  removePlaylistCover: null,
}))
const toasts = vi.hoisted(() => [])
const shrink = vi.hoisted(() => ({ result: 'data:image/jpeg;base64,AAAA', given: [] }))

vi.mock('/src/model/api', () => ({ default: api }))
vi.mock('/src/router', () => ({
  default: { push: () => {}, replace: () => {}, currentRoute: { value: { name: 'Library', params: {} } } },
}))
vi.mock('/src/model/toast', () => ({ toast: (m, o) => toasts.push({ m, o }) }))
vi.mock('/src/model/library', () => ({ useLibrary: () => ({ tracks: { value: [] } }) }))
vi.mock('/src/model/libraryIndex', () => ({
  useLibraryIndex: () => ({ localFileFor: () => '', isDownloaded: () => false }),
}))
vi.mock('/src/model/player', () => ({
  usePlayer: () => ({ setPlaylist: () => {}, currentTrack: ref(null), toggle: () => {} }),
  songToTrack: (s) => s,
}))
vi.mock('/src/model/account', () => ({ useAccount: () => ({ isLiked: () => false }) }))
vi.mock('/src/model/download', () => ({
  useDownloadManager: () => ({}),
  useProgressTracker: () => ({ getBySong: () => null }),
}))
vi.mock('/src/desktop/bridge', () => ({ desktop: { isDesktop: false } }))
vi.mock('/src/model/clipboard', () => ({ copyText: () => true }))
vi.mock('/src/model/repair', () => ({ repairFiles: () => {}, repairStateOf: () => null }))
vi.mock('/src/model/details', () => ({ refreshDetailsFor: () => {} }))
vi.mock('/src/model/focusTrap', () => ({ rememberFocus: () => () => {} }))
vi.mock('/src/i18n', () => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k) }))
vi.mock('/src/model/coverImage', () => ({
  squareCover: async (file) => {
    shrink.given.push(file)
    return shrink.result
  },
}))

// The page's file input, as the picker answers it: with the next file the
// test chose, or closed with nothing.
const picking = { next: null, inputs: 0, accept: '' }
globalThis.document = {
  activeElement: null,
  body: { appendChild: () => {} },
  createElement: () => {
    picking.inputs++
    const el = { style: {}, value: '', files: null, setAttribute() {} }
    el.click = () => {
      picking.accept = el.accept
      setTimeout(() => {
        if (picking.next) {
          el.files = [picking.next]
          el.onchange()
        } else el.oncancel()
      })
    }
    return el
  },
}

const { SORTS, sortOf, sortPlaylistRows } = await import('/src/model/playlistSort.js')
const { squareCrop } = await vi.importActual('/src/model/coverImage.js')
const { usePlaylists } = await import('/src/model/playlists.js')
const edit = await import('/src/model/playlistEdit.js')

// Rows as a playlist's page makes them: in its own order, each knowing its
// place in it.
const row = (playlistIndex, title, artist, extra = {}) => ({
  key: `pl:${playlistIndex}`,
  playlistIndex,
  title,
  artists: artist ? [{ name: artist }] : [],
  album: extra.album || '',
  duration: extra.duration ?? 200,
  entry: { added: extra.added },
})

const titles = (rows) => rows.map((r) => r.title)

describe('a playlist shown another way', () => {
  const rows = [
    row(0, 'Zebra', 'Bien', { duration: 300, added: 1000, album: 'B' }),
    row(1, 'apple', 'Sauti Sol', { duration: 120, added: 3000 }),
    row(2, 'Éclair', 'bien', { duration: 0, added: 2000, album: 'A' }),
    row(3, 'Mango', '', { duration: 240, added: 3000 }),
  ]

  it('in the listener’s own order, as it is', () => {
    expect(sortPlaylistRows(rows, 'custom')).toBe(rows)
    expect(sortPlaylistRows(rows, 'shuffle')).toBe(rows)
  })

  it('by title, without minding case or accents', () => {
    expect(titles(sortPlaylistRows(rows, 'title'))).toEqual(['apple', 'Éclair', 'Mango', 'Zebra'])
  })

  it('by artist, then album, with songs of no artist last', () => {
    expect(titles(sortPlaylistRows(rows, 'artist'))).toEqual(['Éclair', 'Zebra', 'apple', 'Mango'])
  })

  it('newest first, songs added together staying in the order they came', () => {
    expect(titles(sortPlaylistRows(rows, 'added'))).toEqual(['apple', 'Mango', 'Éclair', 'Zebra'])
  })

  it('songs from before the time was kept come last, the later in the playlist the newer', () => {
    const old = [row(0, 'First', 'A'), row(1, 'Second', 'A'), row(2, 'New', 'A', { added: 5 }), row(3, 'Third', 'A')]
    expect(titles(sortPlaylistRows(old, 'added'))).toEqual(['New', 'Third', 'Second', 'First'])
  })

  it('by length, shortest first, with an unknown length last', () => {
    expect(titles(sortPlaylistRows(rows, 'length'))).toEqual(['apple', 'Mango', 'Zebra', 'Éclair'])
  })

  it('never changes the playlist itself, and every row keeps its place in it', () => {
    const before = rows.map((r) => r.playlistIndex)
    for (const s of SORTS) {
      const shown = sortPlaylistRows(rows, s)
      expect(shown.map((r) => r.playlistIndex).sort()).toEqual([0, 1, 2, 3])
      expect(shown.find((r) => r.title === 'Mango').playlistIndex).toBe(3)
    }
    expect(rows.map((r) => r.playlistIndex)).toEqual(before)
  })

  it('a sort it does not know is the listener’s own order', () => {
    expect(sortOf({ sort: 'artist' })).toBe('artist')
    expect(sortOf({ sort: 'random' })).toBe('custom')
    expect(sortOf({})).toBe('custom')
    expect(sortOf(null)).toBe('custom')
  })
})

describe('the picture cut to a square', () => {
  it('from the middle, no bigger than 800 pixels', () => {
    expect(squareCrop(4000, 3000)).toEqual({ sx: 500, sy: 0, edge: 3000, out: 800 })
    expect(squareCrop(600, 1000)).toEqual({ sx: 0, sy: 200, edge: 600, out: 600 })
  })
})

describe('a playlist’s picture and sort, kept', () => {
  const saved = (extra = {}) => ({
    id: 'p1',
    name: 'Mine',
    count: 1,
    duration: 200,
    covers: ['https://x/1.jpg'],
    cover: '',
    sort: 'custom',
    updated: 1,
    tracks: [],
    ...extra,
  })

  beforeEach(() => {
    toasts.length = 0
    shrink.given.length = 0
    shrink.result = 'data:image/jpeg;base64,AAAA'
    picking.next = null
    usePlaylists().list.value = [saved()]
  })

  it('the summary carries the picture and the sort, for the side bar and the phone’s library', () => {
    const pl = usePlaylists()
    pl.remember(saved({ cover: '/api/playlists/p1/cover?v=5', sort: 'title' }))
    expect(pl.list.value[0]).toMatchObject({ cover: '/api/playlists/p1/cover?v=5', sort: 'title' })
    pl.remember({ id: 'p2', name: 'Older answer', covers: [] })
    expect(pl.list.value[1]).toMatchObject({ cover: '', sort: 'custom' })
  })

  it('a sort is sent as a change to the playlist', async () => {
    const sent = []
    api.updatePlaylist = async (id, changes) => {
      sent.push([id, changes])
      return { data: saved({ sort: changes.sort }) }
    }
    const got = await edit.setSort('p1', 'artist')
    expect(sent).toEqual([['p1', { sort: 'artist' }]])
    expect(got.sort).toBe('artist')
    expect(usePlaylists().list.value[0].sort).toBe('artist')
  })

  it('a sort that could not be kept says so', async () => {
    api.updatePlaylist = async () => {
      throw new Error('offline')
    }
    expect(await edit.setSort('p1', 'artist')).toBeNull()
    expect(toasts.map((x) => x.m)).toEqual(['playlists.couldNotSave'])
  })

  it('a picture picked is made small here and sent', async () => {
    const sent = []
    api.setPlaylistCover = async (id, data) => {
      sent.push([id, data])
      return { data: saved({ cover: '/api/playlists/p1/cover?v=9' }) }
    }
    const photo = { name: 'photo.jpg', type: 'image/jpeg' }
    picking.next = photo
    const got = await edit.changeCover('p1')
    expect(picking.accept).toBe('image/*')
    expect(shrink.given).toEqual([photo])
    expect(sent).toEqual([['p1', 'data:image/jpeg;base64,AAAA']])
    expect(got.cover).toBe('/api/playlists/p1/cover?v=9')
    expect(usePlaylists().list.value[0].cover).toBe('/api/playlists/p1/cover?v=9')
  })

  it('the picker closed with nothing sends nothing', async () => {
    api.setPlaylistCover = vi.fn()
    expect(await edit.changeCover('p1')).toBeNull()
    expect(api.setPlaylistCover).not.toHaveBeenCalled()
    expect(toasts).toEqual([])
  })

  it('a picture that cannot be drawn is said so, and not sent', async () => {
    api.setPlaylistCover = vi.fn()
    shrink.result = null
    picking.next = { name: 'photo.heic', type: 'image/heic' }
    expect(await edit.changeCover('p1')).toBeNull()
    expect(api.setPlaylistCover).not.toHaveBeenCalled()
    expect(toasts.map((x) => x.m)).toEqual(['playlists.coverUnusable'])
  })

  it('one input is kept for every pick', async () => {
    api.setPlaylistCover = async () => ({ data: saved() })
    const before = picking.inputs
    picking.next = { name: 'a.png', type: 'image/png' }
    await edit.changeCover('p1')
    await edit.changeCover('p1')
    expect(picking.inputs - before).toBeLessThanOrEqual(1)
  })

  it('the menu offers a new picture, and taking it away only when it has one', async () => {
    const pl = usePlaylists()
    expect(pl.coverItems({ id: 'p1', cover: '' }).filter(Boolean).map((i) => i.label)).toEqual([
      'playlists.changeCover',
    ])
    const done = []
    const items = pl.coverItems({ id: 'p1', cover: '/api/playlists/p1/cover?v=9' }, (s) => done.push(s))
    expect(items.filter(Boolean).map((i) => i.label)).toEqual(['playlists.changeCover', 'playlists.removeCover'])
    api.removePlaylistCover = async (id) => ({ data: saved({ id, cover: '' }) })
    await items[1].action()
    expect(done).toHaveLength(1)
    expect(done[0].cover).toBe('')
    expect(pl.list.value[0].cover).toBe('')
  })
})
