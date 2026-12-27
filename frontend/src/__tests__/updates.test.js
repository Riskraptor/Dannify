import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { isBigRelease } from '/src/model/occasions'

// The updates model talks to the backend and the desktop shell; both are
// stood in for here, so what is tested is the state the interface binds to.
const api = {
  checkForUpdate: vi.fn(),
  downloadUpdate: vi.fn(),
  updateStatus: vi.fn(),
  acknowledgeUpdate: vi.fn(() => Promise.resolve({})),
  discardUpdate: vi.fn(() => Promise.resolve({})),
}
const desktop = {
  restart: vi.fn(() => true),
  installUpdate: vi.fn(() => Promise.resolve(true)),
  stageUpdate: vi.fn(),
  clearStagedUpdate: vi.fn(),
  openExternal: vi.fn(),
  platform: { value: 'windows' },
  isAndroid: false,
}
// A phone's: whether Dannify may install its updates, and why the last
// install did not happen.
const phone = { permission: 'on', allowed: true, error: '' }
const installPermission = {
  state: vi.fn(async () => phone.permission),
  allow: vi.fn(async () => phone.allowed),
  lastError: vi.fn(async () => phone.error),
}
const updateNotice = { found: vi.fn(), words: vi.fn() }
const told = []
vi.mock('/src/model/notify', () => ({ notifyAway: async (opts) => (told.push(opts), 'app') }))
const toasts = []

vi.mock('/src/model/api', () => ({ default: api }))
vi.mock('/src/desktop/bridge', () => ({ desktop, installPermission, updateNotice }))
vi.mock('/src/model/toast', () => ({ toast: (msg, opts) => toasts.push({ msg, opts }) }))
vi.mock('/src/model/dialog', () => ({ alertDialog: vi.fn(), confirmDialog: vi.fn(() => true) }))
vi.mock('/src/i18n', async () => {
  const { ref } = await import('vue')
  return {
    t: (key, args) => (args ? `${key} ${JSON.stringify(args)}` : key),
    currentLocale: ref('en'),
  }
})
vi.mock('/src/model/player', () => ({ usePlayer: () => ({ isPlaying: { value: false } }) }))
// The owner's state is control.js's, which asks the server itself; the
// updates model reads each answer it hears (onLive).
const live = { listeners: [], checkNow: vi.fn(async () => true) }
function hear(data) {
  for (const listener of live.listeners) listener(data)
}
vi.mock('/src/model/control', async () => {
  const { ref } = await import('vue')
  return {
    paused: ref(null),
    onLive: (fn) => live.listeners.push(fn),
    checkNow: (...a) => live.checkNow(...a),
  }
})
// The kind restart (a screen, the music fading) has tests of its own.
vi.mock('/src/model/restart', () => ({ restartKindly: (run) => run() }))

// The tests run in Node: no window, no localStorage. The model only starts
// its timers when there is a window, which is what the restart tests need.
function memoryStorage() {
  const items = new Map()
  return {
    getItem: (k) => (items.has(k) ? items.get(k) : null),
    setItem: (k, v) => items.set(k, String(v)),
    removeItem: (k) => items.delete(k),
    clear: () => items.clear(),
  }
}

