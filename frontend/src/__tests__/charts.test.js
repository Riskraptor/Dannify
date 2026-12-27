// The charts follow the listener's country (model/charts.js): on a first
// start the country is found a moment after Home first asks, and Home showed
// the world's charts to someone in Kenya until it did.
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { nextTick } from 'vue'

const asked = []
vi.mock('/src/model/api', () => ({
  default: {
    exploreCharts: (code) => {
      asked.push(code)
      return Promise.resolve({ data: { code: code || 'ZZ', playlists: [{ title: `Top ${code || 'ZZ'}` }] } })
    },
    exploreNew: () => Promise.resolve({ data: { albums: [] } }),
  },
}))
vi.mock('/src/model/connectivity', () => ({ failedForNetwork: async () => false, whenOnline: () => {} }))

const kept = new Map()
globalThis.localStorage = {
  getItem: (k) => (kept.has(k) ? kept.get(k) : null),
  setItem: (k, v) => kept.set(k, String(v)),
  removeItem: (k) => kept.delete(k),
  clear: () => kept.clear(),
}

const settle = async () => {
  for (let i = 0; i < 6; i++) {
    await nextTick()
    await Promise.resolve()
  }
}

describe('the charts and the listener’s country', () => {
  beforeEach(() => {
    asked.length = 0
  })

  it('load again for a country chosen after they first loaded, and not twice for the same', async () => {
    const { regionChoice } = await import('/src/model/occasions')
    const { loadCharts, useCharts } = await import('/src/model/charts')
    regionChoice.value = 'auto'
    await settle()
    asked.length = 0
    regionChoice.value = 'US'
    await settle()
    await loadCharts()
    await settle()
    expect(asked.at(-1)).toBe('US')
    regionChoice.value = 'KE'
    await settle()
    expect(asked.at(-1)).toBe('KE')
    expect(useCharts().data.value.code).toBe('KE')
    const before = asked.length
    await loadCharts()
    expect(asked.length).toBe(before)
  })
})
