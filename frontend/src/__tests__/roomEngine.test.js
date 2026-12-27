// A listening room, live (model/room/engine.js), over a stand-in for the
// relay's WebSocket: who comes and goes, who is typing, what is said and
// who it names, marks, a new code, and a relay from before all of it.
import { describe, it, expect, vi, beforeAll, beforeEach, afterAll } from 'vitest'
import { ref } from 'vue'

const toasts = []
const notified = []
const played = []
let lookingNow = false
vi.mock('/src/model/toast', () => ({ toast: (msg, opts) => toasts.push({ msg, opts }) }))
vi.mock('/src/model/notify', () => ({
  notify: (opts) => notified.push(opts),
  looking: () => lookingNow,
}))
vi.mock('/src/model/sounds', () => ({ play: (kind) => played.push(kind) }))
vi.mock('/src/desktop/bridge', () => ({ replyNotSent: () => {}, replySent: () => {}, repliesWaiting: async () => [], desktop: { isAndroid: false }, isAndroid: false }))
vi.mock('/src/model/control', async () => {
  const { ref: r } = await import('vue')
  return { stopIfOff: () => false, sayOff: () => {}, limits: r({ image_max: 1_500_000, file_max: 8_000_000 }) }
})
vi.mock('/src/model/account', () => ({ useAccount: () => ({ profile: { value: { name: 'Dan Test' } }, displayName: { value: 'Dan Test' } }) }))
vi.mock('/src/model/api', () => ({
  default: {
    getRoomsConfig: async () => ({ data: { servers: ['ws://relay.test/ws'], device: 'Phone' } }),
    search: async () => ({ data: [] }),
  },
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
  done: [],
  pause() {
    this.done.push('pause')
  },
  play() {
    this.done.push('play')
  },
  next() {
    this.done.push('next')
  },
  prev() {
    this.done.push('prev')
  },
  seek() {},
  setPlaybackRate() {},
  enqueueNext() {},
  playAt() {},
}
vi.mock('/src/model/player', () => ({ usePlayer: () => player, songToTrack: (s) => s }))
vi.mock('/src/model/player/queue', () => ({ setPlaylist: () => {} }))
const hooks = { room: null }
vi.mock('/src/model/player/transport', () => ({
  asRoom: (fn) => fn(),
  exactTime: () => 0,
  nudgeRate: () => {},
  setRoomHook: (fn) => {
    hooks.room = fn
  },
}))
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
  close() {
    this.readyState = 3
    if (this.onclose) this.onclose()
  }
  hear(msg) {
    this.onmessage({ data: JSON.stringify(msg) })
  }
  said(kind) {
    return this.sent.filter((m) => m.t === kind)
  }
}

const kept = new Map()
beforeAll(() => {
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal('fetch', async () => ({ ok: true }))
  vi.stubGlobal('document', { visibilityState: 'visible', addEventListener() {}, removeEventListener() {} })
  vi.stubGlobal('localStorage', {
    getItem: (k) => kept.get(k) ?? null,
    setItem: (k, v) => kept.set(k, String(v)),
    removeItem: (k) => kept.delete(k),
  })
})
afterAll(() => vi.unstubAllGlobals())

const { room } = await import('/src/model/room/state')
const eng = await import('/src/model/room/engine')

async function until(check, ms = 2000) {
  const end = Date.now() + ms
  while (!check()) {
    if (Date.now() > end) throw new Error('waited too long')
    await new Promise((r) => setTimeout(r, 5))
  }
}

const NOW = Date.now()
const FEATURES = ['typing', 'marks', 'mentions', 'renew', 'expiry']
const dan = { id: 'h1', name: 'Dan', host: true, away: false }
const amina = { id: 'g1', name: 'Amina', host: false, away: false }
const juma = { id: 'g2', name: 'Juma', host: false, away: false }
function welcome(extra = {}) {
  return {
    t: 'room', v: 2, features: FEATURES, code: 'ABC234', codeEnds: NOW + 12 * 3600_000, grace: 90, now: NOW,
    you: { id: 'h1', name: 'Dan' }, token: 'tok', host: 'h1', members: [dan], state: null, ask: false, chat: true,
    key: 'k2.x.y.z', ...extra,
  }
}
// A new connection, once it has said what it came for.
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

beforeEach(() => {
  toasts.length = 0
  notified.length = 0
  played.length = 0
  lookingNow = false
})

describe('a room hosted here', () => {
  let ws
  it('says it understands the newer messages, and learns what the relay can do', async () => {
    ws = await hostARoom()
    expect(ws.said('create')[0]).toMatchObject({ t: 'create', v: 3, name: 'Dan' })
    expect(room.status).toBe('in')
    expect(room.role).toBe('host')
    expect(room.features).toEqual(FEATURES)
    expect(Math.abs(room.codeEnds - (NOW + 12 * 3600_000))).toBeLessThan(2000)
    expect(room.grace).toBe(90)
    expect(JSON.parse(kept.get('dn.room')).code).toBe('ABC234')
  })

  it('writes who came, changed name, and went, with a sound', () => {
    eng.seePanel(true)
    ws.hear({ t: 'members', host: 'h1', members: [dan, amina, juma], ask: false, chat: true })
    // Coming one after another: one line.
    expect(room.chat.filter((m) => m.kind === 'line').map((m) => [m.what, m.names])).toEqual([['join', ['Amina', 'Juma']]])
    expect(played).toEqual(['join'])
    ws.hear({ t: 'members', host: 'h1', members: [dan, { ...amina, name: 'Ami' }], ask: false, chat: true })
    const lines = room.chat.filter((m) => m.kind === 'line').slice(-2)
    expect(lines.map((m) => [m.what, m.name, m.to])).toEqual([
      ['rename', 'Amina', 'Ami'],
      ['leave', 'Juma', undefined],
    ])
    expect(played).toContain('leave')
    ws.hear({ t: 'members', host: 'h1', members: [dan, amina], ask: false, chat: true })
  })

  it('shows who is typing until they say it, stop, or go', () => {
    ws.hear({ t: 'typing', from: 'g1', name: 'Amina', on: true })
    expect(room.typing.map((x) => x.name)).toEqual(['Amina'])
    ws.hear({ t: 'typing', from: 'h1', name: 'Dan', on: true }) // never yourself
    expect(room.typing).toHaveLength(1)
    ws.hear({ t: 'said', id: 'aaaa0001', from: 'g1', name: 'Amina', text: 'hello', at: NOW })
    expect(room.typing).toHaveLength(0)
    ws.hear({ t: 'typing', from: 'g1', name: 'Amina', on: true })
    ws.hear({ t: 'typing', from: 'g1', name: 'Amina', on: false })
    expect(room.typing).toHaveLength(0)
    ws.hear({ t: 'typing', from: 'g1', name: 'Amina', on: true })
    ws.hear({ t: 'members', host: 'h1', members: [dan, { ...amina, away: true }], ask: false, chat: true })
    expect(room.typing).toHaveLength(0)
    ws.hear({ t: 'members', host: 'h1', members: [dan, amina], ask: false, chat: true })
  })

  it('counts what was said while the chat was not in view, and tells of it', () => {
    eng.seePanel(false)
    eng.seeChat(false)
    room.unread = 0
    lookingNow = true
    ws.hear({ t: 'said', id: 'aaaa0002', from: 'g1', name: 'Amina', text: 'are you there', at: NOW })
    expect(room.unread).toBe(1)
    expect(room.bubbles.map((b) => b.text)).toEqual(['are you there'])
    expect(played).toEqual(['message'])
    expect(notified).toHaveLength(0) // on screen: the bubble is the word
    lookingNow = false
    ws.hear({ t: 'said', id: 'aaaa0003', from: 'g1', name: 'Amina', text: 'hello?', at: NOW })
    expect(notified[0]).toMatchObject({ title: 'Amina', text: 'hello?', tag: 'room-chat' })
    expect(notified[0].summary(3)).toBe('rooms.manyNew {"count":3}')
  })

  it('knows a mention by the relay’s word or by @name, and always tells it', () => {
    eng.seePanel(true)
    eng.seeChat(false)
    lookingNow = true
    ws.hear({ t: 'said', id: 'aaaa0004', from: 'g1', name: 'Amina', text: 'look', mentions: ['h1'], at: NOW })
    ws.hear({ t: 'said', id: 'aaaa0005', from: 'g1', name: 'Amina', text: 'hey @dan!', at: NOW })
    ws.hear({ t: 'said', id: 'aaaa0006', from: 'g1', name: 'Amina', text: 'mail dan@x.com', at: NOW })
    const last = room.chat.slice(-3)
    expect(last.map((m) => m.mentioned)).toEqual([true, true, false])
    expect(room.mentions).toBeGreaterThanOrEqual(2)
    expect(notified.filter((n) => n.tag === 'room-mention')).toHaveLength(2)
    expect(played.filter((k) => k === 'mention')).toHaveLength(2)
    // With the chat on screen and in front: no word, only the sound.
    notified.length = 0
    eng.seeChat(true)
    expect(room.unread).toBe(0)
    expect(room.mentions).toBe(0)
    ws.hear({ t: 'said', id: 'aaaa0007', from: 'g1', name: 'Amina', text: '@Dan again', at: NOW })
    expect(notified).toHaveLength(0)
    expect(room.unread).toBe(0)
  })

  it('never tells of what this device said itself', () => {
    ws.hear({ t: 'said', id: 'aaaa0008', from: 'h1', name: 'Dan', text: 'mine @Dan', at: NOW })
    const m = room.chat[room.chat.length - 1]
    expect(m.mine).toBe(true)
    expect(m.mentioned).toBe(false)
    expect(notified).toHaveLength(0)
    expect(played).toEqual(['sent'])
  })

  it('names the people a message is for, as the relay passes on', () => {
    expect(eng.say('hi @Amina, and @nobody')).toBe(true)
    // Each with its own mark, to know it when it comes back.
    expect(ws.said('say').pop()).toEqual({ t: 'say', text: 'hi @Amina, and @nobody', mentions: ['g1'], ref: expect.stringMatching(/^c[0-9a-z]+$/) })
    eng.say('plain')
    expect(ws.said('say').pop()).toEqual({ t: 'say', text: 'plain', ref: expect.stringMatching(/^c[0-9a-z]+$/) })
    expect(eng.say('   ')).toBe(false)
    eng.say('x'.repeat(400))
    expect(ws.said('say').pop().text).toHaveLength(eng.MAX_SAY)
  })

  it('says it is typing now and then, and that it stopped', () => {
    vi.useFakeTimers()
    try {
      const before = ws.said('typing').length
      eng.typing('h')
      eng.typing('he')
      eng.typing('hel')
      expect(ws.said('typing').slice(before)).toEqual([{ t: 'typing', on: true }])
      vi.advanceTimersByTime(3500)
      eng.typing('hell')
      expect(ws.said('typing').slice(before)).toHaveLength(2)
      vi.advanceTimersByTime(4100)
      expect(ws.said('typing').slice(before).pop()).toEqual({ t: 'typing', on: false })
      eng.typing('again')
      eng.typing('')
      expect(ws.said('typing').pop()).toEqual({ t: 'typing', on: false })
      eng.stopTyping() // already stopped: nothing more
      expect(ws.said('typing').slice(before).map((m) => m.on)).toEqual([true, true, false, true, false])
    } finally {
      vi.useRealTimers()
    }
  })

  it('puts marks on a message, takes them off, and hears others’', async () => {
    ws.hear({ t: 'said', id: 'bbbb0001', from: 'h1', name: 'Dan', text: 'mark me', at: NOW })
    played.length = 0
    expect(eng.mark('bbbb0001', '🔥')).toBe(true)
    expect(ws.said('mark').pop()).toEqual({ t: 'mark', id: 'bbbb0001', e: '🔥', on: true })
    const m = room.chat.find((x) => x.id === 'bbbb0001')
    expect(m.marks['🔥'].map((p) => p.id)).toEqual(['h1'])
    expect(eng.mark('bbbb0001', '🔥')).toBe(false) // too soon
    await new Promise((r) => setTimeout(r, 320))
    expect(eng.mark('bbbb0001', '🔥')).toBe(true)
    expect(ws.said('mark').pop().on).toBe(false)
    expect(m.marks['🔥']).toBeUndefined()
    expect(eng.mark('bbbb0001', '💩')).toBe(false)
    expect(eng.mark('nope', '🔥')).toBe(false)
    ws.hear({ t: 'mark', id: 'bbbb0001', e: '❤️', on: true, from: 'g1', name: 'Amina' })
    ws.hear({ t: 'mark', id: 'bbbb0001', e: '❤️', on: true, from: 'g1', name: 'Amina' }) // twice is once
    expect(m.marks['❤️'].map((p) => p.name)).toEqual(['Amina'])
    expect(played).toEqual(['reaction'])
  })

  it('makes a new code, and moves to the one the relay gives', () => {
    expect(eng.renew()).toBe(true)
    expect(ws.said('renew')).toHaveLength(1)
    ws.hear({ t: 'code', code: 'XYZ789', codeEnds: NOW + 12 * 3600_000 })
    expect(room.code).toBe('XYZ789')
    expect(room.chat[room.chat.length - 1]).toMatchObject({ kind: 'line', what: 'code' })
    expect(JSON.parse(kept.get('dn.room')).code).toBe('XYZ789')
  })

  it('hands the room on, and says who has it', () => {
    ws.hear({ t: 'members', host: 'g1', members: [dan, { ...amina, host: true }], ask: false, chat: true })
    expect(room.role).toBe('guest')
    expect(room.chat[room.chat.length - 1]).toMatchObject({ kind: 'line', what: 'host', name: 'Amina', me: false })
    ws.hear({ t: 'members', host: 'h1', members: [dan, amina], ask: false, chat: true })
    expect(room.chat[room.chat.length - 1]).toMatchObject({ kind: 'line', what: 'host', me: true })
  })

  it('keeps the place while the connection is gone, and goes back in', async () => {
    ws.close()
    expect(room.status).toBe('lost')
    expect(room.lostAt).toBeGreaterThan(0)
    await until(() => FakeSocket.last !== ws && FakeSocket.last.said('create').length, 3000)
    const again = FakeSocket.last
    expect(again.said('create')[0]).toMatchObject({ v: 3, code: 'XYZ789', key: 'k2.x.y.z', token: 'tok' })
    // The relay restarted meanwhile: everyone is back under a new id, and
    // that is nobody leaving or coming.
    const lines = room.chat.filter((m) => m.kind === 'line').length
    again.hear(welcome({ code: 'XYZ789', you: { id: 'h9', name: 'Dan' }, host: 'h9', members: [{ ...dan, id: 'h9' }] }))
    again.hear({ t: 'members', host: 'h9', members: [{ ...dan, id: 'h9' }, { ...amina, id: 'g9' }], ask: false, chat: true })
    expect(room.chat.filter((m) => m.kind === 'line').slice(lines).map((m) => m.what)).toEqual([])
    expect(room.status).toBe('in')
    expect(room.lostAt).toBe(0)
    ws = again
  })

  it('keeps trying when the relay does not know the room yet after a restart', async () => {
    const before = ws
    // Gone again; this time the relay answers that there is no such room
    // (its host has not brought it back yet).
    room.role = 'guest'
    eng.leave()
    const guest = await next('join', () => eng.join('XYZ789', 'Amina'))
    guest.hear({ ...welcome({ code: 'XYZ789', you: { id: 'g1', name: 'Amina' }, members: [dan, amina] }) })
    expect(room.role).toBe('guest')
    guest.close()
    expect(room.status).toBe('lost')
    await until(() => FakeSocket.last !== guest && FakeSocket.last.said('join').length, 3000)
    const retrying = FakeSocket.last
    expect(retrying.said('join')[0]).toMatchObject({ code: 'XYZ789', token: 'tok' })
    retrying.hear({ t: 'error', code: 'no-room' })
    expect(room.status).toBe('lost')
    expect(room.error).toBe('')
    await until(() => FakeSocket.last !== retrying && FakeSocket.last.said('join').length, 5000)
    FakeSocket.last.hear(welcome({ code: 'XYZ789', you: { id: 'g7', name: 'Amina' }, members: [dan, { ...amina, id: 'g7' }] }))
    expect(room.status).toBe('in')
    ws = FakeSocket.last
    expect(before).not.toBe(ws)
  })

  it('leaves and forgets it all', () => {
    eng.leave()
    expect(ws.said('leave')).toHaveLength(1)
    expect(room.status).toBe('idle')
    expect(room.chat).toEqual([])
    expect(room.features).toEqual([])
    expect(kept.has('dn.room')).toBe(false)
  })
})

describe('a code that does not open a room', () => {
  for (const [code, word, extra] of [
    ['no-room', 'rooms.noRoom'],
    ['old-code', 'rooms.oldCode'],
    ['code-ended', 'rooms.codeEnded'],
    ['slow-down', 'rooms.slowDownFor', { wait: 90 }],
    ['slow-down', 'rooms.slowDown'],
  ]) {
    it(`says why (${code}${extra ? ' with a wait' : ''})`, async () => {
      const ws = await next('join', () => eng.join('abc 234', 'Amina'))
      expect(ws.said('join')[0]).toMatchObject({ t: 'join', v: 3, code: 'ABC234', name: 'Amina' })
      ws.hear({ t: 'error', code, ...(extra || {}) })
      expect(room.status).toBe('idle')
      expect(room.error).toBe(word)
      if (extra) expect(room.errorParams.time).toMatch(/1 min|2 min/)
    })
  }

  it('says so when the host left them waiting at the door', async () => {
    const ws = await next('join', () => eng.join('ABC234', 'Amina'))
    ws.hear({ t: 'waiting', code: 'ABC234' })
    expect(room.status).toBe('waiting')
    ws.hear({ t: 'denied', why: 'wait' })
    expect(room.status).toBe('idle')
    expect(toasts.pop().msg).toBe('rooms.doorWaited')
  })
})

describe('a relay from before typing, marks and new codes', () => {
  it('is used as it is, without them', async () => {
    const ws = await hostARoom({ v: 1, features: undefined, codeEnds: undefined, grace: undefined })
    expect(room.features).toEqual([])
    expect(room.codeEnds).toBe(0)
    eng.typing('hello')
    expect(ws.said('typing')).toHaveLength(0)
    ws.hear({ t: 'said', id: 'cccc0001', from: 'g1', name: 'Amina', text: 'x', at: NOW })
    expect(eng.mark('cccc0001', '🔥')).toBe(false)
    expect(eng.renew()).toBe(false)
    // Its people find a mention by the name written.
    ws.hear({ t: 'members', host: 'h1', members: [dan, amina], ask: false, chat: true })
    ws.hear({ t: 'said', id: 'cccc0002', from: 'g1', name: 'Amina', text: '@Dan look', at: NOW })
    expect(room.chat[room.chat.length - 1].mentioned).toBe(true)
    eng.leave()
  })
})

describe('what somebody else in the room sends', () => {
  it('shows a picture only from where songs’ pictures come from', async () => {
    const ws = await next('join', () => eng.join('ABC234', 'Amina'))
    const state = {
      track: { id: 'dQw4w9WgXcQ', title: 'Song', artist: 'A', cover: 'https://tracker.example/p.png?who=amina' },
      queue: [{ id: 'aaaaaaaaaaa', title: 'Next', artist: 'B', cover: 'https://i.ytimg.com/vi/a/hq.jpg' }],
      playing: false, pos: 0, at: NOW, rate: 1, rev: 1,
    }
    ws.hear(welcome({ you: { id: 'g1', name: 'Amina' }, members: [dan, amina], key: undefined, state }))
    expect(room.now.track.cover).toBe('')
    expect(room.now.queue[0].cover).toBe('https://i.ytimg.com/vi/a/hq.jpg')
    eng.leave()
  })

  it('takes a suggestion with its picture cleaned, and none that is not a song', async () => {
    const ws = await hostARoom()
    ws.hear({ t: 'suggest', id: 's1', from: { id: 'g1', name: 'Amina' }, track: { id: 'dQw4w9WgXcQ', title: 'Song', cover: 'https://tracker.example/p.png' } })
    expect(room.suggestions[0].track.cover).toBe('')
    ws.hear({ t: 'suggest', id: 's2', from: { id: 'g1', name: 'Amina' }, track: 'nope' })
    expect(room.suggestions).toHaveLength(1)
    eng.leave()
  })
})


describe('a room from 5.0: who may do what', () => {
  const V3 = [...FEATURES, 'roles', 'commands', 'idle', 'edit', 'reply', 'stickers']
  const perms = (control) => ({ control, queue: 'everyone', chat: 'everyone', media: 'everyone', invite: 'everyone' })

  async function guestIn(control) {
    const ws = await next('join', () => eng.join('ABC234', 'Amina'))
    ws.hear(welcome({ you: { id: 'g1', name: 'Amina' }, members: [dan, amina], key: undefined, features: V3, perms: perms(control) }))
    ws.hear({ t: 'members', host: 'h1', members: [{ ...dan, role: 'admin' }, { ...amina, role: 'member' }], ask: false, chat: true, perms: perms(control) })
    return ws
  }

  it('a guest allowed to control pauses the whole room through the admin', async () => {
    const ws = await guestIn('everyone')
    expect(hooks.room('pause')).toBe(true)
    expect(ws.said('cmd')).toEqual([{ t: 'cmd', do: 'pause' }])
    eng.leave()
  })

  it('a guest not allowed pauses only here, and queues by suggesting', async () => {
    const ws = await guestIn('admin')
    expect(hooks.room('pause')).toBe(false)
    expect(ws.said('cmd')).toEqual([])
    eng.leave()
  })

  it('the admin carries out what a member asks, and the room hears it', async () => {
    const ws = await hostARoom({ features: V3 })
    player.done.length = 0
    ws.hear({ t: 'cmd', do: 'next', from: 'g1', name: 'Amina' })
    expect(player.done).toEqual(['next'])
    expect(room.chat[room.chat.length - 1]).toMatchObject({ kind: 'line', what: 'did', name: 'Amina', did: 'next' })
    eng.leave()
  })

  it('a refused move does not end the room', async () => {
    const ws = await guestIn('admin')
    ws.hear({ t: 'error', code: 'not-allowed', do: 'pause' })
    expect(room.status).toBe('in')
    expect(toasts.some((x) => x.msg === 'rooms.notAllowed')).toBe(true)
    eng.leave()
  })

  it('says why the admin changed', async () => {
    const ws = await guestIn('co')
    ws.hear({ t: 'host', host: 'g1', name: 'Amina', why: 'away' })
    ws.hear({ t: 'members', host: 'g1', members: [{ ...amina, host: true, role: 'admin' }], ask: false, chat: true })
    expect(room.chat[room.chat.length - 1]).toMatchObject({ what: 'host', why: 'away', was: 'Dan', me: true })
    expect(room.role).toBe('host')
    eng.leave()
  })

  it('music paused too long: reminded, then ended while the room stays', async () => {
    const ws = await guestIn('co')
    ws.hear({ t: 'idle', stage: 'remind', now: NOW, ends: NOW + 20 * 60_000 })
    expect(room.idle.stage).toBe('remind')
    player.done.length = 0
    ws.hear({ t: 'idle', stage: 'ended', now: NOW })
    expect(room.idle.stage).toBe('ended')
    expect(room.now).toBe(null)
    expect(player.done).toEqual(['pause'])
    expect(room.status).toBe('in')
    eng.leave()
  })

  it('edits, unsends, replies and stickers', async () => {
    const ws = await guestIn('co')
    ws.hear({ t: 'said', id: 'aaaa0001', from: 'h1', name: 'Dan', text: 'helo', at: NOW })
    ws.hear({ t: 'edited', id: 'aaaa0001', text: 'hello', at: NOW })
    const first = room.chat.find((m) => m.id === 'aaaa0001')
    expect([first.text, first.edited]).toEqual(['hello', true])
    ws.hear({ t: 'said', id: 'aaaa0002', from: 'h1', name: 'Dan', text: '', sticker: 'dannify/heart', re: 'aaaa0001', at: NOW })
    expect(room.chat.find((m) => m.id === 'aaaa0002')).toMatchObject({ sticker: 'dannify/heart', re: 'aaaa0001' })
    ws.hear({ t: 'unsent', id: 'aaaa0001' })
    expect(room.chat.find((m) => m.id === 'aaaa0001')).toMatchObject({ unsent: true, text: '' })
    expect(eng.say('yes', 'aaaa0002')).toBe(true)
    expect(ws.said('say').pop()).toMatchObject({ text: 'yes', re: 'aaaa0002' })
    expect(eng.sendSticker('dannify/party')).toBe(true)
    expect(ws.said('say').pop()).toMatchObject({ sticker: 'dannify/party' })
    expect(eng.editMessage('aaaa0003', 'fixed')).toBe(true)
    expect(ws.said('edit').pop()).toEqual({ t: 'edit', id: 'aaaa0003', text: 'fixed' })
    eng.leave()
  })
})

describe('nothing said is lost', () => {
  const V3 = [...FEATURES, 'roles', 'commands', 'idle', 'edit', 'reply', 'stickers']

  it('a message the relay says came too fast is sent again in its turn, in order', async () => {
    const ws = await hostARoom({ features: V3 })
    vi.useFakeTimers()
    try {
      expect(eng.say('one')).toBe(true)
      expect(eng.say('two')).toBe(true)
      ws.hear({ t: 'said', id: 'bbbb0001', from: 'h1', name: 'Dan', text: 'one', at: NOW })
      ws.hear({ t: 'error', code: 'too-fast', wait: 0.5 })
      expect(eng.say('three')).toBe(true) // waits behind the refused one
      expect(room.status).toBe('in')
      const before = ws.said('say').length
      vi.advanceTimersByTime(600)
      expect(ws.said('say').slice(before).map((m) => m.text)).toEqual(['two'])
      vi.advanceTimersByTime(900)
      expect(ws.said('say').slice(before).map((m) => m.text)).toEqual(['two', 'three'])
    } finally {
      vi.useRealTimers()
    }
    eng.leave()
  })

  it('back after the line dropped: asks for what it missed and shows it once', async () => {
    const ws = await hostARoom({ features: V3 })
    ws.hear({ t: 'said', id: 'cccc0001', from: 'g1', name: 'Amina', text: 'seen', at: NOW + 1000 })
    const again = await next('create', () => ws.close())
    expect(again.said('create')[0]).toMatchObject({ token: 'tok', since: NOW + 1000 })
    again.hear(welcome({ features: V3 }))
    played.length = 0
    again.hear({
      t: 'history',
      items: [
        { t: 'said', id: 'cccc0001', from: 'g1', name: 'Amina', text: 'seen, then changed', edited: true, at: NOW + 1000 },
        { t: 'said', id: 'cccc0002', from: 'g1', name: 'Amina', text: 'missed one', at: NOW + 2000 },
        { t: 'said', id: 'cccc0003', from: 'g1', name: 'Amina', text: '', unsent: true, at: NOW + 3000 },
      ],
    })
    const said = room.chat.filter((m) => m.kind === 'said')
    expect(said.map((m) => m.id)).toEqual(['cccc0001', 'cccc0002', 'cccc0003'])
    expect(said[0]).toMatchObject({ text: 'seen, then changed', edited: true })
    expect(said[2]).toMatchObject({ unsent: true })
    expect(played).toEqual(['message'])
    eng.leave()
  })
})

describe('after a restart', () => {
  it('a room remembered with the newest message seen asks for what came after it', async () => {
    const before = FakeSocket.last
    eng.rejoin({ code: 'ABC234', token: 'tok', name: 'Dan', role: 'guest', since: NOW + 5000, at: Date.now() })
    await until(() => FakeSocket.last && FakeSocket.last !== before && FakeSocket.last.readyState === 1 && FakeSocket.last.said('join').length)
    expect(FakeSocket.last.said('join')[0]).toMatchObject({ token: 'tok', since: NOW + 5000 })
    eng.leave()
  })
})

describe('pictures and files', () => {
  const V3 = [...FEATURES, 'roles', 'commands', 'idle', 'edit', 'reply', 'stickers', 'media']

  it('a file goes in parts, a few at a time, and is there once every part is taken', async () => {
    const ws = await hostARoom({ features: V3 })
    const going = eng.sendMedia(new File(['hello world!'], 'notes.txt', { type: 'text/plain' }), 'aaaa0001')
    await until(() => ws.said('media-start').length)
    expect(ws.said('media-start')[0]).toEqual({ t: 'media-start', kind: 'file', mime: 'text/plain', name: 'notes.txt', size: 12, re: 'aaaa0001' })
    expect(room.uploads).toHaveLength(1)
    ws.hear({ t: 'media-go', id: 'M'.repeat(24), part: 4 })
    await until(() => ws.said('media-part').length === 3)
    expect(ws.said('media-part').map((m) => m.n)).toEqual([0, 1, 2])
    expect(atob(ws.said('media-part')[0].data)).toBe('hell')
    ws.hear({ t: 'media-ok', id: 'M'.repeat(24), n: 0 })
    ws.hear({ t: 'media-ok', id: 'M'.repeat(24), n: 1 })
    ws.hear({ t: 'media-ok', id: 'M'.repeat(24), n: 2 })
    expect(await going).toBe(true)
    expect(room.uploads).toHaveLength(0)
    eng.leave()
  })

  it('a refused one is said, and the chat’s own messages are left alone', async () => {
    const ws = await hostARoom({ features: V3 })
    const going = eng.sendMedia(new File(['x'], 'big.bin', { type: 'application/octet-stream' }))
    await until(() => ws.said('media-start').length)
    ws.hear({ t: 'error', code: 'too-big', do: 'media', most: 1000 })
    expect(await going).toBe(false)
    expect(toasts.some((x) => x.msg.startsWith('rooms.mediaTooBig'))).toBe(true)
    expect(eng.say('still here')).toBe(true)
    expect(ws.said('say').pop()).toMatchObject({ text: 'still here' })
    eng.leave()
  })

  it('what arrives is fetched from the relay it came by', async () => {
    const ws = await hostARoom({ features: V3 })
    ws.hear({
      t: 'said', id: 'dddd0001', from: 'g1', name: 'Amina', text: '', at: NOW,
      media: { id: 'P'.repeat(24), kind: 'image', name: 'photo.webp', mime: 'image/webp', size: 2000, w: 4, h: 3, preview: 'javascript:x' },
    })
    const got = room.chat.find((m) => m.id === 'dddd0001')
    expect(got.media).toMatchObject({ kind: 'image', url: `http://relay.test/m/${'P'.repeat(24)}`, preview: '', w: 4, h: 3 })
    ws.hear({ t: 'unsent', id: 'dddd0001' })
    expect(room.chat.find((m) => m.id === 'dddd0001').media).toBe(null)
    eng.leave()
  })
})

describe('woken by the phone while put away', () => {
  it('pings on a line that is up, and never closes it for silence (a hidden page reads nothing)', () => {
    return hostARoom().then((ws) => {
      const pings = ws.said('ping').length
      eng.wakeUp()
      eng.wakeUp()
      eng.wakeUp()
      expect(ws.said('ping').length).toBe(pings + 3)
      expect(ws.readyState).toBe(1)
      eng.leave()
    })
  })

  it('a line that dropped is tried again at once, not when frozen timers would', async () => {
    const ws = await hostARoom()
    ws.readyState = 3 // dropped, and nothing told the page (it was asleep)
    const again = await next('create', () => eng.wakeUp())
    expect(again).not.toBe(ws)
    eng.leave()
  })
})

describe('what was sent, matched to what came back', () => {
  const V3 = [...FEATURES, 'roles', 'commands', 'idle', 'edit', 'reply', 'stickers', 'media']

  it('a picture coming back does not stand for a message, so the one refused is the one sent again', async () => {
    const ws = await hostARoom({ features: V3 })
    vi.useFakeTimers()
    try {
      eng.say('A')
      eng.say('B')
      ws.hear({ t: 'said', id: 'eeee0001', from: 'h1', name: 'Dan', text: '', at: NOW, media: { id: 'Q'.repeat(24), kind: 'image', name: 'p.webp', mime: 'image/webp', size: 9 } })
      ws.hear({ t: 'said', id: 'eeee0002', from: 'h1', name: 'Dan', text: 'A', at: NOW })
      ws.hear({ t: 'error', code: 'too-fast', wait: 0.3 })
      const before = ws.said('say').length
      vi.advanceTimersByTime(400)
      expect(ws.said('say').slice(before).map((m) => m.text)).toEqual(['B'])
    } finally {
      vi.useRealTimers()
    }
    eng.leave()
  })

  it('what was on its way when the line dropped goes again, unless the missed ones show it arrived', async () => {
    const ws = await hostARoom({ features: V3 })
    eng.say('arrived')
    eng.say('lost on the way')
    const again = await next('create', () => ws.close())
    again.hear(welcome({ features: V3 }))
    again.hear({ t: 'history', items: [{ t: 'said', id: 'ffff0001', from: 'h1', name: 'Dan', text: 'arrived', at: NOW + 10 }] })
    await until(() => again.said('say').length >= 1)
    expect(again.said('say').map((m) => m.text)).toEqual(['lost on the way'])
    eng.leave()
  })
})

describe('the beat', () => {
  const V3 = [...FEATURES, 'roles', 'commands', 'idle', 'edit', 'reply', 'stickers', 'media', 'beat']

  it('a guest takes the last state with the new place in the song', async () => {
    const ws = await next('join', () => eng.join('ABC234', 'Amina'))
    ws.hear(welcome({ you: { id: 'g1', name: 'Amina' }, members: [dan, amina], key: undefined, features: V3 }))
    const track = { id: 'dQw4w9WgXcQ', title: 'A song', artist: 'Someone', duration: 200 }
    ws.hear({ t: 'state', state: { track, playing: true, pos: 10, at: NOW, rate: 1, queue: [], rev: 2 } })
    expect(room.now).toMatchObject({ pos: 10, playing: true })
    ws.hear({ t: 'beat', pos: 42, at: NOW + 1000, playing: false, rate: 1, rev: 2 })
    expect(room.now).toMatchObject({ pos: 42, playing: false })
    expect(room.now.track.title).toBe('A song')
    eng.leave()
  })
})

describe('an answer typed into a phone’s notification', () => {
  it('goes into the room it was about', async () => {
    if (room.status !== 'idle') eng.leave()
    const ws = await hostARoom()
    expect(eng.takeReply({ text: 'on my way', re: '', room: 'ABC234' })).toBe(true)
    expect(ws.said('say').map((m) => m.text)).toContain('on my way')
  })

  it('does not go into another room, left since', () => {
    const before = FakeSocket.last.said('say').length
    expect(eng.takeReply({ text: 'meant for the old room', re: '', room: 'ZZZ999' })).toBe(false)
    expect(FakeSocket.last.said('say')).toHaveLength(before)
  })

  it('waits for the line when it is down, and goes when it is back', async () => {
    const ws = FakeSocket.last
    ws.close()
    expect(room.status).toBe('lost')
    expect(eng.takeReply({ text: 'said with the line down', re: '', room: 'ABC234' })).toBe(true)
    await until(() => FakeSocket.last !== ws && FakeSocket.last.readyState === 1, 8000)
    FakeSocket.last.hear(welcome())
    await until(() => FakeSocket.last.said('say').some((m) => m.text === 'said with the line down'), 8000)
  })

  it('is refused with no room to say it in, so the phone can say so', () => {
    eng.leave()
    expect(eng.takeReply({ text: 'nobody here', re: '', room: 'ABC234' })).toBe(false)
    expect(eng.takeReply({ text: 'nobody here', re: '' })).toBe(false)
  })
})
