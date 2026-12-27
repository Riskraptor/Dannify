// A phone's way back, Spotify's: each place on the bottom bar keeps its own
// pages. Back steps through the place you are in; at a place's first page it
// goes to Home, as Home was left; at Home's first page there is nowhere left,
// and the app steps aside (the music plays on). Going from place to place is
// not a step to come back through: before, every switch was one, and back
// went round the places again and again.
//
// Pure: it is told what came (and how), and says where back goes. The
// interface (model/ui.js) moves the router.

export const ROOT_TAB = { Home: 'home', Search: 'search', YourLibrary: 'library', Stats: 'you' }
export const TAB_ROOT = { home: 'Home', search: 'Search', library: 'YourLibrary', you: 'Stats' }
// Where a page belongs when it is the first one shown (the app opened on it
// by a shortcut, the notification or a restart): under its own place, not
// under Home, so the bar shows where you are and back goes to that place.
export const PLACE_OF = {
  Library: 'library', Liked: 'library', Downloads: 'library', Albums: 'library', Artists: 'library', Playlist: 'library',
  History: 'you', Recap: 'you',
  Mood: 'search',
  Radio: 'library', Podcasts: 'library', PodcastShow: 'library',
}

// Pages that make way for what they lead to: Now Playing's "Go to artist", a
// pasted link's page once it has opened what it found. Back from there goes
// to the page before them, not to them again.
const PASSING = new Set(['NowPlaying', 'Link'])
// Long enough for any real trail; a trail longer than this loses its oldest
// steps, never its first page.
const MOST = 60

export function createBackStack(rootPath) {
  const stacks = { home: [], search: [], library: [], you: [] }
  let tab = 'home'
  let started = false

  const top = (id) => stacks[id][stacks[id].length - 1]
  const rootOf = (id) => ({ name: TAB_ROOT[id], path: rootPath(id) })

  function settle(id, page) {
    const s = stacks[id]
    while (s.length > 1 && PASSING.has(s[s.length - 1].name)) s.pop()
    if (s.length && s[s.length - 1].path === page.path) return
    s.push(page)
    if (s.length > MOST) s.splice(1, s.length - MOST)
  }

  /** A page came. *how*: 'push' (a link), 'replace' (in place), 'pop' (the
   *  browser's own back, as Now Playing's close is) or 'own' (moved here by
   *  back() or switchTo()). */
  function arrive(to, how) {
    const page = { name: to.name, path: to.fullPath }
    const own = ROOT_TAB[to.name]
    if (!started) {
      started = true
      tab = own || PLACE_OF[to.name] || 'home'
      stacks[tab] = own ? [page] : [rootOf(tab), page]
      return
    }
    const s = stacks[tab]
    if (how === 'own' || (how === 'replace' && (!own || own === tab))) {
      if (s.length) s[s.length - 1] = page
      else s.push(page)
      return
    }
    if (how === 'pop') {
      for (const id of [tab, ...Object.keys(stacks).filter((x) => x !== tab)]) {
        const at = stacks[id].map((p) => p.path).lastIndexOf(page.path)
        if (at >= 0) {
          tab = id
          stacks[id].length = at + 1
          return
        }
      }
    }
    // A place's first page, reached any way: that place, from its start.
    if (own) {
      tab = own
      stacks[own] = [page]
      return
    }
    settle(tab, page)
  }

  /** Where back goes: { path } (the stacks moved there already), or null
   *  at Home's first page. */
  function back() {
    const s = stacks[tab]
    if (s.length > 1) {
      s.pop()
      return { path: top(tab).path }
    }
    if (tab !== 'home') {
      tab = 'home'
      if (!stacks.home.length) stacks.home = [rootOf('home')]
      return { path: top('home').path }
    }
    return null
  }

  /** The bottom bar: another place, as it was left (restore its scroll); the
   *  place you are in, its first page. */
  function switchTo(id) {
    if (id !== tab) {
      tab = id
      if (!stacks[id].length) stacks[id] = [rootOf(id)]
      return { path: top(id).path, restore: true }
    }
    stacks[id] = [rootOf(id)]
    return { path: stacks[id][0].path, restore: false }
  }

  return {
    arrive,
    back,
    switchTo,
    get tab() {
      return tab
    },
    depth: () => stacks[tab].length,
    /** Home's first page: back has nowhere left to go. */
    atStart: () => tab === 'home' && stacks.home.length <= 1,
    stacks,
  }
}
