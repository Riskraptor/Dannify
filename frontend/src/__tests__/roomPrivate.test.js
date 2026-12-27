// Private conversations in a room, and the chat's own stability: counts,
// drafts, limits said in words, coming back, captions and sending again
// (model/room/engine.js, state.js, scroll.js), over a stand-in for the relay.
import { describe, it, expect, vi, beforeAll, beforeEach, afterAll, afterEach } from 'vitest'
import { ref } from 'vue'

const toasts = []
const notified = []
const played = []
let lookingNow = true
vi.mock('/src/model/toast', () => ({ toast: (msg, opts) => toasts.push({ msg, opts }) }))
vi.mock('/src/model/notify', () => ({
  notify: (opts) => notified.push(opts),
  looking: () => lookingNow,
}))
vi.mock('/src/model/sounds', () => ({ play: (kind) => played.push(kind) }))
// What a phone keeps of replies typed into a notification (ReplyQueue.kt).
const phone = { waiting: [], sent: [], failed: [] }
vi.mock('/src/desktop/bridge', () => ({
  replyNotSent: (id) => phone.failed.push(id),
  replySent: (id) => phone.sent.push(id),
  repliesWaiting: async () => phone.waiting,
  desktop: { isAndroid: true },
  isAndroid: true,
}))
vi.mock('/src/model/control', async () => {
  const { ref: r } = await import('vue')
  return { stopIfOff: () => false, sayOff: () => {}, limits: r({ image_max: 1_500_000, file_max: 8_000_000 }) }
})
vi.mock('/src/model/account', () => ({ useAccount: () => ({ profile: { value: { name: 'Dan' } }, displayName: { value: 'Dan' } }) }))
vi.mock('/src/model/api', () => ({
  default: { getRoomsConfig: async () => ({ data: { servers: ['ws://relay.test/ws'], device: 'Phone' } }), search: async () => ({ data: [] }) },
}))
vi.mock('/src/i18n', async () => {
  const { ref: r } = await import('vue')
  return { t: (key, args) => (args ? `${key} ${JSON.stringify(args)}` : key), currentLocale: r('en') }
})
const player = {
  playlist: ref([]),
  currentTrack: ref(null),
  currentIndex: ref(-1),
  isPlaying: ref(false),
  isBuffering: ref(false),
  upcoming: ref([]),
  pause() {},
  play() {},
  next() {},
  prev() {},
  seek() {},
  setPlaybackRate() {},
  enqueueNext() {},
  playAt() {},
}
vi.mock('/src/model/player', () => ({ usePlayer: () => player, songToTrack: (s) => s }))
vi.mock('/src/model/player/queue', () => ({ setPlaylist: () => {} }))
vi.mock('/src/model/player/transport', () => ({ asRoom: (fn) => fn(), exactTime: () => 0, nudgeRate: () => {}, setRoomHook: () => {} }))
vi.mock('/src/model/player/state', async () => {
  const { ref: r } = await import('vue')
  return { currentIndex: r(-1), playbackRate: r(1), playlist: r([]), repeatMode: r('off'), shuffle: r(false) }
})
vi.mock('/src/model/player/order', () => ({ setRepeat: () => {}, setShuffle: () => {} }))

class FakeSocket {
  static last = null
  constructor(url) {
    this.url = url
    this.sent = []
    this.readyState = 0
    FakeSocket.last = this
    setTimeout(() => {
      this.readyState = 1
      if (this.onopen) this.onopen()
    }, 0)
  }
  send(text) {
    this.sent.push(JSON.parse(text))
  }
  close(code) {
    this.readyState = 3
    if (this.onclose) this.onclose({ code })
  }
  hear(msg) {
    this.onmessage({ data: JSON.stringify(msg) })
  }
  said(kind) {
    return this.sent.filter((m) => m.t === kind)
  }
}

const kept = new Map()
const page = new EventTarget()
const opened = []
page.addEventListener('dannify:open-room', (e) => opened.push(e.detail))
let visibility = 'visible'
vi.stubGlobal('window', page)
vi.stubGlobal('WebSocket', FakeSocket)
vi.stubGlobal('fetch', async () => ({ ok: true }))
vi.stubGlobal('document', {
  get visibilityState() {
    return visibility
  },
  addEventListener() {},
  removeEventListener() {},
})
vi.stubGlobal('localStorage', {
  getItem: (k) => kept.get(k) ?? null,
  setItem: (k, v) => kept.set(k, String(v)),
  removeItem: (k) => kept.delete(k),
})
beforeAll(() => {})
afterAll(() => vi.unstubAllGlobals())

const { room, can, privateRefusal, privateUnread, unreadBadge, openPrivate, resumeRoom, PRIVATE_TAG } = await import('/src/model/room/state')
const eng = await import('/src/model/room/engine')
const { follower } = await import('/src/model/room/scroll')
const { stickerLabel, STICKERS } = await import('/src/model/room/stickers')

async function until(check, ms = 2000) {
  const end = Date.now() + ms
  while (!check()) {
    if (Date.now() > end) throw new Error('waited too long')
    await new Promise((r) => setTimeout(r, 5))
  }
}

const NOW = Date.now()
const FEATURES = ['typing', 'marks', 'mentions', 'renew', 'expiry', 'roles', 'commands', 'edit', 'reply', 'stickers', 'media', 'private', 'captions', 'receipts', 'steady']
const dan = { id: 'h1', name: 'Dan', host: true, away: false, role: 'admin', private: true, receipts: true }
const amina = { id: 'g1', name: 'Amina', host: false, away: false, role: 'member', private: true, receipts: true }
const juma = { id: 'g2', name: 'Juma', host: false, away: false, role: 'member', private: true, receipts: true }
function welcome(extra = {}) {
  return {
    t: 'room', v: 3, features: FEATURES, code: 'ABC234', codeEnds: NOW + 12 * 3600_000, grace: 90, now: NOW,
    you: { id: 'h1', name: 'Dan' }, token: 'tok', host: 'h1', members: [dan, amina, juma], state: null, ask: false, chat: true,
    key: 'k2.x.y.z', ...extra,
  }
}
async function next(kind, go) {
  const before = FakeSocket.last
  go()
  await until(() => FakeSocket.last && FakeSocket.last !== before && FakeSocket.last.readyState === 1 && FakeSocket.last.said(kind).length)
  return FakeSocket.last
}
async function hostARoom(extra) {
  const ws = await next('create', () => eng.start('Dan'))
  ws.hear(welcome(extra))
  return ws
}
const words = 'between you and me'

beforeEach(() => {
  toasts.length = 0
  notified.length = 0
  played.length = 0
  opened.length = 0
  lookingNow = true
  visibility = 'visible'
  phone.waiting = []
  phone.sent.length = 0
  phone.failed.length = 0
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  eng.leave()
})

