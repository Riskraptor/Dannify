import { describe, expect, it, beforeEach, afterEach, vi } from 'vitest'

// Your Dannify profile (model/me.js, model/profileEdit.js): a name and a
// picture kept by the app, the picture made small before it is sent; and who
// the app shows for you (model/account.js displayName/displayPhoto): the
// profile first, then the Google account. Then picking another of the
// account's channels (model/channels.js). The server and the browser's
// picture work are stand-ins.

const api = vi.hoisted(() => ({}))
const toasts = vi.hoisted(() => [])

vi.mock('/src/model/api', () => ({ default: api }))
vi.mock('/src/router', () => ({ default: { currentRoute: { value: { name: 'Home' } } } }))
vi.mock('/src/desktop/bridge', () => ({ desktop: { isApp: true } }))
vi.mock('/src/model/toast', () => ({ toast: (m, o) => toasts.push({ m, o }) }))
vi.mock('/src/model/control', () => ({ stopIfOff: () => false, sayOff: () => {}, isOff: () => false }))
vi.mock('/src/i18n', () => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k) }))
vi.mock('/src/model/connectivity', () => ({ failedForNetwork: async () => false }))

const settle = () => new Promise((r) => setTimeout(r, 0))
let server

function stand({ signedIn = false, kept = { name: '', picture: false, version: 0 } } = {}) {
  server = { kept: { ...kept }, sent: [], channel: '', channels: [], failSwitch: false }
  Object.assign(api, {
    getProfile: async () => ({ data: server.kept }),
    setProfileName: async (name) => {
      server.kept = { ...server.kept, name: name.trim() }
      return { data: server.kept }
    },
    setProfilePicture: async (data) => {
      server.sent.push(data)
      if (server.refuse) {
        const err = new Error('refused')
        err.response = { status: server.refuse }
        throw err
      }
      server.kept = { ...server.kept, picture: true, version: 7 }
      return { data: server.kept }
    },
    removeProfilePicture: async () => {
      server.kept = { ...server.kept, picture: false, version: 0 }
      return { data: server.kept }
    },
    profilePictureURL: (v) => `/api/profile/picture?v=${v}`,
    getAccount: async () => ({
      data: {
        signed_in: signedIn,
        profile: signedIn ? { name: server.channel ? 'Brand Music' : 'David Otieno', photo: 'https://yt3/p' } : {},
        channel: server.channel,
      },
    }),
    getLocalLikes: async () => ({ data: { songs: [] } }),
    getLikedSongs: async () => ({ data: { songs: [] } }),
    getLibraryPlaylists: async () => ({ data: { playlists: [] } }),
    getFollowing: async () => ({ data: { artists: [] } }),
    getChannels: async () => ({ data: { channels: server.channels, current: server.channel } }),
    setChannel: async (id) => {
      if (server.failSwitch) throw new Error('not_switched')
      server.channel = id
      return { data: {} }
    },
  })
}

async function load(options) {
  stand(options)
  vi.resetModules()
  const me = await import('/src/model/me')
  const account = await import('/src/model/account')
  const picture = await import('/src/model/profileEdit')
  const channels = await import('/src/model/channels')
  await settle()
  await settle()
  return { me, account, picture, channels }
}

const realFileReader = globalThis.FileReader
const realWindow = globalThis.window
beforeEach(() => {
  toasts.length = 0
  // What the browser reads a file with, as a data URL.
  globalThis.FileReader = class {
    readAsDataURL(file) {
      this.result = `data:${file.type};base64,QUJD`
      setTimeout(() => this.onload(), 0)
    }
  }
  globalThis.window = { addEventListener: () => {}, dispatchEvent: vi.fn() }
})
afterEach(() => {
  globalThis.FileReader = realFileReader
  globalThis.window = realWindow
})