let updates
beforeEach(async () => {
  vi.useFakeTimers()
  vi.resetModules()
  vi.stubGlobal('localStorage', memoryStorage())
  vi.stubGlobal('window', { addEventListener: () => {} })
  toasts.length = 0
  told.length = 0
  live.listeners.length = 0
  for (const fn of Object.values(api)) fn.mockClear()
  for (const fn of Object.values(desktop)) if (typeof fn.mockClear === 'function') fn.mockClear()
  desktop.platform.value = 'windows'
  desktop.isAndroid = false
  Object.assign(phone, { permission: 'on', allowed: true, error: '' })
  for (const fn of Object.values(installPermission)) fn.mockClear()
  api.updateStatus.mockResolvedValue({ data: {} })
  api.checkForUpdate.mockResolvedValue({ data: {} })
  updates = (await import('../model/updates.js')).useUpdates()
})
afterEach(() => {
  vi.clearAllTimers()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const release = {
  available: true,
  version: '4.7.0',
  current: '4.6.2',
  package_url: 'https://github.com/x/package-4.7.0.zip',
  download_url: 'https://github.com/x/Dannify-Setup-4.7.0.exe',
}

describe('check()', () => {
  it('reports an available update', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    await updates.check(true)
    expect(updates.available.value).toBe(true)
    expect(updates.checkedOk.value).toBe(true)
  })

  it('a failed check is not "up to date"', async () => {
    api.checkForUpdate.mockResolvedValue({ data: { error: 'rate_limited' } })
    await updates.check(true)
    expect(updates.available.value).toBe(false)
    expect(updates.checkedOk.value).toBe(false)
    expect(updates.lastError.value).toBe('rate_limited')
  })

  it('keeps a prepared update visible when the same version is found again', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    await updates.check(true)
    api.downloadUpdate.mockResolvedValue({ data: { path: 'staged', kind: 'staged' } })
    expect(await updates.download({ quiet: true })).toBe(true)
    api.checkForUpdate.mockResolvedValue({ data: { ...release, available: false } })
    await updates.check(true)
    expect(updates.available.value).toBe(true)
    expect(updates.ready.value).toBe(true)
  })
})

describe('download() and install()', () => {
  it('a staged update restarts into it', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    await updates.check(true)
    api.downloadUpdate.mockResolvedValue({ data: { path: 'staged', kind: 'staged' } })
    await updates.download()
    await updates.install()
    expect(desktop.restart).toHaveBeenCalledTimes(1)
    expect(desktop.stageUpdate).not.toHaveBeenCalled()
  })

  it('a downloaded installer is handed to the shell for the next exit', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    await updates.check(true)
    api.downloadUpdate.mockResolvedValue({ data: { path: 'C:/d/Dannify-Setup-4.7.0.exe', kind: 'installer' } })
    await updates.download()
    expect(desktop.stageUpdate).toHaveBeenCalledWith('C:/d/Dannify-Setup-4.7.0.exe')
  })

  it('a refused download (a bad signature, say) leaves nothing ready', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    await updates.check(true)
    api.downloadUpdate.mockRejectedValue(new Error('502'))
    expect(await updates.download({ quiet: true })).toBe(false)
    expect(updates.ready.value).toBe(false)
    expect(toasts).toHaveLength(0) // quiet: retried later, not shouted about
  })

  it('skipping a version hides it and drops one already waiting', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    await updates.check(true)
    api.downloadUpdate.mockResolvedValue({ data: { path: 'staged', kind: 'staged' } })
    await updates.download()
    updates.skipVersion()
    expect(updates.available.value).toBe(false)
    expect(api.discardUpdate).toHaveBeenCalled()
  })
})