describe('a private conversation', () => {
  it('is not offered where the relay does not offer it, or to a device that cannot show it', async () => {
    await hostARoom({ features: FEATURES.filter((f) => f !== 'private') })
    expect(can('private')).toBe(false)
    expect(privateRefusal('g1')).toBe('rooms.privateNotHere')
    expect(eng.startPrivate(amina)).toBe(false)
    eng.leave()
    await hostARoom({ members: [dan, { ...amina, private: false }] })
    expect(privateRefusal('g1')).toBe('rooms.privateOld')
    expect(eng.startPrivate(room.members[1])).toBe(false)
    expect(room.privates).toEqual({})
  })

  it('goes to one person with a mark of its own, stays out of the room’s chat, and is never written to disk', async () => {
    const ws = await hostARoom()
    eng.seeChat(true)
    expect(eng.startPrivate(room.members[1])).toBe(true)
    expect(room.privateOpen).toBe('g1')
    expect(eng.sayPrivately('g1', `  ${words} `)).toBe(true)
    const sent = ws.said('private')[0]
    expect(sent).toMatchObject({ t: 'private', to: 'g1', text: words })
    expect(sent.ref).toMatch(/^[A-Za-z0-9_-]{1,24}$/)
    expect(ws.said('say')).toHaveLength(0)
    expect(ws.said('typing')).toHaveLength(0)
    const c = room.privates.g1
    expect(c.messages[0]).toMatchObject({ text: words, mine: true, state: 'sending' })
    ws.hear({ t: 'private', id: 'aaaa0001', from: 'h1', name: 'Dan', to: 'g1', text: words, at: NOW, ref: sent.ref })
    expect(c.messages).toHaveLength(1)
    expect(c.messages[0]).toMatchObject({ id: 'aaaa0001', state: 'sent' })
    expect(room.chat.some((m) => m.text === words)).toBe(false)
    ws.hear({ t: 'pong', c: 1, s: NOW })
    for (const value of kept.values()) expect(value).not.toContain(words)
  })

  it('has its own unread count, and opens from its notification', async () => {
    const ws = await hostARoom()
    lookingNow = false
    ws.hear({ t: 'private', id: 'bbbb0001', from: 'g2', name: 'Juma', to: 'h1', text: words, at: NOW })
    ws.hear({ t: 'private', id: 'bbbb0002', from: 'g2', name: 'Juma', to: 'h1', text: 'and more', at: NOW })
    expect(room.privates.g2.unread).toBe(2)
    expect(privateUnread.value).toBe(2)
    expect(room.unread).toBe(0)
    expect(unreadBadge.value).toBe(2)
    expect(notified).toHaveLength(2)
    const told = notified[0]
    expect(told.tag).toBe(`${PRIVATE_TAG}g2`)
    expect(told.tag).toMatch(/^[A-Za-z0-9_-]+$/) // all a phone keeps of a tag
    expect(told.title).toContain('rooms.privateFrom')
    // Never the room's conversation on a phone, whose reply goes to everyone.
    expect(told.conversation).toBeUndefined()
    told.onClick()
    expect(room.privateOpen).toBe('g2')
    expect(room.openTab).toBe('chat')
    expect(opened).toHaveLength(1)
    // Pressed from outside the page (the desktop app, a phone), by its tag.
    room.privateOpen = ''
    page.dispatchEvent(new CustomEvent('dannify:notification-click', { detail: { tag: told.tag } }))
    expect(room.privateOpen).toBe('g2')
    // On screen and looked at, it is read.
    lookingNow = true
    eng.seePrivate('g2')
    expect(privateUnread.value).toBe(0)
    ws.hear({ t: 'private', id: 'bbbb0003', from: 'g2', name: 'Juma', to: 'h1', text: 'seen', at: NOW })
    expect(room.privates.g2.unread).toBe(0)
    expect(notified).toHaveLength(2)
    eng.seePrivate('')
  })

  it('takes no message meant for someone else, whatever comes down the line', async () => {
    const ws = await hostARoom()
    ws.hear({ t: 'private', id: 'cccc0001', from: 'g1', name: 'Amina', to: 'g2', text: 'not for this device', at: NOW })
    expect(room.privates).toEqual({})
    expect(notified).toHaveLength(0)
  })

  it('says why when it is refused, and ends when the person has gone', async () => {
    const ws = await hostARoom()
    eng.startPrivate(room.members[1])
    eng.sayPrivately('g1', 'are you there?')
    const { ref: mark } = ws.said('private')[0]
    ws.hear({ t: 'error', code: 'private-away', do: 'private', ref: mark, to: 'g1' })
    expect(room.privates.g1.messages[0]).toMatchObject({ state: 'failed', reason: 'rooms.privateAway' })
    expect(room.status).toBe('in') // only that one was refused
    expect(eng.sendPrivateAgain('g1', mark)).toBe(true)
    expect(ws.said('private')).toHaveLength(2)
    ws.hear({ t: 'error', code: 'private-gone', do: 'private', ref: mark, to: 'g1' })
    expect(room.privates.g1.gone).toBe(true)
    expect(room.privates.g1.messages[0].reason).toBe('rooms.privateGone')
    // Left the room: over, and not offered as if it were not.
    ws.hear({ t: 'members', host: 'h1', members: [dan, juma], ask: false, chat: true })
    expect(room.privates.g1.gone).toBe(true)
    expect(privateRefusal('g1')).toBe('rooms.privateGone')
    expect(eng.sayPrivately('g1', 'hello?')).toBe(false)
    expect(room.privates.g1.notice).toBe('rooms.privateGone')
    expect(ws.said('private')).toHaveLength(2)
  })

  it('is not offered to someone away, and never moves to a new id under the same name', async () => {
    const ws = await hostARoom()
    eng.startPrivate(room.members[1])
    ws.hear({ t: 'members', host: 'h1', members: [dan, { ...amina, away: true }, juma], ask: false, chat: true })
    expect(privateRefusal('g1')).toBe('rooms.privateAway')
    expect(eng.sayPrivately('g1', 'wait')).toBe(false)
    expect(room.privates.g1.gone).toBe(false)
    // Back under a new id (the relay restarted): nobody can tell it is her.
    ws.hear({ t: 'members', host: 'h1', members: [dan, { ...amina, id: 'g9' }, juma], ask: false, chat: true })
    expect(room.privates.g1.gone).toBe(true)
    expect(room.privates.g9).toBeUndefined()
  })

  it('waits its turn when it came too fast, and says why', async () => {
    const ws = await hostARoom()
    eng.startPrivate(room.members[1])
    eng.sayPrivately('g1', 'quick')
    const { ref: mark } = ws.said('private')[0]
    ws.hear({ t: 'error', code: 'too-fast', do: 'private', ref: mark, to: 'g1', wait: 0.2 })
    expect(toasts.some((x) => x.msg === 'rooms.tooFastHold')).toBe(true)
    expect(room.privates.g1.messages[0].state).toBe('sending')
    await until(() => ws.said('private').length === 2)
    expect(ws.said('private')[1]).toMatchObject({ ref: mark, text: 'quick' })
  })

  it('a message on its way when the line drops is said not to have gone, and is not sent twice by itself', async () => {
    const ws = await hostARoom()
    eng.startPrivate(room.members[1])
    eng.sayPrivately('g1', 'on its way')
    ws.close(1006)
    expect(room.status).toBe('lost')
    expect(room.privates.g1.messages[0]).toMatchObject({ state: 'failed', reason: 'rooms.privateNotSent' })
    expect(privateRefusal('g1')).toBe('rooms.privateWait')
    const again = await next('create', () => eng.wakeUp())
    again.hear(welcome())
    expect(again.said('private')).toHaveLength(0)
    expect(room.privates.g1.messages[0].state).toBe('failed')
    expect(eng.sendPrivateAgain('g1', room.privates.g1.messages[0].ref)).toBe(true)
    expect(again.said('private')).toHaveLength(1)
  })

  it('is gone with the room', async () => {
    const ws = await hostARoom()
    ws.hear({ t: 'private', id: 'dddd0001', from: 'g1', name: 'Amina', to: 'h1', text: words, at: NOW })
    room.privateOpen = 'g1'
    room.privates.g1.draft = 'half a thought'
    ws.hear({ t: 'ended' })
    expect(room.privates).toEqual({})
    expect(room.privateOpen).toBe('')
    expect(privateUnread.value).toBe(0)
    // Pressed afterwards, its notification opens no more than the room.
    openPrivate('g1')
    expect(room.privateOpen).toBe('')
    for (const value of kept.values()) expect(value).not.toContain(words)
  })
})

