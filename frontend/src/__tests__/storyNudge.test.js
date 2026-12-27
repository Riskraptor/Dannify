import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

// Weeks that start where the listener is, and Your Soundtrack found: what is
// worth showing, when, and how quietly (model/weekStart.js, storyNudge.js).

const env = vi.hoisted(() => ({
  plays: { week: 0, month: 0, year: 0 },
  weekTop: { now: null, then: null },
  ever: { plays: 0, seconds: 0, first: 0 },
  lastWeek: { seconds: 0 },
  asked: [],
  toasts: [],
  store: {},
}))
vi.mock('/src/model/occasions', () => ({ region: ref('KE') }))
vi.mock('/src/model/api', () => ({
  default: {
    coverFileURL: (file) => `/cover?file=${file}`,
    getStory: vi.fn((period, year, ago, weekStart) => {
      env.asked.push({ period, ago, weekStart })
      const top = period === 'week' ? (ago ? env.weekTop.then : env.weekTop.now) : null
      return Promise.resolve({
        data: {
          plays: env.plays[period],
          seconds: 3600,
          start: `${period}-${ago}`,
          top_artists: top ? [top] : [],
          top_songs: [],
        },
      })
    }),
  },
}))
vi.mock('/src/model/listens', () => ({
  fetchStats: vi.fn((days) => Promise.resolve(days ? env.lastWeek : env.ever)),
}))
vi.mock('/src/model/navigate', () => ({ navigate: vi.fn() }))
vi.mock('/src/model/toast', () => ({ toast: (msg, opts) => env.toasts.push({ msg, opts }) }))
vi.mock('/src/i18n', () => ({ t: (key, p) => (p && p.month ? `${key}:${p.month}` : key), currentLocale: ref('en') }))
vi.mock('/src/router', () => ({ default: { push: vi.fn() } }))

beforeEach(() => {
  vi.resetModules()
  env.asked.length = 0
  env.toasts.length = 0
  env.store = {}
  env.plays = { week: 0, month: 0, year: 0 }
  env.weekTop = { now: null, then: null }
  env.ever = { plays: 0, seconds: 0, first: 0 }
  env.lastWeek = { seconds: 0 }
  vi.stubGlobal('localStorage', {
    getItem: (k) => env.store[k] ?? null,
    setItem: (k, v) => (env.store[k] = String(v)),
    removeItem: (k) => delete env.store[k],
  })
})

describe('a moment’s picture', () => {
  it('asks the app for a saved song’s, never the disk', async () => {
    const { momentCover } = await import('../model/storyNudge.js')
    expect(momentCover({ cover: 'file:Sauti Sol - Melanin.mp3' })).toBe('/cover?file=Sauti Sol - Melanin.mp3')
    expect(momentCover({ cover: 'https://example.com/a.jpg' })).toBe('https://example.com/a.jpg')
    expect(momentCover({})).toBe('')
    expect(momentCover(null)).toBe('')
  })
})

describe('the first day of the week', () => {
  it('follows the country', async () => {
    const { weekStartFor } = await import('../model/weekStart.js')
    expect(weekStartFor('US')).toBe(6)
    expect(weekStartFor('DE')).toBe(0)
    expect(weekStartFor('', 'en-GB')).toBe(0)
    expect(weekStartFor('nonsense', '')).toBe(0)
  })

  it('counts a day from it', async () => {
    const { dayOfWeek } = await import('../model/weekStart.js')
    const sunday = new Date(2026, 9, 18)
    expect(dayOfWeek(sunday, 6)).toBe(0)
    expect(dayOfWeek(sunday, 0)).toBe(6)
    expect(dayOfWeek(new Date(2026, 9, 19), 0)).toBe(0)
  })
})

const DAY = 86400000
const T = new Date(2026, 9, 22, 10).getTime()
const LONG_AGO = (T - 90 * DAY) / 1000