describe('after a restart', () => {
  it('says once when an update had to be rolled back', async () => {
    api.updateStatus.mockResolvedValue({
      data: { rolled_back: { version: '4.7.0', running: '4.6.2' } },
    })
    await vi.advanceTimersByTimeAsync(2600)
    const shown = toasts.filter((x) => x.msg.startsWith('update.rolledBack'))
    expect(shown).toHaveLength(1)
    expect(shown[0].msg).toContain('4.7.0')
    expect(shown[0].msg).toContain('4.6.2')
    expect(shown[0].opts.tone).toBe('error')
  })

  it('announces a fix release once, in a line, and acknowledges it', async () => {
    api.updateStatus.mockResolvedValue({
      data: { just_updated: { version: '4.7.1', notes: '- Faster' } },
    })
    await vi.advanceTimersByTimeAsync(2600)
    expect(toasts.some((x) => x.msg.startsWith('update.updatedToast'))).toBe(true)
    expect((await import('../model/updates.js')).whatsNew.value).toBe(null)
    expect(api.acknowledgeUpdate).toHaveBeenCalledTimes(1)
  })

  it('welcomes a release with something new in it: What’s new opens as a celebration', async () => {
    api.updateStatus.mockResolvedValue({
      data: { just_updated: { version: '4.8.0', notes: '- New: Special days' } },
    })
    await vi.advanceTimersByTimeAsync(2600)
    expect((await import('../model/updates.js')).whatsNew.value).toEqual({ version: '4.8.0', notes: '- New: Special days', celebrate: true })
    expect(toasts.some((x) => x.msg.startsWith('update.updatedToast'))).toBe(false)
    expect(api.acknowledgeUpdate).toHaveBeenCalledTimes(1)
  })

  it('a fix with notes is still told in a line', async () => {
    api.updateStatus.mockResolvedValue({
      data: { just_updated: { version: '4.8.1', notes: '- Fixed: something' } },
    })
    await vi.advanceTimersByTimeAsync(2600)
    expect((await import('../model/updates.js')).whatsNew.value).toBe(null)
    expect(toasts.some((x) => x.msg.startsWith('update.updatedToast'))).toBe(true)
  })

  it('says nothing when there is nothing to say', async () => {
    await vi.advanceTimersByTimeAsync(2600)
    expect(toasts).toHaveLength(0)
  })
})

describe('a copy that cannot update itself', () => {
  const manual = { ...release, self_update: false, url: 'https://example.com/releases/4.7.0' }

  it('offers the download page instead of downloading', async () => {
    api.checkForUpdate.mockResolvedValue({ data: manual })
    await updates.check(true)
    expect(updates.manual.value).toBe(true)
    expect(await updates.downloadAndInstall()).toBe(false)
    expect(desktop.openExternal).toHaveBeenCalledWith('https://example.com/releases/4.7.0')
    expect(api.downloadUpdate).not.toHaveBeenCalled()
  })

  it('falls back to the product page when the release names no page', async () => {
    api.checkForUpdate.mockResolvedValue({ data: { ...manual, url: '', site_url: 'https://dannify.example' } })
    await updates.check(true)
    await updates.download()
    expect(desktop.openExternal).toHaveBeenCalledWith('https://dannify.example')
  })

  it('never fetches one in the background', async () => {
    api.checkForUpdate.mockResolvedValue({ data: manual })
    await updates.check(true)
    await vi.advanceTimersByTimeAsync(5 * 60_000)
    expect(api.downloadUpdate).not.toHaveBeenCalled()
    expect(desktop.openExternal).not.toHaveBeenCalled()
  })

  it('believes the backend when it turns a download down as manual', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    await updates.check(true)
    api.downloadUpdate.mockRejectedValue({ response: { status: 409, data: { detail: 'manual_update' } } })
    expect(await updates.downloadAndInstall()).toBe(false)
    expect(desktop.openExternal).toHaveBeenCalledTimes(1)
    expect(toasts).toHaveLength(0) // not a failure: there is somewhere to go
    expect(updates.manual.value).toBe(true)
    await updates.downloadAndInstall()
    expect(api.downloadUpdate).toHaveBeenCalledTimes(1)
    expect(desktop.openExternal).toHaveBeenCalledTimes(2)
  })

  it('a background attempt turned down that way stops trying, quietly', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    api.downloadUpdate.mockRejectedValue({ response: { status: 409, data: { detail: 'manual_update' } } })
    await updates.check(true)
    await vi.advanceTimersByTimeAsync(30_000 + 10 * 60_000)
    expect(api.downloadUpdate).toHaveBeenCalledTimes(1)
    expect(desktop.openExternal).not.toHaveBeenCalled()
    expect(updates.manual.value).toBe(true)
  })
})