describe('word that it arrived', () => {
  const echo = (ws, ref, id = 'aaaa0002') => ws.hear({ t: 'private', id, from: 'h1', name: 'Dan', to: 'g1', text: 'hello', at: NOW, ref })

  it('goes from sent to delivered when the other device says so, and only for that message', async () => {
    const ws = await hostARoom()
    eng.startPrivate(room.members[1])
    eng.sayPrivately('g1', 'hello')
    const { ref } = ws.said('private')[0]
    echo(ws, ref)
    const item = room.privates.g1.messages[0]
    expect(item.state).toBe('sent')
    ws.hear({ t: 'private-got', id: 'someother', from: 'g1' })
    expect(item.state).toBe('sent')
    ws.hear({ t: 'private-got', id: 'aaaa0002', from: 'g2' }) // not who it was for
    expect(item.state).toBe('sent')
    ws.hear({ t: 'private-got', id: 'aaaa0002', from: 'g1' })
    expect(item.state).toBe('delivered')
  })

  it('says not delivered after a sensible wait, then sends it again under the same mark', async () => {
    const ws = await hostARoom()
    vi.useFakeTimers()
    eng.startPrivate(room.members[1])
    eng.sayPrivately('g1', 'hello')
    const { ref } = ws.said('private')[0]
    echo(ws, ref)
    const item = room.privates.g1.messages[0]
    vi.advanceTimersByTime(29_000)
    expect(item.state).toBe('sent')
    vi.advanceTimersByTime(2_000)
    expect(item).toMatchObject({ state: 'failed', reason: 'rooms.privateNotDelivered' })
    expect(eng.sendPrivateAgain('g1', ref)).toBe(true)
    expect(ws.said('private')[1]).toMatchObject({ ref, text: 'hello', to: 'g1' })
    expect(item.state).toBe('sending')
    echo(ws, ref)
    expect(item.state).toBe('sent')
    ws.hear({ t: 'private-got', id: 'aaaa0002', from: 'g1' })
    expect(item.state).toBe('delivered')
    vi.advanceTimersByTime(60_000)
    expect(item.state).toBe('delivered')
    vi.useRealTimers()
  })

  it('counts word that comes late', async () => {
    const ws = await hostARoom()
    vi.useFakeTimers()
    eng.startPrivate(room.members[1])
    eng.sayPrivately('g1', 'hello')
    echo(ws, ws.said('private')[0].ref)
    vi.advanceTimersByTime(31_000)
    const item = room.privates.g1.messages[0]
    expect(item.state).toBe('failed')
    ws.hear({ t: 'private-got', id: 'aaaa0002', from: 'g1' })
    expect(item).toMatchObject({ state: 'delivered', reason: '' })
    vi.useRealTimers()
  })

  it('never says not delivered of a device that cannot give word (5.0.0), or on a relay that passes none', async () => {
    const ws = await hostARoom({ members: [dan, { ...amina, receipts: undefined }, juma] })
    vi.useFakeTimers()
    eng.startPrivate(room.members[1])
    eng.sayPrivately('g1', 'hello')
    echo(ws, ws.said('private')[0].ref)
    vi.advanceTimersByTime(120_000)
    expect(room.privates.g1.messages[0].state).toBe('sent')
    vi.useRealTimers()
    eng.leave()
    const other = await hostARoom({ features: FEATURES.filter((f) => f !== 'receipts') })
    vi.useFakeTimers()
    eng.startPrivate(room.members[1])
    eng.sayPrivately('g1', 'hello')
    echo(other, other.said('private')[0].ref)
    vi.advanceTimersByTime(120_000)
    expect(room.privates.g1.messages[0].state).toBe('sent')
    vi.useRealTimers()
  })

  it('the one it is for shows it once however often it comes, and says so each time', async () => {
    const ws = await hostARoom()
    lookingNow = false
    const msg = { t: 'private', id: 'cafe0001', from: 'g2', name: 'Juma', to: 'h1', text: words, at: NOW }
    ws.hear(msg)
    ws.hear(msg)
    ws.hear(msg)
    const c = room.privates.g2
    expect(c.messages).toHaveLength(1)
    expect(c.unread).toBe(1)
    expect(notified).toHaveLength(1)
    await until(() => ws.said('private-got').length === 3)
    expect(ws.said('private-got')[0]).toEqual({ t: 'private-got', to: 'g2', id: 'cafe0001' })
    // Another message is another message.
    ws.hear({ ...msg, id: 'cafe0002', text: words })
    expect(c.messages).toHaveLength(2)
  })

  it('says nothing back on a relay that passes no such word', async () => {
    const ws = await hostARoom({ features: FEATURES.filter((f) => f !== 'receipts') })
    ws.hear({ t: 'private', id: 'cafe0003', from: 'g2', name: 'Juma', to: 'h1', text: words, at: NOW })
    await new Promise((r) => setTimeout(r, 20))
    expect(ws.said('private-got')).toHaveLength(0)
  })

  it('word back goes out little by little, so a burst cannot close the line', async () => {
    const ws = await hostARoom()
    vi.useFakeTimers()
    for (let i = 0; i < 100; i += 1) ws.hear({ t: 'private', id: `b${String(i).padStart(7, '0')}`, from: 'g2', name: 'Juma', to: 'h1', text: 'x', at: NOW })
    expect(ws.said('private-got')).toHaveLength(1)
    vi.advanceTimersByTime(10_000)
    expect(ws.said('private-got').length).toBeLessThanOrEqual(21)
    vi.advanceTimersByTime(60_000)
    expect(ws.said('private-got').length).toBeLessThanOrEqual(41)
    vi.useRealTimers()
  })

  it('says nothing of words anywhere it keeps things', async () => {
    const ws = await hostARoom()
    eng.startPrivate(room.members[1])
    eng.sayPrivately('g1', words)
    echo(ws, ws.said('private')[0].ref)
    ws.hear({ t: 'pong', c: 1, s: NOW })
    for (const value of kept.values()) expect(value).not.toContain(words)
  })
})

