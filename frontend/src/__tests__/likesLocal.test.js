import { describe, expect, it, beforeEach, vi } from 'vitest'
import { ref } from 'vue'

// The heart without a Google account (model/account.js): signed out a like
// is kept in Dannify, at once and with no "sign in" in the way; signed in it
// goes to YouTube Music and is kept here too; Liked Songs is the two
// together, once each; a failure puts back what was pressed. The server, the
// router and the owner's switches are stand-ins.

const api = vi.hoisted(() => ({}))
const toasts = vi.hoisted(() => [])
const owner = vi.hoisted(() => ({ off: false }))
const route = vi.hoisted(() => ({ name: 'Home' }))

vi.mock('/src/model/api', () => ({ default: api }))
vi.mock('/src/router', () => ({ default: { currentRoute: { value: route } } }))
vi.mock('/src/desktop/bridge', () => ({ desktop: { isApp: true } }))
vi.mock('/src/model/toast', () => ({ toast: (m, o) => toasts.push({ m, o }) }))
vi.mock('/src/model/control', () => ({
  stopIfOff: () => owner.off,
  sayOff: () => {},
  isOff: () => owner.off,
}))
vi.mock('/src/i18n', () => ({ t: (k) => k }))
vi.mock('/src/model/connectivity', () => ({ failedForNetwork: async () => false }))
vi.mock('/src/model/me', () => ({ useMe: () => ({ name: ref(''), pictureUrl: ref('') }) }))

const song = (i, extra = {}) => ({ video_id: `vid${String(i).padStart(8, '0')}`, name: `Song ${i}`, artists: ['Bien'], ...extra })
const settle = () => new Promise((r) => setTimeout(r, 0))

let server
function stand(signedIn, { local = [], yt = [] } = {}) {
  server = { local: [...local], yt: [...yt], rated: [], kept: [], failRate: false, failKeep: false }
  Object.assign(api, {
    getAccount: async () => ({ data: { signed_in: signedIn, profile: signedIn ? { name: 'David' } : {}, channel: '' } }),
    getLocalLikes: async () => ({ data: { songs: server.local } }),
    getLikedSongs: async () => ({ data: { songs: server.yt } }),
    getLibraryPlaylists: async () => ({ data: { playlists: [] } }),
    getFollowing: async () => ({ data: { artists: [] } }),
    rateSong: async (id, liked) => {
      if (server.failRate) throw new Error('offline')
      server.rated.push([id, liked])
      return { data: {} }
    },
    setLocalLike: async (s, liked) => {
      if (server.failKeep) throw new Error('disk')
      server.kept.push([s.video_id, liked])
      // As the server keeps it: one shape, whatever was sent (likes.clean_song).
      const song = { video_id: s.video_id, song_id: s.video_id, name: s.name || s.title, cover_url: s.cover_url || s.cover || '' }
      return { data: liked ? { video_id: s.video_id, liked, song } : { video_id: s.video_id, liked } }
    },
  })
}

async function load(signedIn, lists) {
  stand(signedIn, lists)
  vi.resetModules()
  const mod = await import('/src/model/account')
  await settle()
  await settle()
  return mod
}

beforeEach(() => {
  toasts.length = 0
  owner.off = false
  route.name = 'Home'
})

describe('signed out', () => {
  it('a like is kept here, at once, with no sign-in in the way', async () => {
    const { useAccount } = await load(false)
    const account = useAccount()
    const pressed = account.toggleLike(song(1))
    // At once: before the server has answered.
    expect(account.isLiked('vid00000001')).toBe(true)
    expect(await pressed).toBe(true)
    expect(server.kept).toEqual([['vid00000001', true]])
    expect(server.rated).toEqual([])
    expect(toasts).toEqual([])
    expect(account.liked.value.map((s) => s.name)).toEqual(['Song 1'])
  })

  it('Liked Songs is the songs liked here, and unliking takes one away', async () => {
    const { useAccount } = await load(false, { local: [song(2), song(1)] })
    const account = useAccount()
    expect(account.liked.value.map((s) => s.video_id)).toEqual(['vid00000002', 'vid00000001'])
    expect(account.likedLoaded.value).toBe(true)
    await account.toggleLike(song(2))
    expect(account.isLiked('vid00000002')).toBe(false)
    expect(server.kept).toEqual([['vid00000002', false]])
  })

  it('a like that could not be kept is put back, and said', async () => {
    const { useAccount } = await load(false, { local: [song(1)] })
    const account = useAccount()
    server.failKeep = true
    expect(await account.toggleLike(song(2))).toBe(false)
    expect(account.isLiked('vid00000002')).toBe(false)
    expect(await account.toggleLike(song(1))).toBe(false)
    expect(account.isLiked('vid00000001')).toBe(true)
    expect(toasts.map((x) => x.m)).toEqual(['account.likeFailed', 'account.likeFailed'])
  })

  it('a song with nothing to play it by cannot be liked', async () => {
    const { useAccount } = await load(false)
    expect(await useAccount().toggleLike({ name: 'no id' })).toBe(false)
    expect(server.kept).toEqual([])
  })
})