describe('installing on each system', () => {
  async function prepared(data) {
    api.checkForUpdate.mockResolvedValue({ data: { ...release, ...data } })
    await updates.check(true)
    api.downloadUpdate.mockResolvedValue({ data: { path: '/tmp/update', kind: 'installer' } })
    expect(await updates.download({ quiet: true })).toBe(true)
    // The stand-in outlives each test's fresh copy of the model.
    const confirm = (await import('/src/model/dialog')).confirmDialog
    confirm.mockClear()
    return confirm
  }

  it('Windows restarts into it without asking, as before', async () => {
    const confirm = await prepared({})
    await updates.downloadAndInstall()
    expect(confirm).not.toHaveBeenCalled()
    expect(desktop.installUpdate).toHaveBeenCalledWith('/tmp/update')
  })

  it('Linux says first that it will ask for the password', async () => {
    desktop.platform.value = 'linux'
    const confirm = await prepared({ installer_kind: 'installer-linux-deb-amd64', self_update: true })
    await updates.downloadAndInstall()
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(confirm.mock.calls[0][0].message).toBe('update.installMessageLinux')
    expect(desktop.installUpdate).toHaveBeenCalledWith('/tmp/update')
  })

  it('macOS says it will reopen as the new version', async () => {
    desktop.platform.value = 'macos'
    const confirm = await prepared({ installer_kind: 'app-macos-zip-arm64', self_update: true })
    await updates.downloadAndInstall()
    expect(confirm.mock.calls[0][0].message).toBe('update.installMessageMac')
  })

  it('the release kind wins over a guess about the system', async () => {
    const confirm = await prepared({ installer_kind: 'installer-linux-deb-arm64', self_update: true })
    await updates.downloadAndInstall()
    expect(confirm.mock.calls[0][0].message).toBe('update.installMessageLinux')
  })

  it('nothing is installed when the question is turned down', async () => {
    desktop.platform.value = 'linux'
    const confirm = await prepared({ installer_kind: 'installer-linux-deb-amd64', self_update: true })
    confirm.mockResolvedValueOnce(false)
    expect(await updates.downloadAndInstall()).toBe(false)
    expect(desktop.installUpdate).not.toHaveBeenCalled()
  })
})

describe('fixes that cannot wait', () => {
  it('says a fix build as the release it puts right', async () => {
    const { versionLabel } = await import('../model/updates.js')
    expect(versionLabel('4.15.0.1')).toBe('update.fixLabel {"version":"4.15.0","n":1}')
    expect(versionLabel('4.15.0')).toBe('4.15.0')
    expect(versionLabel('4.15.0.0')).toBe('4.15.0.0')
  })

  it('an important fix is looked for at once, and offered plainly', async () => {
    const { confirmDialog } = await import('/src/model/dialog')
    confirmDialog.mockClear()
    api.checkForUpdate.mockResolvedValue({
      data: { available: true, version: '4.15.0.1', package_url: 'p', self_update: true },
    })
    api.downloadUpdate.mockResolvedValue({ data: { path: 'staged', kind: 'staged' } })
    hear({ emergency: { version: '4.15.0.1', notes: { en: 'Songs play again' } } })
    await vi.advanceTimersByTimeAsync(10)
    expect(api.checkForUpdate).toHaveBeenCalledWith(true)
    expect(confirmDialog).toHaveBeenCalledTimes(1)
    expect(confirmDialog.mock.calls[0][0].message).toBe('Songs play again')
    await vi.advanceTimersByTimeAsync(10)
    expect(api.downloadUpdate).toHaveBeenCalled()
  })

  it('a notice is said once', async () => {
    for (let i = 0; i < 5; i++) {
      hear({ notice: { id: 'outage-1', text: { en: 'YouTube is down' } } })
      await vi.advanceTimersByTimeAsync(5000)
    }
    expect(toasts.filter((x) => x.msg === 'YouTube is down')).toHaveLength(1)
  })

  it('answers every few seconds do not each look for an update', async () => {
    api.checkForUpdate.mockResolvedValue({ data: { available: false, current: '4.16.0', version: '4.16.0' } })
    for (let i = 0; i < 12; i++) {
      hear({ required: { version: '4.17.0', notes: {} } })
      await vi.advanceTimersByTimeAsync(5000)
    }
    // Once at once, then once more two minutes on.
    expect(api.checkForUpdate.mock.calls.filter(([force]) => force === true)).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(60_000)
    hear({ required: { version: '4.17.0', notes: {} } })
    await vi.advanceTimersByTimeAsync(10)
    expect(api.checkForUpdate.mock.calls.filter(([force]) => force === true)).toHaveLength(2)
    // A new version required is looked for at once.
    hear({ required: { version: '4.18.0', notes: {} } })
    await vi.advanceTimersByTimeAsync(10)
    expect(api.checkForUpdate.mock.calls.filter(([force]) => force === true)).toHaveLength(3)
  })
})