describe('a relay that restarted', () => {
  const steady = (extra = {}) => welcome({ restored: true, members: [dan], ...extra })

  it('leaves a private conversation standing, and it carries on once they are back under their own id', async () => {
    const ws = await hostARoom()
    eng.startPrivate(room.members[1])
    eng.sayPrivately('g1', 'before')
    const { ref } = ws.said('private')[0]
    ws.hear({ t: 'private', id: 'aaaa0003', from: 'h1', name: 'Dan', to: 'g1', text: 'before', at: NOW, ref })
    room.privates.g1.draft = 'half a thought'
    ws.close(1012)
    expect(room.privates.g1.gone).toBe(false)
    const again = await next('create', () => eng.wakeUp())
    again.hear(steady())
    const c = room.privates.g1
    expect(c.gone).toBe(false)
    expect(c.messages).toHaveLength(1)
    expect(c.draft).toBe('half a thought')
    // Not back yet: said so, and nothing goes.
    expect(privateRefusal('g1')).toBe('rooms.privateAway')
    expect(eng.sayPrivately('g1', 'too soon')).toBe(false)
    again.hear({ t: 'members', host: 'h1', members: [dan, amina], ask: false, chat: true })
    expect(c.gone).toBe(false)
    expect(privateRefusal('g1')).toBe('')
    expect(eng.sayPrivately('g1', 'after')).toBe(true)
    expect(again.said('private')[0]).toMatchObject({ to: 'g1', text: 'after' })
    expect(c.messages).toHaveLength(2)
  })

  it('stops waiting for someone who never comes back', async () => {
    const ws = await hostARoom()
    eng.startPrivate(room.members[1])
    ws.close(1012)
    const again = await next('create', () => eng.wakeUp())
    vi.useFakeTimers()
    again.hear(steady())
    expect(room.privates.g1.gone).toBe(false)
    vi.advanceTimersByTime((90 + 45) * 1000 + 100)
    expect(room.privates.g1.gone).toBe(true)
    expect(privateRefusal('g1')).toBe('rooms.privateGone')
    vi.useRealTimers()
  })

  it('still never moves a conversation to a new id: a relay that kept no ids ends it', async () => {
    const ws = await hostARoom()
    eng.startPrivate(room.members[1])
    ws.close(1012)
    const again = await next('create', () => eng.wakeUp())
    again.hear(welcome({ you: { id: 'h9', name: 'Dan' }, host: 'h9', members: [{ ...dan, id: 'h9' }, { ...amina, id: 'g9' }] }))
    expect(room.privates.g1.gone).toBe(true)
    expect(room.privates.g9).toBeUndefined()
    expect(privateRefusal('g1')).toBe('rooms.privateGone')
  })

  it('is told again who the co-admins were and who was removed, once', async () => {
    const co = { ...amina, role: 'co' }
    const ws = await hostARoom({ members: [dan, co, juma] })
    eng.removeMember('g2')
    ws.close(1012)
    const again = await next('create', () => eng.wakeUp())
    again.hear(steady())
    expect(again.said('restore')).toEqual([{ t: 'restore', cos: ['g1'], out: ['g2'] }])
    again.close(1012)
    const third = await next('create', () => eng.wakeUp())
    // Still as it was: nothing to say again but who stays out.
    third.hear(steady({ members: [dan, co] }))
    expect(third.said('restore')).toEqual([{ t: 'restore', cos: [], out: ['g2'] }])
  })

  it('is told nothing of ids on a plain drop, on a relay that kept none, or on one from before', async () => {
    const co = { ...amina, role: 'co' }
    const ws = await hostARoom({ members: [dan, co, juma] })
    ws.close(1006)
    const plain = await next('create', () => eng.wakeUp())
    plain.hear(welcome({ members: [dan, co, juma] }))
    expect(plain.said('restore')).toHaveLength(0)
    plain.close(1012)
    const renamed = await next('create', () => eng.wakeUp())
    renamed.hear(welcome({ you: { id: 'h9', name: 'Dan' }, host: 'h9', members: [{ ...dan, id: 'h9' }] }))
    expect(renamed.said('restore')).toHaveLength(0)
    eng.leave()
    const old = await hostARoom({ features: FEATURES.filter((f) => f !== 'steady'), members: [dan, co, juma] })
    old.close(1012)
    const again = await next('create', () => eng.wakeUp())
    again.hear(welcome({ features: FEATURES.filter((f) => f !== 'steady'), members: [dan] }))
    expect(again.said('restore')).toHaveLength(0)
  })

  it('a guest coming back says the same, and tells the relay nothing', async () => {
    const ws = await next('join', () => eng.join('ABC234', 'Amina'))
    ws.hear(welcome({ you: { id: 'g1', name: 'Amina' }, key: undefined }))
    eng.startPrivate(room.members[2])
    ws.close(1012)
    const again = await next('join', () => eng.wakeUp())
    again.hear(welcome({ you: { id: 'g1', name: 'Amina' }, key: undefined, restored: true, members: [dan, amina] }))
    expect(again.said('restore')).toHaveLength(0)
    expect(room.privates.g2.gone).toBe(false)
    expect(room.you.id).toBe('g1')
  })
})

