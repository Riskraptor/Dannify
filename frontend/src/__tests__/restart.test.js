import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// Restarting into an update: the note left for the app that comes back, and
// what that app does with it.
const player = {
  isPlaying: { value: true },
  currentTrack: { value: { title: 'Melanin' } },
  play: vi.fn(),
}
const toasts = []
const ramps = []
vi.mock('/src/model/player', () => ({ usePlayer: () => player }))
vi.mock('/src/model/player/decks', () => ({ engine: { rampVolume: (v, s) => ramps.push([v, s]) }, audio: null }))
vi.mock('/src/model/player/sound', () => ({ applyVolume: vi.fn() }))
vi.mock('/src/model/player/session', () => ({ saveSession: vi.fn() }))
vi.mock('/src/model/toast', () => ({ toast: (msg, opts) => toasts.push({ msg, opts }) }))
vi.mock('/src/i18n', () => ({ t: (key, args) => (args ? `${key} ${JSON.stringify(args)}` : key) }))
const router = {
  currentRoute: { value: { fullPath: '/artist/abc?tab=songs' } },
  replace: vi.fn(async (to) => {
    router.currentRoute.value = { fullPath: to }
  }),
}
vi.mock('/src/router', () => ({ default: router }))
const roomState = { room: { panelOpen: false, code: '' }, openRoom: vi.fn() }
vi.mock('/src/model/room/state', () => roomState)

function memoryStorage() {
  const items = new Map()
  return {
    getItem: (k) => (items.has(k) ? items.get(k) : null),
    setItem: (k, v) => items.set(k, String(v)),
    removeItem: (k) => items.delete(k),
  }
}

let restart
beforeEach(async () => {
  vi.useFakeTimers()
  vi.resetModules()
  vi.stubGlobal('localStorage', memoryStorage())
  toasts.length = 0
  ramps.length = 0
  player.play.mockClear()
  player.isPlaying.value = true
  router.currentRoute.value = { fullPath: '/artist/abc?tab=songs' }
  router.replace.mockClear()
  Object.assign(roomState.room, { panelOpen: false, code: '' })
  roomState.openRoom.mockClear()
  restart = await import('../model/restart.js')
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function restartThrough() {
  const done = restart.restartKindly(() => true)
  await vi.advanceTimersByTimeAsync(2000)
  await done
  vi.resetModules()
  restart = await import('../model/restart.js')
}

describe('what comes back after a restart', () => {
  it('is the page it was on, query and all', async () => {
    await restartThrough()
    router.currentRoute.value = { fullPath: '/' } // the app starts on Home
    await restart.welcomeBack()
    expect(router.replace).toHaveBeenCalledWith('/artist/abc?tab=songs')
  })

  it('leaves the page alone when it is on it already', async () => {
    await restartThrough()
    await restart.welcomeBack()
    expect(router.replace).not.toHaveBeenCalled()
  })

  it('is only ever a page of this app', () => {
    expect(restart.isOwnPage('/settings?pane=about')).toBe(true)
    for (const bad of ['//evil.example/x', '/\\evil.example', 'https://evil.example', '', null, 7, `/${'x'.repeat(3000)}`]) {
      expect(restart.isOwnPage(bad), String(bad).slice(0, 30)).toBe(false)
    }
  })

  it('takes no address from a note it did not leave as a page of its own', async () => {
    localStorage.setItem('dn.afterRestart', JSON.stringify({ playing: false, when: Date.now(), page: 'https://evil.example/' }))
    await restart.welcomeBack()
    expect(router.replace).not.toHaveBeenCalled()
  })

  it('is the room’s window, when it was open on a room', async () => {
    Object.assign(roomState.room, { panelOpen: true, code: 'ABC234' })
    await restartThrough()
    await restart.welcomeBack()
    expect(roomState.openRoom).toHaveBeenCalledTimes(1)
  })

  it('is not the room’s window otherwise', async () => {
    Object.assign(roomState.room, { panelOpen: true, code: '' })
    await restartThrough()
    await restart.welcomeBack()
    expect(roomState.openRoom).not.toHaveBeenCalled()
  })

  it('is nothing at all on a start much later: the music does not begin by itself', async () => {
    await restartThrough()
    vi.setSystemTime(Date.now() + 11 * 60 * 1000)
    expect(await restart.welcomeBack()).toBe(false)
    expect(player.play).not.toHaveBeenCalled()
    expect(router.replace).not.toHaveBeenCalled()
  })
})

describe('restarting into an update', () => {
  it('fades the music, says sorry, then restarts; the next start plays on', async () => {
    const run = vi.fn(() => true)
    const done = restart.restartKindly(run)
    await vi.advanceTimersByTimeAsync(100)
    expect(restart.restarting.value).toEqual({ playing: true, title: 'Melanin' })
    expect(ramps[0][0]).toBe(0)
    expect(run).not.toHaveBeenCalled() // the screen is read first
    await vi.advanceTimersByTimeAsync(2000)
    expect(await done).toBe(true)
    expect(run).toHaveBeenCalledTimes(1)

    // The app that comes back
    vi.resetModules()
    restart = await import('../model/restart.js')
    expect(await restart.welcomeBack()).toBe(true)
    expect(player.play).toHaveBeenCalledTimes(1)
    expect(toasts[0].msg).toMatch(/^brb\.welcome[ABC] .*Melanin/)
    // Once only
    expect(await restart.welcomeBack()).toBe(false)
  })

  it('a restart that did not happen leaves everything as it was', async () => {
    const done = restart.restartKindly(() => false)
    await vi.advanceTimersByTimeAsync(2000)
    expect(await done).toBe(false)
    expect(restart.restarting.value).toBe(null)
    expect(await restart.welcomeBack()).toBe(false)
  })

  it('paused before, paused after: only a hello', async () => {
    player.isPlaying.value = false
    const done = restart.restartKindly(() => true)
    await vi.advanceTimersByTimeAsync(2000)
    await done
    expect(await restart.welcomeBack()).toBe(true)
    expect(player.play).not.toHaveBeenCalled()
    expect(toasts[0].msg).toBe('brb.welcomeIdle')
  })

  it('a note from long ago starts nothing', async () => {
    localStorage.setItem('dn.afterRestart', JSON.stringify({ playing: true, when: Date.now() - 60 * 60 * 1000 }))
    expect(await restart.welcomeBack()).toBe(false)
    expect(player.play).not.toHaveBeenCalled()
  })
})