describe('the profile', () => {
  it('is read at the start and its name kept', async () => {
    const { me, picture } = await load({ kept: { name: 'Wanjiru', picture: false, version: 0 } })
    const profile = { ...me.useMe(), ...picture }
    expect(profile.name.value).toBe('Wanjiru')
    await profile.setName('  Wanjiru K ')
    expect(profile.name.value).toBe('Wanjiru K')
  })

  it('a picture is sent, and its address changes with it', async () => {
    const { me, picture } = await load()
    const profile = { ...me.useMe(), ...picture }
    expect(profile.pictureUrl.value).toBe('')
    // A browser that cannot draw it (no canvas here): sent as it is, small enough.
    await profile.setPicture(new Blob(['x'], { type: 'image/png' }))
    expect(server.sent).toEqual(['data:image/png;base64,QUJD'])
    expect(profile.pictureUrl.value).toBe('/api/profile/picture?v=7')
    await profile.removePicture()
    expect(profile.pictureUrl.value).toBe('')
  })

  it('what is not a picture, or too big to send as it is, is never sent', async () => {
    const { me, picture } = await load()
    const profile = { ...me.useMe(), ...picture }
    await expect(profile.setPicture(new Blob(['x'], { type: 'application/pdf' }))).rejects.toThrow('type')
    const huge = { type: 'image/heic', size: picture.PICTURE_MAX + 1 }
    await expect(profile.setPicture(huge)).rejects.toThrow('big')
    expect(server.sent).toEqual([])
  })

  it('the server refusing it says why', async () => {
    const { me, picture } = await load()
    const profile = { ...me.useMe(), ...picture }
    server.refuse = 413
    await expect(profile.setPicture(new Blob(['x'], { type: 'image/jpeg' }))).rejects.toThrow('big')
    server.refuse = 415
    await expect(profile.setPicture(new Blob(['x'], { type: 'image/jpeg' }))).rejects.toThrow('type')
  })

  it('the square is cut from the middle, no bigger than it needs to be', async () => {
    const { picture } = await load()
    expect(picture.squareOf(4000, 3000)).toEqual({ sx: 500, sy: 0, edge: 3000, out: picture.SIDE })
    expect(picture.squareOf(200, 300)).toEqual({ sx: 0, sy: 50, edge: 200, out: 200 })
  })
})

describe('who the app shows for you', () => {
  it('signed out: the profile, or nothing', async () => {
    const { account, picture } = await load()
    const a = account.useAccount()
    expect(a.displayName.value).toBe('')
    expect(a.displayPhoto.value).toBe('')
    await picture.setName('Dan')
    expect(a.displayName.value).toBe('Dan')
  })

  it('signed in: the profile first, the Google account standing in until it has its own', async () => {
    const { account, picture } = await load({ signedIn: true })
    const a = account.useAccount()
    expect(a.displayName.value).toBe('David Otieno')
    expect(a.displayPhoto.value).toBe('https://yt3/p')
    await picture.setName('Dave')
    await picture.setPicture(new Blob(['x'], { type: 'image/png' }))
    expect(a.displayName.value).toBe('Dave')
    expect(a.displayPhoto.value).toBe('/api/profile/picture?v=7')
  })
})

describe('the account’s channels', () => {
  it('signed out there are none to pick', async () => {
    const { channels } = await load()
    expect(await channels.loadChannels()).toEqual([])
  })

  it('picking one switches, and everything is the new channel’s', async () => {
    const { account, channels } = await load({ signedIn: true })
    const a = account.useAccount()
    server.channels = [{ id: '', name: 'David Otieno' }, { id: '112233445566778899001', name: 'Brand Music' }]
    expect((await channels.loadChannels()).map((c) => c.name)).toEqual(['David Otieno', 'Brand Music'])
    expect(await channels.switchChannel('112233445566778899001')).toBe(true)
    expect(a.channel.value).toBe('112233445566778899001')
    expect(a.profile.value.name).toBe('Brand Music')
    expect(globalThis.window.dispatchEvent).toHaveBeenCalled()
    expect(toasts.map((x) => x.m)).toEqual(['profile.channelSwitched {"name":"Brand Music"}'])
  })

  it('a switch that did not go through changes nothing, and says so', async () => {
    const { account, channels } = await load({ signedIn: true })
    const a = account.useAccount()
    server.failSwitch = true
    expect(await channels.switchChannel('112233445566778899001')).toBe(false)
    expect(a.channel.value).toBe('')
    expect(a.profile.value.name).toBe('David Otieno')
    expect(toasts.map((x) => x.m)).toEqual(['profile.channelFailed'])
  })
})