describe('signed in', () => {
  it('a like goes to YouTube Music and is kept here too', async () => {
    const { useAccount } = await load(true)
    const account = useAccount()
    await account.toggleLike(song(1))
    await settle()
    expect(server.rated).toEqual([['vid00000001', true]])
    expect(server.kept).toEqual([['vid00000001', true]])
    expect(account.isLiked('vid00000001')).toBe(true)
  })

  it('Liked Songs is YouTube’s, then any liked only here, each once', async () => {
    const { useAccount } = await load(true, { yt: [song(1), song(2)], local: [song(3), song(2)] })
    const account = useAccount()
    expect(account.liked.value.map((s) => s.video_id)).toEqual(['vid00000001', 'vid00000002', 'vid00000003'])
    for (const i of [1, 2, 3]) expect(account.isLiked(`vid0000000${i}`)).toBe(true)
  })

  it('YouTube refusing puts the heart back, here as well', async () => {
    const { useAccount } = await load(true, { yt: [song(1)], local: [song(1)] })
    const account = useAccount()
    server.failRate = true
    expect(await account.toggleLike(song(1))).toBe(false)
    expect(account.isLiked('vid00000001')).toBe(true)
    expect(account.liked.value.map((s) => s.video_id)).toEqual(['vid00000001'])
    expect(server.kept).toEqual([])
    expect(toasts.map((x) => x.m)).toEqual(['account.likeFailed'])
  })

  it('the copy kept here failing does not take back what YouTube has', async () => {
    const { useAccount } = await load(true)
    const account = useAccount()
    server.failKeep = true
    expect(await account.toggleLike(song(1))).toBe(true)
    await settle()
    expect(account.isLiked('vid00000001')).toBe(true)
    expect(toasts).toEqual([])
  })

  it('with the account switched off by the owner, a like stays here only', async () => {
    const { useAccount } = await load(true, { yt: [song(1)] })
    const account = useAccount()
    owner.off = true
    expect(await account.toggleLike(song(2))).toBe(true)
    expect(server.rated).toEqual([])
    expect(server.kept).toEqual([['vid00000002', true]])
    // One on YouTube cannot be taken back there: left as it is.
    expect(await account.toggleLike(song(1))).toBe(false)
    expect(account.isLiked('vid00000001')).toBe(true)
  })

  it('unliking on Liked Songs offers it back', async () => {
    const { useAccount } = await load(true, { yt: [song(1)] })
    route.name = 'Liked'
    await useAccount().toggleLike(song(1))
    expect(toasts.map((x) => x.m)).toEqual(['account.removedFromLiked'])
  })
})

describe('after signing out', () => {
  it('the songs liked here while signed in are still liked', async () => {
    // Liked while signed in: on YouTube and here.
    let mod = await load(true, { yt: [song(9)] })
    await mod.useAccount().toggleLike(song(1))
    await settle()
    const keptHere = server.kept.filter(([, on]) => on).map(([id]) => song(Number(id.slice(3))))
    // The next start, signed out, with what was kept.
    mod = await load(false, { local: keptHere })
    const account = mod.useAccount()
    expect(account.isLiked('vid00000001')).toBe(true)
    // Liked on YouTube elsewhere, never here: YouTube's to show.
    expect(account.isLiked('vid00000009')).toBe(false)
  })
})

describe('a song as it is kept', () => {
  it('whatever was holding it, Liked Songs shows it as the server kept it', async () => {
    const { useAccount } = await load(false, { local: [song(1)] })
    const account = useAccount()
    // A player track: title and cover, not name and cover_url.
    await account.toggleLike({ song_id: 'QtrUp3-HLkw', title: 'Inauma', artist: 'Bien', cover: '/cover?x' })
    const first = account.liked.value[0]
    expect(first).toEqual({ video_id: 'QtrUp3-HLkw', song_id: 'QtrUp3-HLkw', name: 'Inauma', cover_url: '/cover?x' })
    expect(account.liked.value.map((s) => s.video_id)).toEqual(['QtrUp3-HLkw', 'vid00000001'])
  })

  it('merging keeps YouTube’s order and adds only what it lacks', async () => {
    const { mergeLiked } = await load(false)
    const yt = [song(1), song(2)]
    expect(mergeLiked(yt, [song(2)], true)).toBe(yt)
    expect(mergeLiked(yt, [song(3)], false).map((s) => s.name)).toEqual(['Song 3'])
    expect(mergeLiked([], [song(3), { name: 'no id' }], true).map((s) => s.name)).toEqual(['Song 3'])
  })
})
