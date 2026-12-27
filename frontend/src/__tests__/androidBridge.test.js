import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// What the interface asks of the shells for this build: a message as the
// system shows one (appNotify), and, on a phone, whether Dannify may install
// its updates. Each shell is stood in for.

function documentStub() {
  return {
    documentElement: { classList: { add: () => {} }, style: { setProperty: () => {} }, dataset: {} },
    addEventListener: () => {},
    createElement: () => ({ style: {} }),
  }
}

async function load({ search = '', android = null, pywebview = null } = {}) {
  vi.resetModules()
  const win = {
    location: { search, pathname: '/', hash: '' },
    history: { state: null, replaceState: () => {} },
    addEventListener: () => {},
    dispatchEvent: () => {},
  }
  if (android) win.DannifyAndroid = android
  if (pywebview) win.pywebview = pywebview
  vi.stubGlobal('window', win)
  vi.stubGlobal('document', documentStub())
  vi.stubGlobal('sessionStorage', { getItem: () => null, setItem: () => {} })
  vi.stubGlobal('navigator', { platform: 'Linux armv8l', userAgent: 'Android' })
  return import('../desktop/bridge.js')
}

afterEach(() => vi.unstubAllGlobals())

describe('appNotify()', () => {
  it('a browser has nothing to show it with', async () => {
    const bridge = await load()
    expect(await bridge.appNotify({ title: 'Ann', text: 'hello', tag: 'room' })).toBe(false)
  })

  it('a phone posts it on its Messages channel, with the tag that opens the room', async () => {
    const calls = []
    const android = {
      call: (name, args) => {
        calls.push([name, JSON.parse(args)])
        return name === 'android_notify_message' ? 'true' : 'null'
      },
      callAsync: () => {},
    }
    const bridge = await load({ search: '?shell=android', android })
    expect(await bridge.appNotify({ title: 'Ann', text: 'hello', tag: 'room' })).toBe(true)
    expect(calls.find(([n]) => n === 'android_notify_message')[1]).toEqual([{ title: 'Ann', text: 'hello', tag: 'room' }])
  })

  it('a phone with notifications off says it was not shown', async () => {
    const android = { call: (name) => (name === 'android_notify_message' ? 'false' : 'null'), callAsync: () => {} }
    const bridge = await load({ search: '?shell=android', android })
    expect(await bridge.appNotify({ title: 'Ann', text: 'hi' })).toBe(false)
  })

  it('nothing to say is not sent at all', async () => {
    const android = { call: vi.fn(() => 'true'), callAsync: () => {} }
    const bridge = await load({ search: '?shell=android', android })
    android.call.mockClear()
    expect(await bridge.appNotify({ title: '', text: '' })).toBe(false)
    expect(android.call).not.toHaveBeenCalledWith('android_notify_message', expect.anything())
  })

  it('a computer hands it to the desktop shell', async () => {
    const app_notify = vi.fn(async () => true)
    const pywebview = { api: { win_state: async () => ({}), app_notify } }
    const bridge = await load({ search: '?shell=desktop', pywebview })
    expect(await bridge.appNotify({ title: 'Ann', text: 'hello', tag: 'room' })).toBe(true)
    expect(app_notify).toHaveBeenCalledWith({ title: 'Ann', text: 'hello', tag: 'room' })
  })
})

describe('installPermission', () => {
  it('reads the phone’s answer and the last install’s trouble', async () => {
    const android = {
      call: (name) => (name === 'android_install_state' ? JSON.stringify({ permission: 'ask', error: 'blocked' }) : 'null'),
      callAsync: () => {},
    }
    const bridge = await load({ search: '?shell=android', android })
    expect(await bridge.installPermission.state()).toBe('ask')
    expect(await bridge.installPermission.lastError()).toBe('blocked')
  })

  it('asking waits for the person to come back from Android’s page', async () => {
    let reply = null
    const android = {
      call: () => 'null',
      callAsync: (id, name) => {
        if (name === 'android_install_allow') reply = () => window.__dannifyAndroidReply(id, true)
      },
    }
    const bridge = await load({ search: '?shell=android', android })
    const asked = bridge.installPermission.allow()
    expect(reply).toBeTypeOf('function')
    reply()
    expect(await asked).toBe(true)
  })

  it('off a phone there is nothing to allow', async () => {
    const bridge = await load()
    expect(await bridge.installPermission.state()).toBe('')
    expect(await bridge.installPermission.allow()).toBe(false)
  })
})
