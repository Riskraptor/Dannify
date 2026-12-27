import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'

// "Near you" is asked for ahead (as the way into Radio comes into sight) and
// the page then opens on that answer. Both must ask the same thing: the same
// country and the same time zone, or the page asks again and waits.

const asked = []
vi.mock('/src/config', () => ({ default: { PROTOCOL: 'http:', BACKEND: 'localhost', PORT: 1, BASEURL: '' } }))
vi.mock('/src/model/http', () => ({
  createClient: () => ({
    get: (path, opts = {}) => {
      asked.push({ path, params: { ...(opts.params || {}) } })
      return Promise.resolve({ data: { country: 'KE', place: { city: 'Nairobi' }, near: [], more: [] } })
    },
    post: () => Promise.resolve({ data: {} }),
  }),
}))
// The country found from the calendar comes later than the app's start; what
// is asked must not depend on it.
const regionChoice = ref('auto')
const region = ref('')
vi.mock('/src/model/occasions', () => ({ regionChoice, region }))

const api = await import('/src/model/radio/api')
const catalog = await import('/src/model/radio/catalog')

function nearAsked() {
  return asked.filter((a) => a.path === '/api/radio/near')
}

// Each test starts later than what the one before asked is kept for.
let clock = new Date('2026-11-11T08:00:00Z').getTime()

describe('near you, asked ahead and by the page', () => {
  beforeEach(() => {
    asked.length = 0
    regionChoice.value = 'auto'
    region.value = ''
    catalog.setRadioCountry('auto')
    clock += 10 * 60 * 1000
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(clock)
  })

  it('asks once, with the time zone and no country, and the page opens on that answer', async () => {
    api.warmRadio(true)
    region.value = 'KE' // found from the calendar after the app started
    const data = await api.nearStations()
    expect(nearAsked()).toEqual([{ path: '/api/radio/near', params: { country: '', zone: catalog.deviceZone(), limit: api.PAGE } }])
    expect(data.place.city).toBe('Nairobi')
    expect(api.nearParams()).toEqual({ country: '', zone: catalog.deviceZone() })
  })

  it('asks again only when the country is picked, here or in Settings', async () => {
    api.warmRadio(true)
    await api.nearStations()
    regionChoice.value = 'TZ'
    await api.nearStations()
    catalog.setRadioCountry('UG')
    await api.nearStations()
    await api.nearStations()
    expect(nearAsked().map((a) => a.params.country)).toEqual(['', 'TZ', 'UG'])
  })

  it('is not asked ahead for someone who never opened radio, unless asked to', () => {
    // (No storage here, so nothing says radio was used.)
    api.warmRadio(false)
    expect(nearAsked()).toEqual([])
  })
})