describe('a reply typed into a phone’s notification', () => {
  const reply = { text: 'on my way', re: '', room: 'ABC234', id: 'r1' }
  const echo = (ws, extra = {}) => ws.hear({ t: 'said', id: 'abab0001', from: 'h1', name: 'Dan', text: 'on my way', at: NOW, ...extra })

  it('goes with its id as its mark, and the phone lets it go once the room has it', async () => {
    const ws = await hostARoom()
    page.dispatchEvent(new CustomEvent('dannify:room-reply', { detail: reply }))
    await until(() => ws.said('say').length)
    expect(ws.said('say')[0]).toMatchObject({ text: 'on my way', ref: 'r1' })
    expect(phone.sent).toEqual([])
    echo(ws, { ref: 'r1' })
    await until(() => phone.sent.length)
    expect(phone.sent).toContain('r1')
    expect(phone.failed).toEqual([])
  })

  it('handed over again by a phone that was told nothing yet, it goes once', async () => {
    const ws = await hostARoom()
    eng.heardReply(reply)
    eng.heardReply(reply)
    phone.waiting = [{ ...reply }]
    ws.close(1006)
    const again = await next('create', () => eng.wakeUp())
    again.hear(welcome())
    // The line dropped with it on its way: it goes again, with the same mark.
    await until(() => again.said('say').length, 3000)
    await new Promise((r) => setTimeout(r, 50))
    expect(ws.said('say')).toHaveLength(1)
    expect(again.said('say')).toHaveLength(1)
    expect(again.said('say')[0].ref).toBe('r1')
  })

  it('killed with one on its way: the page started again asks, and the relay says it has it already', async () => {
    const ws = await hostARoom()
    ws.close(1012) // the page started afresh takes nothing as taken: left and joined below
    eng.leave()
    phone.failed.length = 0
    const fresh = await hostARoom()
    phone.waiting = [{ ...reply }]
    fresh.hear(welcome())
    await until(() => fresh.said('say').length)
    expect(fresh.said('say')[0]).toMatchObject({ text: 'on my way', ref: 'r1' })
    expect(phone.failed).toEqual([])
    fresh.hear({ t: 'said-ok', ref: 'r1', id: 'abab0001' })
    await until(() => phone.sent.length)
    expect(phone.sent).toEqual(['r1'])
    // Not waited on any more: it does not go back round when the line drops.
    fresh.close(1006)
    phone.waiting = []
    const third = await next('create', () => eng.wakeUp())
    third.hear(welcome())
    await new Promise((r) => setTimeout(r, 400))
    expect(third.said('say')).toHaveLength(0)
  })

  it('a relay from before marks: heard back by its words, and the phone lets it go', async () => {
    const ws = await hostARoom()
    eng.heardReply(reply)
    echo(ws)
    await until(() => phone.sent.length)
    expect(phone.sent).toEqual(['r1'])
  })

  it('came back in what was missed: in already, and the phone lets it go', async () => {
    const ws = await hostARoom()
    ws.close(1006)
    eng.heardReply(reply)
    const again = await next('create', () => {})
    again.hear(welcome())
    again.hear({ t: 'history', items: [{ id: 'abab0001', from: 'h1', name: 'Dan', text: 'on my way', at: NOW }] })
    await until(() => phone.sent.length)
    expect(phone.sent).toEqual(['r1'])
    await new Promise((r) => setTimeout(r, 400))
    expect(again.said('say')).toHaveLength(0)
  })

  it('told too fast, it stays and goes again under the same mark', async () => {
    const ws = await hostARoom()
    eng.heardReply(reply)
    ws.hear({ t: 'error', code: 'too-fast', wait: 0.1 })
    await until(() => ws.said('say').length === 2)
    expect(ws.said('say')[1].ref).toBe('r1')
    expect(phone.failed).toEqual([])
  })

  it('meant for a room left since, or refused with the chat off: the phone says it did not go', async () => {
    const ws = await hostARoom()
    eng.heardReply({ ...reply, room: 'ZZZ999', id: 'r2' })
    await until(() => phone.failed.length)
    expect(phone.failed).toEqual(['r2'])
    expect(ws.said('say')).toHaveLength(0)
    phone.failed.length = 0
    eng.heardReply({ ...reply, id: 'r3' })
    ws.hear({ t: 'error', code: 'chat-off' })
    await until(() => phone.failed.length)
    expect(phone.failed).toEqual(['r3'])
  })

  it('the room over, or no room to go back to: the phone says each did not go', async () => {
    const ws = await hostARoom()
    phone.waiting = [{ ...reply }, { ...reply, id: 'r2' }]
    ws.hear({ t: 'ended' })
    await until(() => phone.failed.length === 2)
    expect(phone.failed).toEqual(['r1', 'r2'])
    phone.failed.length = 0
    kept.delete('dn.room')
    resumeRoom()
    await until(() => phone.failed.length === 2)
    expect(phone.failed).toEqual(['r1', 'r2'])
    phone.waiting = []
  })

  it('a reply with no id still goes (from a computer’s notification)', async () => {
    const ws = await hostARoom()
    eng.heardReply({ text: 'plain', re: '', room: 'ABC234' })
    // With the chat's own mark, which is no phone's reply.
    expect(ws.said('say')[0].ref).toMatch(/^c[0-9a-z]+$/)
    expect(ws.said('say')[0].text).toBe('plain')
  })
})

describe('a long chat', () => {
  const said = (i) => ({ t: 'said', id: (0x10000000 + i).toString(16), from: 'g1', name: 'Amina', text: `word ${i}`, at: NOW + i })

  it('keeps every one of hundreds, in order, each with its place for good', async () => {
    const ws = await hostARoom()
    for (let i = 0; i < 600; i += 1) ws.hear(said(i))
    const words = room.chat.filter((m) => m.kind === 'said')
    expect(words).toHaveLength(600)
    expect(words[0].text).toBe('word 0')
    expect(words[599].text).toBe('word 599')
    expect(room.chat.every((m, i) => !i || m.seq > room.chat[i - 1].seq)).toBe(true)
    expect(room.chatCut).toBe(false)
  })

  it('past what it keeps, lets the oldest go and says so; leaving forgets that', async () => {
    const ws = await hostARoom()
    for (let i = 0; i < 1005; i += 1) ws.hear(said(i))
    expect(room.chat).toHaveLength(1000)
    expect(room.chatCut).toBe(true)
    const [first] = room.chat.slice(0, 1)
    expect(first.seq).toBeLessThan(room.chat[1].seq)
    // A mark, an edit and a taking back still find what they are about.
    ws.hear({ t: 'mark', id: said(1004).id, e: '🔥', on: true, from: 'g2', name: 'Juma' })
    ws.hear({ t: 'edited', id: said(1003).id, text: 'changed', at: NOW })
    ws.hear({ t: 'unsent', id: said(1002).id })
    const last = room.chat.slice(-3)
    expect(last[0].unsent).toBe(true)
    expect(last[1]).toMatchObject({ text: 'changed', edited: true })
    expect(Object.keys(last[2].marks)).toEqual(['🔥'])
    // One gone from it is not looked for.
    ws.hear({ t: 'edited', id: said(0).id, text: 'too old', at: NOW })
    expect(room.chat.some((m) => m.text === 'too old')).toBe(false)
    eng.leave()
    expect(room.chatCut).toBe(false)
  })
})

describe('what counts as read', () => {
  it('nothing while the window is not looked at, all of it on coming back', async () => {
    const ws = await hostARoom()
    eng.seeChat(true)
    lookingNow = false
    ws.hear({ t: 'said', id: 'eeee0001', from: 'g1', name: 'Amina', text: 'hello', at: NOW })
    ws.hear({ t: 'said', id: 'eeee0002', from: 'g1', name: 'Amina', text: '@Dan look', at: NOW })
    expect(room.unread).toBe(2)
    expect(room.mentions).toBe(1)
    lookingNow = true
    page.dispatchEvent(new Event('focus'))
    expect(room.unread).toBe(0)
    expect(room.mentions).toBe(0)
  })

  it('nothing below while reading older ones, as the chat says it left its end', async () => {
    const ws = await hostARoom()
    eng.seeChat(false) // RoomPanel: chat on screen, but not at its end
    ws.hear({ t: 'said', id: 'eeee0003', from: 'g1', name: 'Amina', text: 'below', at: NOW })
    expect(room.unread).toBe(1)
    eng.seeChat(true)
    expect(room.unread).toBe(0)
  })

  it('a message taken back before it was read is no longer counted', async () => {
    const ws = await hostARoom()
    eng.seeChat(false)
    ws.hear({ t: 'said', id: 'eeee0004', from: 'g1', name: 'Amina', text: '@Dan oops', at: NOW })
    ws.hear({ t: 'said', id: 'eeee0005', from: 'g1', name: 'Amina', text: 'still here', at: NOW })
    expect(room.unread).toBe(2)
    expect(room.mentions).toBe(1)
    ws.hear({ t: 'unsent', id: 'eeee0004' })
    expect(room.unread).toBe(1)
    expect(room.mentions).toBe(0)
    // Taken back again after being read: nothing more to take off.
    eng.seeChat(true)
    ws.hear({ t: 'unsent', id: 'eeee0005' })
    expect(room.unread).toBe(0)
  })
})

describe('what is being written', () => {
  it('stays through the line dropping and coming back, and goes with the room', async () => {
    const ws = await hostARoom()
    room.draft = 'half a thought'
    ws.close(1006)
    const again = await next('create', () => eng.wakeUp())
    expect(room.draft).toBe('half a thought')
    again.hear(welcome())
    expect(room.status).toBe('in')
    expect(room.draft).toBe('half a thought')
    eng.leave()
    expect(room.draft).toBe('')
  })
})