describe('a check that was not answered', () => {
  it('is never said to be up to date', async () => {
    // Up to 4.14.1, GitHub refusing the check (60 an hour per address) read
    // "Dannify is up to date" while About said it could not check.
    api.checkForUpdate.mockResolvedValue({ data: { available: false, current: '4.14.1', error: 'rate_limited' } })
    await updates.check(true, { quiet: false })
    expect(toasts.map((x) => x.msg)).toEqual(['update.checkFailedLater'])
    expect(updates.lastError.value).toBe('rate_limited')
    api.checkForUpdate.mockResolvedValue({ data: { available: false, current: '4.15.0', error: '' } })
    await updates.check(true, { quiet: false })
    expect(toasts[1].msg.startsWith('update.upToDate')).toBe(true)
  })
})

describe('how fast, and how long is left', () => {
  it('reads speed and time left from the bytes so far, calmly', async () => {
    const { rateMeter } = await import('../model/updates.js')
    const meter = rateMeter()
    expect(meter.add(0, 10_000_000, 0)).toEqual({ rate: 0, left: null })
    const first = meter.add(1_000_000, 10_000_000, 1000)
    expect(first.rate).toBe(1_000_000)
    expect(first.left).toBe(9)
    // Twice as fast for a second: smoothed, not jumped to.
    const second = meter.add(3_000_000, 10_000_000, 2000)
    expect(second.rate).toBeGreaterThan(1_000_000)
    expect(second.rate).toBeLessThan(2_000_000)
    // Samples closer together than that are not counted on their own.
    expect(meter.add(3_100_000, 10_000_000, 2100).rate).toBe(second.rate)
  })

  it('a download under way shows them', async () => {
    let send = null
    vi.stubGlobal('window', { addEventListener: (name, fn) => name === 'dannify:update-progress' && (send = fn) })
    vi.resetModules()
    const fresh = (await import('../model/updates.js')).useUpdates()
    vi.setSystemTime(10_000)
    send({ detail: { progress: 10, stage: 'downloading', done: 1_000_000, total: 20_000_000 } })
    vi.setSystemTime(12_000)
    send({ detail: { progress: 20, stage: 'downloading', done: 3_000_000, total: 20_000_000 } })
    expect(fresh.speed.value).toBe(1_000_000)
    expect(fresh.left.value).toBe(17)
    expect(fresh.bytes.value).toEqual({ done: 3_000_000, total: 20_000_000 })
  })
})

describe('where updates stand, in one word', () => {
  it('goes from checking to available to failed, and tries again', async () => {
    let answer
    api.checkForUpdate.mockReturnValue(new Promise((resolve) => (answer = resolve)))
    const looking = updates.check(true)
    expect(updates.phase.value).toBe('checking')
    answer({ data: release })
    await looking
    expect(updates.phase.value).toBe('available')
    api.downloadUpdate.mockRejectedValueOnce(new Error('offline'))
    expect(await updates.download({ quiet: true })).toBe(false)
    expect(updates.phase.value).toBe('failed')
    expect(updates.failure.value).toEqual({ kind: 'download' })
    api.downloadUpdate.mockResolvedValue({ data: { path: 'staged', kind: 'staged' } })
    await updates.retry()
    expect(updates.failure.value).toBe(null)
    expect(desktop.restart).toHaveBeenCalled()
  })

  it('is up to date only after an answer', async () => {
    expect(updates.phase.value).toBe('unknown')
    api.checkForUpdate.mockResolvedValue({ data: { available: false, current: '4.18.0' } })
    await updates.check(true)
    expect(updates.phase.value).toBe('current')
  })
})