describe('which moment', () => {
  it('puts the first story before everything', async () => {
    const { pickMoment } = await import('../model/storyNudge.js')
    const m = pickMoment({ first: { period: 'week' }, week: { start: 'w' }, month: { start: 'm' } }, {}, T)
    expect(m.kind).toBe('first')
  })

  it('never shows one twice', async () => {
    const { pickMoment } = await import('../model/storyNudge.js')
    const facts = { week: { start: '2026-10-19' } }
    expect(pickMoment(facts, {}, T).id).toBe('week:2026-10-19')
    expect(pickMoment(facts, { seen: { 'week:2026-10-19': T } }, T)).toBe(null)
  })

  it('keeps to the big ones for someone who keeps putting them away', async () => {
    const { pickMoment } = await import('../model/storyNudge.js')
    const memory = { dismissed: [T - DAY, T - 2 * DAY, T - 3 * DAY] }
    expect(pickMoment({ week: { start: 'w' } }, memory, T)).toBe(null)
    expect(pickMoment({ month: { start: 'm' } }, memory, T).kind).toBe('month')
    // A month on, they are forgiven.
    expect(pickMoment({ week: { start: 'w' } }, memory, T + 31 * DAY).kind).toBe('week')
  })

  it('does not point out a new top artist to someone who looks often', async () => {
    const { pickMoment } = await import('../model/storyNudge.js')
    const facts = { top: { name: 'Zuchu', count: 9, start: 'w' } }
    expect(pickMoment(facts, {}, T).kind).toBe('top')
    expect(pickMoment(facts, { opened: T - DAY }, T)).toBe(null)
  })

  it('lets a small one wait while another is still up', async () => {
    const { pickMoment } = await import('../model/storyNudge.js')
    const memory = { current: { id: 'hours:10', at: T - 3600_000 } }
    const facts = { hours: { hours: 10 }, top: { name: 'Zuchu', count: 9, start: 'w' } }
    expect(pickMoment(facts, memory, T).id).toBe('hours:10')
    const seen = { ...memory, seen: { 'hours:10': T } }
    // Its turn comes a day and a half after the last one went up.
    expect(pickMoment(facts, seen, T)).toBe(null)
    expect(pickMoment(facts, seen, T + 2 * DAY).kind).toBe('top')
  })
})

describe('what is found', () => {
  it('finds the week gone early in the week, and a milestone just crossed', async () => {
    env.ever = { plays: 400, seconds: 26 * 3600, first: LONG_AGO }
    env.lastWeek = { seconds: 3 * 3600 }
    env.plays.week = 30
    const { gatherFacts } = await import('../model/storyNudge.js')
    // Monday the 19th: Kenya's weeks start on Sunday, so it is the second day.
    const facts = await gatherFacts(new Date(2026, 9, 19, 10), { opened: T })
    expect(facts.week.start).toBe('week-1')
    expect(facts.hours).toEqual({ hours: 25 })
    expect(facts.first).toBeUndefined()
    expect(env.asked[0]).toEqual({ period: 'week', ago: 1, weekStart: 6 })
  })

  it('offers a first story to someone who has never opened it', async () => {
    env.ever = { plays: 40, seconds: 3 * 3600, first: (T - 5 * DAY) / 1000 }
    env.lastWeek = { seconds: 3 * 3600 }
    env.plays.week = 20
    const { gatherFacts } = await import('../model/storyNudge.js')
    const facts = await gatherFacts(new Date(T), {})
    expect(facts.first.period).toBe('week')
  })

  it('says nothing of a quiet stretch', async () => {
    env.ever = { plays: 400, seconds: 9 * 3600, first: LONG_AGO }
    env.plays.week = 3
    env.plays.month = 10
    const { gatherFacts } = await import('../model/storyNudge.js')
    const facts = await gatherFacts(new Date(2026, 10, 2, 10), { opened: T })
    expect(facts).toEqual({})
  })

  it('names a new artist at the top once the week is under way', async () => {
    env.ever = { plays: 400, seconds: 9 * 3600, first: LONG_AGO }
    env.weekTop = { now: { name: 'Zuchu', plays: 12, cover: '' }, then: { name: 'Sauti Sol', plays: 20 } }
    const { gatherFacts } = await import('../model/storyNudge.js')
    const facts = await gatherFacts(new Date(2026, 9, 22, 10), { opened: T })
    expect(facts.top).toEqual({ name: 'Zuchu', count: 12, cover: '', start: 'week-0' })
  })
})

describe('telling', () => {
  it('toasts a new one once with Home out of sight, and opening it counts as seen', async () => {
    env.ever = { plays: 400, seconds: 9 * 3600, first: LONG_AGO }
    env.plays.month = 80
    env.store['dn.soundtrack'] = JSON.stringify({ opened: T - 20 * DAY })
    const { nudgeStories, moment, openMoment } = await import('../model/storyNudge.js')
    const nov2 = new Date(2026, 10, 2, 10)
    expect((await nudgeStories(nov2)).kind).toBe('month')
    expect(env.toasts[0].msg).toBe('story.momentMonth:October')
    await nudgeStories(nov2)
    expect(env.toasts).toHaveLength(1)
    expect(moment.value.kind).toBe('month')
    openMoment()
    expect(moment.value).toBe(null)
    expect(await nudgeStories(nov2)).toBe(null)
  })

  it('stays out of the way on Home, where the card is', async () => {
    env.ever = { plays: 400, seconds: 9 * 3600, first: LONG_AGO }
    env.plays.month = 80
    env.store['dn.soundtrack'] = JSON.stringify({ opened: T - 20 * DAY })
    const { nudgeStories } = await import('../model/storyNudge.js')
    expect((await nudgeStories(new Date(2026, 10, 2, 10), { onHome: true })).kind).toBe('month')
    expect(env.toasts).toHaveLength(0)
  })
})
