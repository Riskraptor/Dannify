import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { createSearchRun } from '/src/model/searchRun'

// Typing quickly, on a network that answers in whatever order it likes.

function deferred() {
  let resolve, reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

const answer = (name) => ({ data: { songs: [{ video_id: name, name }], artists: [], albums: [], playlists: [] } })
const flush = () => new Promise((r) => setTimeout(r, 0))

function setUp({ offline = false, network = false } = {}) {
  const asked = []
  const waiting = []
  const state = ref({ query: '', data: { songs: [], artists: [], albums: [], playlists: [] }, activeTab: 'all', searching: false, loaded: false })
  const flags = { loading: ref(false), searching: ref(false), failed: ref(false), offline: ref(false), detail: ref('') }
  const shown = []
  const run = createSearchRun({
    state,
    flags,
    ask: (q, signal) => {
      const d = deferred()
      asked.push({ q, signal, ...d })
      return d.promise
    },
    isOffline: () => offline,
    probe: () => {},
    failedForNetwork: async () => network,
    whenOnline: (fn) => waiting.push(fn),
    onResults: (data) => shown.push(data),
  })
  return { run, state, flags, asked, waiting, shown }
}

describe('a newer search', () => {
  it('is never overwritten by an older reply', async () => {
    const { run, state, asked, flags } = setUp()
    run.load('sau')
    run.load('saut')
    run.load('sauti sol')
    expect(asked.map((a) => a.q)).toEqual(['sau', 'saut', 'sauti sol'])
    // The newest answers first, the older ones afterwards.
    asked[2].resolve(answer('sauti sol'))
    await flush()
    asked[0].resolve(answer('sau'))
    asked[1].resolve(answer('saut'))
    await flush()
    expect(state.value.data.songs[0].name).toBe('sauti sol')
    expect(state.value.query).toBe('sauti sol')
    expect(flags.searching.value).toBe(false)
    expect(state.value.searching).toBe(false)
  })

  it('stays searching while only an older reply has come', async () => {
    const { run, state, asked, flags } = setUp()
    run.load('sau')
    run.load('sauti')
    asked[0].resolve(answer('sau'))
    await flush()
    expect(state.value.data.songs).toEqual([])
    expect(flags.searching.value).toBe(true)
    expect(flags.loading.value).toBe(true)
    asked[1].resolve(answer('sauti'))
    await flush()
    expect(state.value.data.songs[0].name).toBe('sauti')
    expect(flags.searching.value).toBe(false)
    expect(flags.loading.value).toBe(false)
  })

  it('calls off the ones before it', () => {
    const { run, asked } = setUp()
    run.load('sau')
    run.load('sauti')
    expect(asked[0].signal.aborted).toBe(true)
    expect(asked[1].signal.aborted).toBe(false)
  })

  it('is not failed by an older one failing, called off or not', async () => {
    const { run, state, asked, flags } = setUp({ network: true })
    run.load('sau')
    run.load('sauti')
    asked[0].reject(new Error('aborted'))
    await flush()
    expect(flags.failed.value).toBe(false)
    expect(flags.offline.value).toBe(false)
    asked[1].resolve(answer('sauti'))
    await flush()
    expect(state.value.data.songs[0].name).toBe('sauti')
    expect(flags.failed.value).toBe(false)
  })

  it('is not told offline by an older failure still being looked into', async () => {
    let answerCheck
    const state = ref({ query: '', data: { songs: [], artists: [], albums: [], playlists: [] }, activeTab: 'all', loaded: false })
    const flags = { loading: ref(false), searching: ref(false), failed: ref(false), offline: ref(false), detail: ref('') }
    const asked = []
    const run = createSearchRun({
      state,
      flags,
      ask: (q) => {
        const d = deferred()
        asked.push(d)
        return d.promise
      },
      isOffline: () => false,
      probe: () => {},
      failedForNetwork: () => new Promise((r) => (answerCheck = r)),
      whenOnline: () => {},
    })
    run.load('a')
    asked[0].reject(new Error('down'))
    await flush()
    run.load('ab')
    answerCheck(true)
    await flush()
    expect(flags.offline.value).toBe(false)
    expect(flags.failed.value).toBe(false)
    expect(flags.searching.value).toBe(true)
  })
})

describe('the box emptied', () => {
  it('stays empty when the answer to what was in it arrives', async () => {
    const { run, state, asked, flags } = setUp()
    run.load('sauti')
    run.load('')
    expect(flags.searching.value).toBe(false)
    expect(state.value.searching).toBe(false)
    asked[0].resolve(answer('sauti'))
    await flush()
    expect(state.value.data.songs).toEqual([])
    expect(state.value.query).toBe('')
  })
})

describe('nothing is left spinning', () => {
  it('after an answer', async () => {
    const { run, asked, flags, state } = setUp()
    run.load('sauti')
    asked[0].resolve(answer('sauti'))
    await flush()
    expect(flags.loading.value).toBe(false)
    expect(flags.searching.value).toBe(false)
    expect(state.value.searching).toBe(false)
  })

  it('after a failure, which says so and waits for the connection', async () => {
    const { run, asked, flags, waiting, state } = setUp({ network: true })
    run.load('sauti')
    asked[0].reject(new Error('down'))
    await flush()
    expect(flags.searching.value).toBe(false)
    expect(state.value.searching).toBe(false)
    expect(flags.offline.value).toBe(true)
    expect(flags.failed.value).toBe(true)
    // Back online: it runs by itself.
    waiting[0]()
    expect(asked.length).toBe(2)
    expect(asked[1].q).toBe('sauti')
  })

  it('when known to be offline', () => {
    const { run, asked, flags, state } = setUp({ offline: true })
    run.load('sauti')
    expect(asked).toEqual([])
    expect(flags.offline.value).toBe(true)
    expect(flags.searching.value).toBe(false)
    expect(state.value.searching).toBe(false)
  })

  it('the connection coming back runs only the newest search', () => {
    const { run, waiting, asked } = setUp({ offline: true })
    run.load('sau')
    run.load('sauti')
    expect(waiting.length).toBe(2)
    waiting[0]()
    expect(asked).toEqual([]) // an old one, dropped
  })
})

describe('asking again', () => {
  it('does not ask for what is already on screen', async () => {
    const { run, asked } = setUp()
    run.load('sauti')
    asked[0].resolve(answer('sauti'))
    await flush()
    run.load('sauti')
    expect(asked.length).toBe(1)
  })

  it('keeps the results up while a newer query loads', async () => {
    const { run, asked, flags, state } = setUp()
    run.load('sauti')
    asked[0].resolve(answer('sauti'))
    await flush()
    run.load('sauti sol')
    expect(flags.loading.value).toBe(false) // no skeleton over them
    expect(flags.searching.value).toBe(true)
    expect(state.value.data.songs[0].name).toBe('sauti')
  })
})


describe('songs first', () => {
  function setUpFirst() {
    const whole = []
    const first = []
    const state = ref({ query: '', data: { songs: [], artists: [], albums: [], playlists: [] }, activeTab: 'all', searching: false, loaded: false })
    const flags = { loading: ref(false), searching: ref(false), failed: ref(false), offline: ref(false), detail: ref('') }
    const run = createSearchRun({
      state,
      flags,
      ask: () => {
        const d = deferred()
        whole.push(d)
        return d.promise
      },
      askFirst: () => {
        const d = deferred()
        first.push(d)
        return d.promise
      },
      isOffline: () => false,
      probe: () => {},
      failedForNetwork: async () => false,
      whenOnline: () => {},
    })
    return { run, whole, first, state, flags }
  }
  const songs = (name) => ({ data: { songs: [{ video_id: name, name }] } })
  const all = (name) => ({ data: { songs: [{ video_id: name, name }], artists: [{ name: `${name} artist` }], albums: [], playlists: [] } })

  it('shows the songs as soon as they come, then the whole answer', async () => {
    const { run, whole, first, state, flags } = setUpFirst()
    run.load('malaika')
    first[0].resolve(songs('malaika'))
    await flush()
    expect(state.value.data.songs[0].name).toBe('malaika')
    expect(flags.loading.value).toBe(false)
    expect(flags.searching.value).toBe(true)
    whole[0].resolve(all('malaika'))
    await flush()
    expect(state.value.data.artists[0].name).toBe('malaika artist')
    expect(flags.searching.value).toBe(false)
  })

  it('songs that come after the whole answer change nothing', async () => {
    const { run, whole, first, state } = setUpFirst()
    run.load('malaika')
    whole[0].resolve(all('whole'))
    await flush()
    first[0].resolve(songs('late'))
    await flush()
    expect(state.value.data.songs[0].name).toBe('whole')
  })

  it('songs of an older search are never shown', async () => {
    const { run, first, state } = setUpFirst()
    run.load('mala')
    run.load('malaika')
    first[0].resolve(songs('mala'))
    await flush()
    expect(state.value.data.songs).toEqual([])
    first[1].resolve(songs('malaika'))
    await flush()
    expect(state.value.data.songs[0].name).toBe('malaika')
  })

  it('that part failing says nothing: the whole answer still comes', async () => {
    const { run, whole, first, state, flags } = setUpFirst()
    run.load('malaika')
    first[0].reject(new Error('no'))
    await flush()
    expect(flags.failed.value).toBe(false)
    whole[0].resolve(all('malaika'))
    await flush()
    expect(state.value.data.songs[0].name).toBe('malaika')
  })
})

describe('a line too weak to finish', () => {
  function setUpBoth() {
    const whole = []
    const first = []
    const state = ref({ query: '', data: { songs: [], artists: [], albums: [], playlists: [] }, activeTab: 'all', searching: false, loaded: false })
    const flags = { loading: ref(false), searching: ref(false), failed: ref(false), offline: ref(false), detail: ref(''), slow: ref(false) }
    const run = createSearchRun({
      state,
      flags,
      ask: (q, signal) => {
        const d = deferred()
        whole.push({ q, signal, ...d })
        // As the real request does when it is called off.
        signal.addEventListener('abort', () => d.reject(Object.assign(new Error('canceled'), { name: 'CanceledError' })))
        return d.promise
      },
      askFirst: (q, signal) => {
        const d = deferred()
        first.push({ q, signal, ...d })
        return d.promise
      },
      isOffline: () => false,
      probe: () => {},
      failedForNetwork: async () => false,
      whenOnline: () => {},
    })
    return { run, state, flags, whole, first }
  }

  it('says so when the songs could not get through, without waiting for the rest', async () => {
    const { run, flags, whole, first } = setUpBoth()
    run.load('sauti')
    first[0].reject(Object.assign(new Error('down'), { response: { status: 503, data: { detail: 'unreachable' } } }))
    await flush()
    expect(whole[0].signal.aborted).toBe(true)
    expect(flags.failed.value).toBe(true)
    expect(flags.detail.value).toBe('slow')
    expect(flags.searching.value).toBe(false)
    expect(flags.loading.value).toBe(false)
  })

  it('says so when the songs ran out of time too', async () => {
    const { run, flags, first } = setUpBoth()
    run.load('sauti')
    first[0].reject(Object.assign(new Error('timeout'), { code: 'ECONNABORTED' }))
    await flush()
    expect(flags.failed.value).toBe(true)
    expect(flags.detail.value).toBe('slow')
  })

  it('a song that got through and a rest that did not still shows the song', async () => {
    const { run, state, flags, whole, first } = setUpBoth()
    run.load('sauti')
    first[0].resolve(answer('sauti'))
    await flush()
    expect(state.value.data.songs[0].name).toBe('sauti')
    expect(flags.loading.value).toBe(false)
    expect(whole[0].signal.aborted).toBe(false)
  })

  it('says it is still looking after a while, and stops saying so', async () => {
    vi.useFakeTimers()
    try {
      const { run, flags, whole } = setUpBoth()
      run.load('sauti')
      vi.advanceTimersByTime(4000)
      expect(flags.slow.value).toBe(false)
      vi.advanceTimersByTime(2000)
      expect(flags.slow.value).toBe(true)
      whole[0].resolve(answer('sauti'))
      await vi.advanceTimersByTimeAsync(1)
      expect(flags.slow.value).toBe(false)
      expect(flags.searching.value).toBe(false)
    } finally {
      vi.useRealTimers()
    }
  })

  it('another search starts the wait over', () => {
    vi.useFakeTimers()
    try {
      const { run, flags } = setUpBoth()
      run.load('sau')
      vi.advanceTimersByTime(4000)
      run.load('sauti')
      vi.advanceTimersByTime(4000)
      expect(flags.slow.value).toBe(false)
      vi.advanceTimersByTime(2000)
      expect(flags.slow.value).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('the page opening', () => {
  it('asks once, though it is told twice', () => {
    const { run, asked } = setUp()
    run.load('sauti')
    run.load('sauti')
    expect(asked.length).toBe(1)
    expect(asked[0].signal.aborted).toBe(false)
  })

  it('asks again when it is told to', () => {
    const { run, asked } = setUp()
    run.load('sauti')
    run.load('sauti', true)
    expect(asked.length).toBe(2)
  })
})

describe('artists who share a name', () => {
  function setUpSettling() {
    const asked = []
    const settled = []
    const state = ref({ query: '', data: { songs: [], artists: [], albums: [], playlists: [] }, activeTab: 'all', searching: false, loaded: false })
    const flags = { loading: ref(false), searching: ref(false), failed: ref(false), offline: ref(false), detail: ref('') }
    const run = createSearchRun({
      state,
      flags,
      ask: (q, signal) => {
        const d = deferred()
        asked.push({ q, signal, ...d })
        return d.promise
      },
      askSettled: (q, signal) => {
        const d = deferred()
        settled.push({ q, signal, ...d })
        return d.promise
      },
      isOffline: () => false,
      probe: () => {},
      failedForNetwork: async () => false,
      whenOnline: () => {},
    })
    return { run, state, asked, settled }
  }
  const twin = (id) => ({ browse_id: id, name: 'Mavokali' })

  it('do not hold the search up: they are told apart once that comes', async () => {
    const { run, state, asked, settled } = setUpSettling()
    run.load('mavokali')
    asked[0].resolve({ data: { songs: [], artists: [twin('UCvideos'), twin('UCsongs')], albums: [{ browse_id: 'A' }], playlists: [], settling: true } })
    await flush()
    expect(state.value.data.artists.map((a) => a.browse_id)).toEqual(['UCvideos', 'UCsongs'])
    expect(settled.map((s) => s.q)).toEqual(['mavokali'])
    settled[0].resolve({ data: { songs: [], artists: [twin('UCsongs'), twin('UCvideos')], albums: [], playlists: [] } })
    await flush()
    expect(state.value.data.artists.map((a) => a.browse_id)).toEqual(['UCsongs', 'UCvideos'])
    // Only the artists: the rest of the page stays as it was shown.
    expect(state.value.data.albums).toEqual([{ browse_id: 'A' }])
  })

  it('are not asked again for an answer that did not say so', async () => {
    const { run, asked, settled } = setUpSettling()
    run.load('sauti')
    asked[0].resolve(answer('sauti'))
    await flush()
    expect(settled).toEqual([])
  })

  it('from an older search never land on a newer one', async () => {
    const { run, state, asked, settled } = setUpSettling()
    run.load('mavokali')
    asked[0].resolve({ data: { songs: [], artists: [twin('UCvideos')], albums: [], playlists: [], settling: true } })
    await flush()
    run.load('bien')
    expect(settled[0].signal.aborted).toBe(true)
    asked[1].resolve({ data: { songs: [], artists: [{ browse_id: 'UCbien', name: 'Bien' }], albums: [], playlists: [] } })
    await flush()
    settled[0].resolve({ data: { artists: [twin('UCsongs')] } })
    await flush()
    expect(state.value.data.artists.map((a) => a.browse_id)).toEqual(['UCbien'])
  })
})