describe('installing on a phone', () => {
  const apk = { ...release, installer_kind: 'app-android-apk-arm64', self_update: true }
  async function ready() {
    desktop.isAndroid = true
    desktop.platform.value = 'android'
    api.checkForUpdate.mockResolvedValue({ data: apk })
    await updates.check(true)
    api.downloadUpdate.mockResolvedValue({ data: { path: '/data/updates/android-Dannify-4.7.0-arm64.apk', kind: 'installer' } })
    expect(await updates.download({ quiet: true })).toBe(true)
    expect(updates.phase.value).toBe('ready')
  }

  it('asks Android to allow it first, and stops there when it is not', async () => {
    await ready()
    phone.permission = 'ask'
    phone.allowed = false
    expect(await updates.install({ ask: false })).toBe(false)
    expect(installPermission.allow).toHaveBeenCalledTimes(1)
    expect(desktop.installUpdate).not.toHaveBeenCalled()
    expect(updates.failure.value).toEqual({ kind: 'install', reason: 'permission' })
    // Allowed this time: on to the install.
    phone.allowed = true
    desktop.installUpdate.mockResolvedValueOnce(true)
    expect(await updates.retry()).toBe(true)
    expect(desktop.installUpdate).toHaveBeenCalledTimes(1)
  })

  it('keeps no note to carry on with once Android has answered', async () => {
    await ready()
    phone.permission = 'ask'
    phone.allowed = true
    await updates.install({ ask: false })
    const { takeInstallAfterAllow } = await import('../model/updates.js')
    expect(takeInstallAfterAllow()).toBe(false)
  })

  it('carries on after Android closed Dannify on its page, once and soon after', async () => {
    localStorage.setItem('dn.installAfterAllow', JSON.stringify({ version: '4.7.0', at: Date.now() }))
    const { takeInstallAfterAllow } = await import('../model/updates.js')
    expect(takeInstallAfterAllow()).toBe(true)
    expect(takeInstallAfterAllow()).toBe(false)
    localStorage.setItem('dn.installAfterAllow', JSON.stringify({ version: '4.7.0', at: Date.now() - 60 * 60 * 1000 }))
    expect(takeInstallAfterAllow()).toBe(false)
  })

  it('says why it was stopped: Play Protect', async () => {
    await ready()
    desktop.installUpdate.mockResolvedValueOnce(false)
    phone.error = 'blocked'
    expect(await updates.install({ ask: false })).toBe(false)
    expect(updates.failure.value).toEqual({ kind: 'install', reason: 'blocked' })
    expect(updates.phase.value).toBe('failed')
  })

  it('a confirmation turned down is a choice, not a failure', async () => {
    await ready()
    desktop.installUpdate.mockResolvedValueOnce(false)
    phone.error = 'cancelled'
    expect(await updates.install({ ask: false })).toBe(false)
    expect(updates.failure.value).toBe(null)
    expect(updates.phase.value).toBe('ready')
  })
})