describe('limits, said in words', () => {
  it('a message that came too fast says why it has not appeared', async () => {
    const ws = await hostARoom()
    eng.say('one')
    ws.hear({ t: 'error', code: 'too-fast', wait: 0.2 })
    expect(toasts.some((x) => x.msg === 'rooms.tooFastHold')).toBe(true)
    expect(room.holding).toBe(1)
    await until(() => ws.said('say').length === 2)
    expect(room.holding).toBe(0)
  })

  it('a reaction, a mark or a new code pressed again too soon says so, rather than doing nothing', async () => {
    const ws = await hostARoom()
    expect(eng.react('🔥')).toBe(true)
    expect(eng.react('🔥')).toBe(false)
    expect(ws.said('react')).toHaveLength(1)
    expect(toasts.filter((x) => x.msg === 'rooms.slowerPlease')).toHaveLength(1)
    ws.hear({ t: 'said', id: 'ffff0001', from: 'g1', name: 'Amina', text: 'hello', at: NOW })
    expect(eng.mark('ffff0001', '🔥')).toBe(true)
    expect(eng.mark('ffff0001', '❤️')).toBe(false)
    expect(toasts.filter((x) => x.msg === 'rooms.slowerPlease')).toHaveLength(2)
    expect(eng.renew()).toBe(true)
    expect(eng.renew()).toBe(false)
    expect(ws.said('renew')).toHaveLength(1)
  })

  it('a line closed for sending too much says so and goes back in', async () => {
    const ws = await hostARoom()
    const again = await next('create', () => ws.close(4008))
    expect(toasts.some((x) => x.msg === 'rooms.tooManyLine')).toBe(true)
    expect(room.status).toBe('lost')
    again.hear(welcome())
    expect(room.status).toBe('in')
  })
})

describe('coming back', () => {
  it('says what it can show and how the room was set, every way back', async () => {
    const ws = await hostARoom({ ask: true })
    ws.close(1006)
    const again = await next('create', () => eng.wakeUp())
    expect(again.said('create')[0]).toMatchObject({ caps: ['private', 'receipts', 'changes'], ask: true, code: 'ABC234', token: 'tok', key: 'k2.x.y.z' })
  })

  it('a relay that restarted is told again how the admin set the room', async () => {
    const ws = await hostARoom({ chat: false, perms: { control: 'admin', queue: 'everyone', chat: 'co', media: 'everyone', invite: 'admin' } })
    ws.close(1012)
    const again = await next('create', () => eng.wakeUp())
    again.hear(welcome({ perms: { control: 'co', queue: 'everyone', chat: 'everyone', media: 'everyone', invite: 'everyone' } }))
    expect(again.said('chat')[0]).toEqual({ t: 'chat', on: false })
    expect(again.said('perms')[0].perms).toMatchObject({ control: 'admin', chat: 'co', invite: 'admin' })
  })

  it('a relay back up late still leaves its host a moment to come back', async () => {
    const ws = await next('join', () => eng.join('ABC234', 'Amina'))
    ws.hear(welcome({ you: { id: 'g1', name: 'Amina' }, key: undefined }))
    ws.close(1006)
    expect(room.status).toBe('lost')
    // The relay took most of the place's time to come back up, and does not
    // know the room until its host is back.
    room.lostAt = Date.now() - 88_000
    const second = await next('join', () => eng.wakeUp())
    room.lostAt = Date.now() - 95_000
    const third = await next('join', () => second.hear({ t: 'error', code: 'no-room' }))
    expect(room.status).toBe('lost')
    // Given up on only after a good while more.
    const later = Date.now() + 46_000
    vi.spyOn(Date, 'now').mockImplementation(() => later)
    third.hear({ t: 'error', code: 'no-room' })
    expect(room.status).toBe('idle')
    expect(room.error).toBe('rooms.noRoom')
  })

  it('a line dead without knowing (back from sleep) is let go while on screen, never while put away', async () => {
    const ws = await hostARoom()
    // Put away: its answers are held back by the system, so silence says nothing.
    vi.useFakeTimers()
    visibility = 'hidden'
    eng.wakeUp()
    vi.advanceTimersByTime(7000)
    expect(room.status).toBe('in')
    // On screen with an answer: alive.
    visibility = 'visible'
    eng.wakeUp()
    vi.advanceTimersByTime(1000)
    ws.hear({ t: 'pong', c: 1, s: NOW })
    vi.advanceTimersByTime(7000)
    expect(room.status).toBe('in')
    // On screen with none: let go, and going back in.
    eng.wakeUp()
    vi.advanceTimersByTime(7000)
    expect(room.status).toBe('lost')
    vi.useRealTimers()
  })
})

describe('pictures and files', () => {
  const file = () => new File(['hello world!'], 'notes.txt', { type: 'text/plain' })
  const ID = 'M'.repeat(24)

  it('carries its caption, and one that fails stays to be sent again', async () => {
    const ws = await hostARoom()
    const going = eng.sendMedia(file(), '', { caption: ' the words ', alt: 'what it shows' })
    await until(() => ws.said('media-start').length)
    expect(ws.said('media-start')[0]).toMatchObject({ caption: 'the words', alt: 'what it shows' })
    ws.hear({ t: 'error', code: 'full', do: 'media' })
    expect(await going).toBe(false)
    expect(room.uploads).toHaveLength(1)
    expect(room.uploads[0]).toMatchObject({ failed: 'rooms.mediaFull', caption: 'the words' })
    const local = room.uploads[0].local
    const again = eng.retryUpload(local)
    await until(() => ws.said('media-start').length === 2)
    expect(ws.said('media-start')[1]).toMatchObject({ caption: 'the words', name: 'notes.txt' })
    expect(room.uploads[0].failed).toBe('')
    ws.hear({ t: 'media-go', id: ID, part: 100 })
    await until(() => ws.said('media-part').length)
    ws.hear({ t: 'media-ok', id: ID, n: 0 })
    expect(await again).toBe(true)
    expect(room.uploads).toHaveLength(0)
  })

  it('a relay from before captions is sent none', async () => {
    const ws = await hostARoom({ features: FEATURES.filter((f) => f !== 'captions') })
    eng.sendMedia(file(), '', { caption: 'words', alt: 'shown' })
    await until(() => ws.said('media-start').length)
    expect(ws.said('media-start')[0].caption).toBeUndefined()
    expect(ws.said('media-start')[0].alt).toBeUndefined()
  })

  it('taken back before the relay answers: its answer is not taken for the next one', async () => {
    const ws = await hostARoom()
    const first = eng.sendMedia(file())
    await until(() => ws.said('media-start').length)
    eng.cancelUpload()
    expect(await first).toBe(false)
    expect(room.uploads).toHaveLength(0)
    const second = eng.sendMedia(file())
    await until(() => ws.said('media-start').length === 2)
    // The answer to the first, then to the second.
    ws.hear({ t: 'media-go', id: 'F'.repeat(24), part: 100 })
    expect(ws.said('media-cancel')).toEqual([{ t: 'media-cancel', id: 'F'.repeat(24) }])
    expect(ws.said('media-part')).toHaveLength(0)
    ws.hear({ t: 'media-go', id: ID, part: 100 })
    await until(() => ws.said('media-part').length)
    expect(ws.said('media-part')[0].id).toBe(ID)
    ws.hear({ t: 'media-ok', id: ID, n: 0 })
    expect(await second).toBe(true)
  })

  it('cut off with the line: said, and the relay told once back, so it can be sent again at once', async () => {
    const ws = await hostARoom()
    const going = eng.sendMedia(file())
    await until(() => ws.said('media-start').length)
    ws.hear({ t: 'media-go', id: ID, part: 4 })
    await until(() => ws.said('media-part').length)
    ws.close(1006)
    expect(await going).toBe(false)
    expect(room.uploads[0].failed).toBe('rooms.mediaLost')
    const again = await next('create', () => eng.wakeUp())
    again.hear(welcome())
    expect(again.said('media-cancel')).toEqual([{ t: 'media-cancel', id: ID }])
    const local = room.uploads[0].local
    eng.retryUpload(local)
    await until(() => again.said('media-start').length)
    expect(again.said('media-start')[0].name).toBe('notes.txt')
    eng.cancelUpload()
  })

  it('put away, one that failed is gone', async () => {
    const ws = await hostARoom()
    const going = eng.sendMedia(file())
    await until(() => ws.said('media-start').length)
    ws.hear({ t: 'error', code: 'failed', do: 'media' })
    await going
    eng.dismissUpload(room.uploads[0].local)
    expect(room.uploads).toHaveLength(0)
  })

  it('what arrives carries its description', async () => {
    const ws = await hostARoom()
    ws.hear({
      t: 'said', id: 'dddd0009', from: 'g1', name: 'Amina', text: 'the stage', at: NOW,
      media: { id: 'P'.repeat(24), kind: 'image', name: 'a.png', mime: 'image/png', size: 2, alt: 'A band on a small stage' },
    })
    expect(room.chat.find((m) => m.id === 'dddd0009')).toMatchObject({ text: 'the stage', media: { alt: 'A band on a small stage' } })
  })
})

