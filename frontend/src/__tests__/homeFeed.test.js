import { beforeEach, describe, expect, it, vi } from 'vitest'

// Home: what was last seen at once, the newer one behind it, and a week before
// old shelves are not worth showing.

const stored = new Map()
globalThis.localStorage = {
  getItem: (key) => (stored.has(key) ? stored.get(key) : null),
  setItem: (key, value) => stored.set(key, String(value)),
  removeItem: (key) => stored.delete(key),
  clear: () => stored.clear(),
}

const answers = []
vi.mock('/src/model/api', () => ({
  default: {
    getHomeFeed: vi.fn((limit, fresh) => {
      const next = answers.shift()
      return next ? next(limit, fresh) : Promise.reject(new Error('no answer'))
    }),
  },
}))

const ONE = [{ title: 'Quick picks', items: [{ type: 'song', video_id: 'aaaaaaaaaaa' }] }]
const TWO = [{ title: 'Listen again', items: [{ type: 'song', video_id: 'bbbbbbbbbbb' }] }]
const DAY = 24 * 60 * 60 * 1000

async function freshModule() {
  vi.resetModules()
  const { useHomeFeed } = await import('/src/model/home')
  const API = (await import('/src/model/api')).default
  API.getHomeFeed.mockClear()
  return { feed: useHomeFeed(), API }
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0))

describe('the home feed', () => {
  beforeEach(() => {
    localStorage.clear()
    answers.length = 0
  })

  it('takes the newer feed when the backend says one is coming', async () => {
    let release
    answers.push(() => Promise.resolve({ data: { sections: ONE, signed_in: false, refreshing: true } }))
    answers.push((limit, fresh) => {
      expect(fresh).toBe(true)
      return new Promise((resolve) => {
        release = () => resolve({ data: { sections: TWO, signed_in: false } })
      })
    })
    const { feed, API } = await freshModule()
    await feed.load(true)
    // The last good one is on screen, and nothing is said to be loading.
    expect(feed.sections.value).toEqual(ONE)
    expect(feed.loading.value).toBe(false)
    expect(API.getHomeFeed).toHaveBeenCalledTimes(2)
    release()
    await flush()
    expect(feed.sections.value).toEqual(TWO)
    expect(JSON.parse(localStorage.getItem('dannify.home.v1')).sections).toEqual(TWO)
  })

  it('does not ask again when nothing newer is coming', async () => {
    answers.push(() => Promise.resolve({ data: { sections: ONE, signed_in: false } }))
    const { feed, API } = await freshModule()
    await feed.load(true)
    await flush()
    expect(API.getHomeFeed).toHaveBeenCalledTimes(1)
  })

  it('keeps what is on screen when the newer one fails', async () => {
    answers.push(() => Promise.resolve({ data: { sections: ONE, signed_in: false, refreshing: true } }))
    answers.push(() => Promise.reject(new Error('the line went')))
    const { feed } = await freshModule()
    await feed.load(true)
    await flush()
    expect(feed.sections.value).toEqual(ONE)
    expect(feed.error.value).toBe('')
  })

  it('paints a feed a few days old at once, and not one past a week', async () => {
    localStorage.setItem('dannify.home.v1', JSON.stringify({ sections: ONE, signedIn: false, ts: Date.now() - 6 * DAY }))
    let module = await freshModule()
    expect(module.feed.sections.value).toEqual(ONE)
    localStorage.setItem('dannify.home.v1', JSON.stringify({ sections: ONE, signedIn: false, ts: Date.now() - 8 * DAY }))
    module = await freshModule()
    expect(module.feed.sections.value).toEqual([])
  })
})