describe('the first start of a new version', () => {
  async function startAs(previous, { seen = '', notes = '- New: Something', version = __APP_VERSION__ } = {}) {
    vi.resetModules()
    if (previous) localStorage.setItem('version', previous)
    if (seen) localStorage.setItem('dn.whatsNewSeen', seen)
    api.checkForUpdate.mockResolvedValue({ data: { available: false, version, current: version, notes } })
    const model = await import('../model/updates.js')
    await vi.advanceTimersByTimeAsync(2600)
    return model
  }

  it('knows an update from a first run, and a version shown before', async () => {
    const { isNewVersionRun, compareVersions } = await import('../model/updates.js')
    expect(isNewVersionRun('4.18.0', '4.17.0', '')).toBe(true)
    expect(isNewVersionRun('4.18.0', '', '')).toBe(false)
    expect(isNewVersionRun('4.18.0', '4.18.0', '')).toBe(false)
    expect(isNewVersionRun('4.18.0', '4.17.0', '4.18.0')).toBe(false)
    expect(isNewVersionRun('4.18.0-dev', '4.17.2', '')).toBe(true)
    expect(compareVersions('4.18.0.1', '4.18.0')).toBe(1)
    expect(compareVersions('4.9.0', '4.18.0')).toBe(-1)
  })

  // This build is a release (x.y.0) or a fix (x.y.1 and on): each is checked as
  // what it is, so the tests hold whichever version is being built.
  const BIG = isBigRelease(__APP_VERSION__)

  it('opens What’s new, with the release’s notes when it is the newest; a fix says it in a line', async () => {
    const model = await startAs('4.10.0')
    if (BIG) {
      expect(model.whatsNew.value).toMatchObject({ version: __APP_VERSION__, celebrate: true, notes: '- New: Something' })
    } else {
      expect(model.whatsNew.value).toBe(null)
      const told = toasts.find((x) => x.msg.startsWith('update.updatedToast'))
      expect(told).toBeTruthy()
      told.opts.action.run() // its "What's new" opens the notes
      expect(model.whatsNew.value).toMatchObject({ version: __APP_VERSION__, celebrate: false, notes: '- New: Something' })
    }
    expect(localStorage.getItem('dn.lastRunVersion')).toBe(__APP_VERSION__)
  })

  it('says nothing on a first run, or when it was shown already', async () => {
    expect((await startAs('')).whatsNew.value).toBe(null)
    localStorage.clear()
    expect((await startAs('4.10.0', { seen: __APP_VERSION__ })).whatsNew.value).toBe(null)
  })

  it('marks it seen only once it is on screen; a fix, once it is said', async () => {
    const model = await startAs('4.10.0')
    if (BIG) {
      expect(localStorage.getItem('dn.whatsNewSeen')).toBe(null)
      model.markWhatsNewSeen(__APP_VERSION__)
    }
    expect(localStorage.getItem('dn.whatsNewSeen')).toBe(__APP_VERSION__)
  })

  it('tells a release from a fix', () => {
    expect(isBigRelease('5.3.0')).toBe(true)
    expect(isBigRelease('5.2.0.2')).toBe(true)
    expect(isBigRelease('5.3.1')).toBe(false)
  })
})

describe('out of sight', () => {
  it('says an update is ready, opening its screen; and nothing restarts by itself', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    api.downloadUpdate.mockResolvedValue({ data: { path: 'staged', kind: 'staged' } })
    await updates.check(true)
    updates.setAutoUpdate(true)
    await vi.advanceTimersByTimeAsync(40_000)
    expect(updates.ready.value).toBe(true)
    expect(told.map((o) => o.tag)).toEqual(['update-ready'])
    expect(told[0].once).toBe('update-Ready-4.7.0')
    expect(told[0].title).toContain('4.7.0')
    // Hours go by, music or no music: the update waits for the person.
    await vi.advanceTimersByTimeAsync(6 * 60 * 60 * 1000)
    expect(desktop.restart).not.toHaveBeenCalled()
    expect(desktop.installUpdate).not.toHaveBeenCalled()
  })

  it('says nothing of a failed try until it has failed a few times, and then once', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    api.downloadUpdate.mockRejectedValue(new Error('no line'))
    await updates.check(true)
    updates.setAutoUpdate(true)
    await vi.advanceTimersByTimeAsync(40_000) // the first try
    expect(told).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(2 * 60 * 60 * 1000)
    expect(told.filter((o) => o.tag === 'update-failed')).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(6 * 60 * 60 * 1000)
    expect(told.filter((o) => o.tag === 'update-failed')).toHaveLength(1)
  })

  it('says straight away when an update they asked for fails', async () => {
    api.checkForUpdate.mockResolvedValue({ data: release })
    api.downloadUpdate.mockRejectedValue(new Error('no line'))
    await updates.check(true)
    await updates.download()
    expect(told.map((o) => o.tag)).toEqual(['update-failed'])
  })
})