describe('a sticker', () => {
  const t = (key, args) => (args ? `${key} ${JSON.stringify(args)}` : key)
  it('says what it shows, and every one has its words in every language', async () => {
    expect(stickerLabel('dannify/wave', t)).toBe('rooms.stickerNamed {"what":"rooms.sticker_wave"}')
    expect(stickerLabel('dannify/nothing', t)).toBe('rooms.sticker')
    expect(stickerLabel('', t)).toBe('rooms.sticker')
    for (const lang of ['en', 'fr', 'es', 'pt', 'de', 'sw']) {
      const { default: words } = await import(`../i18n/locales/parts/rooms/${lang}.js`)
      for (const s of STICKERS) expect(words.rooms[`sticker_${s.split('/')[1]}`], `${lang} ${s}`).toBeTruthy()
    }
  })
})

describe('following the newest', () => {
  function scroller() {
    let now = 1000
    return {
      follow: follower(() => now),
      pass: (ms) => (now += ms),
    }
  }
  const at = (scrollTop, scrollHeight = 1000, clientHeight = 200) => ({ scrollTop, scrollHeight, clientHeight })

  it('does not take the app’s own moves for the person scrolling', () => {
    const { follow, pass } = scroller()
    follow.ours(700) // going to the end smoothly, from far up
    expect(follow.moved(at(100))).toBe(true)
    pass(300)
    expect(follow.moved(at(400))).toBe(true)
    pass(300)
    expect(follow.moved(at(800))).toBe(true)
  })

  it('takes the person’s scrolling at once, even in the middle of a move of the app’s', () => {
    const { follow } = scroller()
    follow.ours(700)
    follow.theirs() // a wheel, a finger
    expect(follow.moved(at(300))).toBe(false)
    expect(follow.atEnd).toBe(false)
  })

  it('takes a move with no wheel or finger (the scrollbar) once the app’s own is over', () => {
    const { follow, pass } = scroller()
    follow.ours(80)
    pass(100)
    expect(follow.moved(at(100))).toBe(false)
    // Back near the end is at the end, whoever moved it.
    expect(follow.moved(at(760))).toBe(true)
  })

  it('stands at the end while reading the last few lines', () => {
    const { follow } = scroller()
    expect(follow.moved(at(745))).toBe(true)
    expect(follow.moved(at(730))).toBe(false)
  })
})

