// Running a search from the box: the newest thing typed is the only one whose
// answer counts.
//
// Search-as-you-type sends a request every few hundred milliseconds and the
// answers come back in whatever order the network likes. An answer to anything
// but the newest question is dropped, and the request is called off as well: a
// phone can only have so many open at once, and each older one still running
// holds up the one that matters.

/**
 * @param state   the shared ref of {query, data, activeTab, searching, loaded}
 * @param flags   refs of the page's look: loading, searching, failed, offline,
 *                detail ('slow' when the line could not finish it in time), slow
 *                (still waiting, for long enough to say so)
 * @param ask     (query, signal) => promise of {data}
 * @param askFirst (query, signal) => promise of {data: {songs}}: the part of the
 *                answer that comes soonest, shown until the whole of it is here
 * @param askSettled (query, signal) => promise of {data}: asked when the whole
 *                answer says `settling` (artists who share a name not yet told
 *                apart); its artists take the place of the ones shown
 * @param isOffline       () => whether the connection is known to be gone
 * @param probe           () => take a look at the connection again
 * @param failedForNetwork (err) => promise of whether it was the connection
 * @param whenOnline      (fn) => run fn when the connection is back
 * @param onResults       (data) => the answer has been shown
 */
export function createSearchRun({ state, flags, ask, askFirst, askSettled, isOffline, probe, failedForNetwork, whenOnline, onResults }) {
  const EMPTY = () => ({ songs: [], artists: [], albums: [], playlists: [] })
  const SOFT_AGE_MS = 60_000
  const SLOW_AFTER_MS = 5000
  let turn = 0
  let slowTimer = 0
  let fetchedAt = 0
  let running = null

  function callOffOlder() {
    if (running) running.abort()
    running = null
  }

  function settle() {
    clearTimeout(slowTimer)
    if (flags.slow) flags.slow.value = false
    flags.loading.value = false
    flags.searching.value = false
    state.value.searching = false
  }

  const hasAny = () => {
    const d = state.value.data || {}
    return !!(
      (d.songs && d.songs.length) ||
      (d.artists && d.artists.length) ||
      (d.albums && d.albums.length) ||
      (d.playlists && d.playlists.length)
    )
  }

  async function load(q, force = false) {
    const query = (q || '').trim()
    // Already being asked: the page opening asked twice (mounted, then activated),
    // and on a weak line the same search ran twice, one against the other.
    if (!force && query && running && state.value.query === query && state.value.searching) return
    const sameAsShown = state.value.loaded && state.value.query === query
    if (!force && sameAsShown) {
      // Results are already on screen. Past a minute, refresh them in place so
      // coming back to a search does not show yesterday's answer forever.
      if (Date.now() - fetchedAt > SOFT_AGE_MS) load(query, true)
      return
    }
    const hadResults = hasAny()
    state.value.query = query
    // From here on this is the newest question, even if it is no question at
    // all: a box just emptied must not fill up with the answer to what was in it.
    const mine = ++turn
    callOffOlder()
    flags.failed.value = false
    flags.offline.value = false
    flags.detail.value = ''
    if (!query) {
      state.value.data = EMPTY()
      state.value.loaded = true
      settle()
      return
    }
    // If each keystroke blanked the page to a skeleton, typing a title would
    // strobe between grey boxes and results. So results stay put and only the
    // quiet "searching" line moves; the skeleton is for when there is genuinely
    // nothing on screen yet.
    const refreshing = sameAsShown && state.value.data.songs.length > 0
    flags.loading.value = !refreshing && !hadResults
    flags.searching.value = true
    state.value.searching = true
    // Resetting to the "All" tab mid-typing yanks the user out of the tab they
    // chose. Only do it when the results they were looking at are gone anyway.
    if (!refreshing && !hadResults) state.value.activeTab = 'all'
    // Known to be offline: said at once, with what is saved above it, rather
    // than after the search has waited the seconds it takes to give up. It
    // runs by itself once the connection is back, and a look is taken now in
    // case it already is.
    if (isOffline() && !refreshing) {
      flags.offline.value = true
      flags.failed.value = true
      settle()
      whenOnline(() => {
        if (mine === turn && flags.failed.value) load(query, true)
      })
      probe()
      return
    }
    const controller = typeof AbortController === 'function' ? new AbortController() : null
    running = controller
    let whole = false
    let lineFailed = false
    // Taking its time: said, rather than a page that may have stopped.
    clearTimeout(slowTimer)
    if (flags.slow) {
      flags.slow.value = false
      slowTimer = setTimeout(() => {
        if (mine === turn) flags.slow.value = true
      }, SLOW_AFTER_MS)
    }
    if (askFirst) {
      // Songs first: what most searches are for, a round trip away, with the
      // rest of the search still on its way. The whole answer takes over.
      askFirst(query, controller ? controller.signal : undefined).then(
        (res) => {
          const songs = res && res.data && res.data.songs
          if (mine !== turn || whole || !songs || !songs.length) return
          clearTimeout(slowTimer)
          if (flags.slow) flags.slow.value = false
          state.value.data = { ...EMPTY(), ...(hadResults ? state.value.data : null), songs }
          state.value.loaded = true
          flags.loading.value = false
          if (onResults) onResults({ songs })
        },
        (err) => {
          // Not even the songs got through: the rest has the same line to work
          // with, and there is no use waiting twice as long to hear so.
          const noWay = err && (err.code === 'ECONNABORTED' || (err.response && err.response.status === 503))
          if (mine !== turn || whole || !noWay || !controller) return
          lineFailed = true
          controller.abort()
        }
      )
    }
    try {
      const res = await ask(query, controller ? controller.signal : undefined)
      whole = true
      if (mine !== turn) return // a newer keystroke won
      state.value.data = res.data
      state.value.loaded = true
      fetchedAt = Date.now()
      if (onResults) onResults(res.data)
      if (askSettled && res.data && res.data.settling) {
        // Shown without waiting on artists who share a name; they are told
        // apart in a moment, and only the artists change when they are.
        askSettled(query, controller ? controller.signal : undefined).then(
          (more) => {
            const artists = more && more.data && more.data.artists
            if (mine !== turn || !Array.isArray(artists)) return
            state.value.data = { ...state.value.data, artists, settling: false }
          },
          () => {} // the artists stay as they were shown
        )
      }
    } catch (e) {
      if (mine !== turn) return
      // "No connection" is said as that, not as "something went wrong", and the
      // search runs again by itself once the connection is back. Found out
      // before anything is shown, so the wrong one does not flash up first.
      const off = await failedForNetwork(e)
      if (mine !== turn) return
      flags.offline.value = off
      flags.failed.value = true
      const said = e.response && e.response.status
      flags.detail.value = lineFailed || said === 503 || (e && e.code === 'ECONNABORTED')
        ? 'slow'
        : (e.response && e.response.data && e.response.data.detail) || ''
      if (off) {
        whenOnline(() => {
          if (mine === turn && flags.failed.value) load(query, true)
        })
      }
    } finally {
      if (mine === turn) settle()
    }
  }

  return { load, hasAny }
}