// Found walking rooms through as people meet them (2026-11).
describe('what people meet in a room', () => {
  async function joinARoom(extra) {
    const ws = await next('join', () => eng.join('ABC234', 'Amina'))
    ws.hear(welcome({ you: { id: 'g1', name: 'Amina' }, key: undefined, ...extra }))
    return ws
  }
  const settle = (ms = 400) => new Promise((r) => setTimeout(r, ms))

  it('a message the relay tidies (empty lines, hidden marks) is known when it comes back, and not sent again after a drop', async () => {
    const ws = await hostARoom()
    expect(eng.say('one\n\n\n\n\ntwo⁦')).toBe(true)
    const sent = ws.said('say')[0]
    expect(sent.text).toBe('one\n\ntwo')
    // What the relay passes back: the same words, and the mark.
    ws.hear({ t: 'said', id: 'abab0001', from: 'h1', name: 'Dan', text: 'one\n\ntwo', ref: sent.ref, at: NOW + 5 })
    ws.close(1006)
    const again = await next('create', () => {})
    again.hear(welcome())
    await settle()
    expect(again.said('say')).toHaveLength(0)
    expect(room.chat.filter((m) => m.kind === 'said')).toHaveLength(1)
  })

  it('one whose word never came goes again under the same mark, and the relay that had it lets it go', async () => {
    const ws = await hostARoom()
    eng.say('did this go?')
    const ref = ws.said('say')[0].ref
    ws.close(1006) // the line died before the relay's answer came
    const again = await next('create', () => {})
    again.hear(welcome())
    await until(() => again.said('say').length)
    expect(again.said('say')[0]).toMatchObject({ text: 'did this go?', ref })
    again.hear({ t: 'said-ok', ref, id: 'abab0002' })
    expect(room.holding).toBe(0)
    await settle()
    expect(again.said('say')).toHaveLength(1)
  })

  it('told too fast, the very message refused goes again in its turn', async () => {
    const ws = await hostARoom()
    eng.say('first')
    eng.say('second')
    const [a, b] = ws.said('say')
    ws.hear({ t: 'error', code: 'too-fast', wait: 0.1, ref: b.ref })
    ws.hear({ t: 'said', id: 'abab0003', from: 'h1', name: 'Dan', text: 'first', ref: a.ref, at: NOW + 5 })
    await until(() => ws.said('say').length === 3)
    expect(ws.said('say')[2]).toMatchObject({ text: 'second', ref: b.ref })
  })

  it('refused because the chat went off, its words come back to the box; refused for a limit, the chat is not called off', async () => {
    let ws = await joinARoom()
    eng.say('lost words?')
    let ref = ws.said('say')[0].ref
    ws.hear({ t: 'members', host: 'h1', members: [dan, amina, juma], ask: false, chat: false })
    ws.hear({ t: 'error', code: 'chat-off', ref })
    expect(room.draft).toBe('lost words?')
    expect(toasts.pop().msg).toBe('rooms.chatOffToast')
    eng.leave()
    ws = await joinARoom()
    eng.say('still here')
    ref = ws.said('say')[0].ref
    ws.hear({ t: 'members', host: 'h1', members: [dan, amina, juma], ask: false, chat: true, perms: { chat: 'admin' } })
    ws.hear({ t: 'error', code: 'chat-off', ref })
    expect(room.chatOn).toBe(true)
    expect(toasts.pop().msg).toBe('rooms.chatNotAllowed')
  })

  it('a device that had heard nothing yet asks, coming back, for what was said while it was away', async () => {
    const ws = await joinARoom()
    ws.close(1006)
    const again = await next('join', () => {})
    expect(again.said('join')[0].since).toBe(NOW - 1)
  })

  it('the same message twice is shown once', async () => {
    const ws = await hostARoom()
    const said = { t: 'said', id: 'abab0004', from: 'g1', name: 'Amina', text: 'once', at: NOW + 5 }
    ws.hear(said)
    ws.hear(said)
    expect(room.chat.filter((m) => m.kind === 'said')).toHaveLength(1)
  })

  it('one missed while away is shown at the time it was said; one changed that was never had is not shown', async () => {
    const ws = await hostARoom()
    ws.close(1006)
    const again = await next('create', () => {})
    again.hear(welcome())
    again.hear({ t: 'history', items: [
      { id: 'abab0005', from: 'g1', name: 'Amina', text: 'said before you came, changed since', edited: true, at: NOW - 600_000 },
      { id: 'abab0006', from: 'g1', name: 'Amina', text: 'two minutes ago', at: NOW + 1 },
    ] })
    const shown = room.chat.filter((m) => m.kind === 'said')
    expect(shown.map((m) => m.text)).toEqual(['two minutes ago'])
    expect(shown[0].local).toBeLessThanOrEqual(Date.now())
    expect(Math.abs(shown[0].local - (NOW + 1))).toBeLessThan(5000)
  })

  it('a message unsent while away is taken back, with its count', async () => {
    lookingNow = false
    const ws = await hostARoom()
    ws.hear({ t: 'said', id: 'abab0007', from: 'g1', name: 'Amina', text: 'oops', at: NOW + 5 })
    expect(room.unread).toBe(1)
    ws.close(1006)
    const again = await next('create', () => {})
    again.hear(welcome())
    again.hear({ t: 'history', items: [{ id: 'abab0007', from: 'g1', name: 'Amina', text: '', unsent: true, at: NOW + 5 }] })
    expect(room.chat.find((m) => m.id === 'abab0007').unsent).toBe(true)
    expect(room.unread).toBe(0)
  })

  it('after a restart, the chat comes back: what was seen without a sound or a count, what is new as new', async () => {
    lookingNow = false
    const saved = { code: 'ABC234', token: 'tok', key: 'k2.x.y.z', name: 'Dan', role: 'host', joinedAt: NOW - 60_000, since: NOW - 10_000, at: Date.now() }
    const ws = await next('create', () => eng.rejoin(saved))
    expect(ws.said('create')[0].since).toBe(NOW - 60_000)
    ws.hear(welcome())
    played.length = 0
    ws.hear({ t: 'history', items: [
      { id: 'abab0008', from: 'g1', name: 'Amina', text: 'seen before', at: NOW - 30_000 },
      { id: 'abab0009', from: 'h1', name: 'Dan', text: 'mine, seen', at: NOW - 20_000 },
      { id: 'abab000a', from: 'g1', name: 'Amina', text: 'new since', at: NOW - 5_000 },
    ] })
    expect(room.chat.filter((m) => m.kind === 'said').map((m) => m.text)).toEqual(['seen before', 'mine, seen', 'new since'])
    expect(room.unread).toBe(1)
    expect(played).toEqual(['message'])
    expect(notified.pop().text).toBe('new since')
    // And the next time back asks from the newest it has.
    ws.close(1006)
    const again = await next('create', () => {})
    expect(again.said('create')[0].since).toBe(NOW - 1)
  })

  it('keeps the newest message seen a moment after it comes, so a restart tells nothing seen as new', async () => {
    const ws = await hostARoom()
    ws.hear({ t: 'said', id: 'abab000b', from: 'g1', name: 'Amina', text: 'just now', at: NOW + 7000 })
    await until(() => JSON.parse(kept.get('dn.room')).since === NOW + 7000, 3000)
  })

  it('a name changed while the line was down is said again once back, and kept', async () => {
    const ws = await hostARoom()
    ws.close(1006)
    eng.rename('Daniel')
    const again = await next('create', () => {})
    again.hear(welcome()) // the relay still has "Dan"
    expect(again.said('rename')).toEqual([{ t: 'rename', name: 'Daniel' }])
    expect(kept.get('dn.roomName')).toBe('Daniel')
  })

  it('a reply from a notification shown before the admin made a new code still goes to the room', async () => {
    const ws = await hostARoom()
    ws.hear({ t: 'code', code: 'NEW234', codeEnds: NOW + 12 * 3600_000 })
    expect(eng.takeReply({ text: 'answering', re: '', room: 'ABC234', id: 'r9' })).toBe(true)
    expect(ws.said('say').pop()).toMatchObject({ text: 'answering', ref: 'r9' })
    expect(eng.takeReply({ text: 'another room', re: '', room: 'ZZZ999', id: 'r10' })).toBe(false)
  })

  it('a new code does not start another conversation on the phone, and a restart still knows the old code', async () => {
    lookingNow = false
    const ws = await hostARoom()
    ws.hear({ t: 'said', id: 'abab000c', from: 'g1', name: 'Amina', text: 'first', at: NOW + 5 })
    ws.hear({ t: 'code', code: 'NEW234', codeEnds: NOW + 12 * 3600_000 })
    ws.hear({ t: 'said', id: 'abab000d', from: 'g1', name: 'Amina', text: 'second', at: NOW + 6 })
    expect(notified.slice(-2).map((n) => n.conversation.roomId)).toEqual(['ABC234', 'ABC234'])
    const saved = JSON.parse(kept.get('dn.room'))
    expect(saved.codes).toEqual(['ABC234', 'NEW234'])
    eng.leave()
    const again = await next('create', () => eng.rejoin({ ...saved, at: Date.now() }))
    again.hear(welcome({ code: 'NEW234' }))
    expect(eng.takeReply({ text: 'from before the restart', re: '', room: 'ABC234', id: 'r12' })).toBe(true)
    expect(again.said('say').pop()).toMatchObject({ text: 'from before the restart', ref: 'r12' })
  })

  it('half an emoji is never sent: a long reply or name is cut whole', async () => {
    const ws = await hostARoom()
    const long = 'a'.repeat(eng.MAX_SAY - 1) + '😀'
    expect(eng.takeReply({ text: long, re: '', room: 'ABC234', id: 'r11' })).toBe(true)
    const text = ws.said('say').pop().text
    expect(text).toBe('a'.repeat(eng.MAX_SAY - 1))
    eng.keepName('b'.repeat(31) + '🎧')
    expect(kept.get('dn.roomName')).toBe('b'.repeat(31))
  })
})
