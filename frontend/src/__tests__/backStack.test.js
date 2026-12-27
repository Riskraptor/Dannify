import { describe, it, expect } from 'vitest'
import { createBackStack } from '/src/model/backStack'

const ROOTS = { home: '/', search: '/search', library: '/your-library', you: '/stats' }

function stack() {
  const b = createBackStack((id) => ROOTS[id])
  b.arrive({ name: 'Home', fullPath: '/' }, 'push')
  return b
}

describe('a phone’s way back', () => {
  it('steps back through the place you are in, then stops at Home', () => {
    const b = stack()
    b.arrive({ name: 'ExploreArtist', fullPath: '/explore/artist/A' }, 'push')
    b.arrive({ name: 'ExploreAlbum', fullPath: '/explore/album/B' }, 'push')
    expect(b.back()).toEqual({ path: '/explore/artist/A' })
    expect(b.back()).toEqual({ path: '/' })
    expect(b.atStart()).toBe(true)
    expect(b.back()).toBe(null)
  })

  it('does not go round the places again: switching is not a step back', () => {
    const b = stack()
    for (const id of ['search', 'library', 'home', 'search', 'library']) {
      const step = b.switchTo(id)
      b.arrive({ name: { search: 'Search', library: 'YourLibrary', home: 'Home' }[id], fullPath: step.path }, 'own')
    }
    // Library's first page: back goes Home, and Home's first page is the end.
    expect(b.back()).toEqual({ path: '/' })
    expect(b.tab).toBe('home')
    expect(b.back()).toBe(null)
  })

  it('keeps each place where it was left', () => {
    const b = stack()
    b.arrive({ name: 'ExploreArtist', fullPath: '/explore/artist/A' }, 'push')
    let step = b.switchTo('search')
    expect(step).toEqual({ path: '/search', restore: true })
    b.arrive({ name: 'Search', fullPath: '/search' }, 'own')
    b.arrive({ name: 'Search', fullPath: '/search?q=bien' }, 'replace')
    b.arrive({ name: 'ExploreArtist', fullPath: '/explore/artist/B' }, 'push')
    step = b.switchTo('home')
    expect(step.path).toBe('/explore/artist/A')
    b.arrive({ name: 'ExploreArtist', fullPath: step.path }, 'own')
    step = b.switchTo('search')
    expect(step.path).toBe('/explore/artist/B')
    b.arrive({ name: 'ExploreArtist', fullPath: step.path }, 'own')
    expect(b.back()).toEqual({ path: '/search?q=bien' })
    // Search's first page: back goes to Home as it was left.
    expect(b.back()).toEqual({ path: '/explore/artist/A' })
    expect(b.back()).toEqual({ path: '/' })
  })

  it('takes the place you are in back to its first page on a second tap', () => {
    const b = stack()
    b.arrive({ name: 'ExploreArtist', fullPath: '/explore/artist/A' }, 'push')
    b.arrive({ name: 'ExploreAlbum', fullPath: '/explore/album/B' }, 'push')
    expect(b.switchTo('home')).toEqual({ path: '/', restore: false })
    expect(b.depth()).toBe(1)
  })

  it('lets Now Playing make way for the artist it leads to', () => {
    const b = stack()
    b.arrive({ name: 'NowPlaying', fullPath: '/now-playing' }, 'push')
    b.arrive({ name: 'ExploreArtist', fullPath: '/explore/artist/A' }, 'push')
    expect(b.back()).toEqual({ path: '/' })
  })

  it('follows the browser’s own back (Now Playing closing itself)', () => {
    const b = stack()
    b.arrive({ name: 'Liked', fullPath: '/liked' }, 'push')
    b.arrive({ name: 'NowPlaying', fullPath: '/now-playing' }, 'push')
    b.arrive({ name: 'Liked', fullPath: '/liked' }, 'pop')
    expect(b.back()).toEqual({ path: '/' })
  })

  it('opens a link straight to a page with its place’s first page under it', () => {
    const b = createBackStack((id) => ROOTS[id])
    b.arrive({ name: 'ExploreArtist', fullPath: '/explore/artist/A' }, 'push')
    expect(b.back()).toEqual({ path: '/' })
    expect(b.back()).toBe(null)
  })

  it('opens on a page of a place (a shortcut, the notification) under that place', () => {
    const b = createBackStack((id) => ROOTS[id])
    b.arrive({ name: 'Library', fullPath: '/library' }, 'push')
    expect(b.tab).toBe('library')
    expect(b.back()).toEqual({ path: '/your-library' })
    expect(b.back()).toEqual({ path: '/' })
  })

  it('makes a place’s first page, reached by a link, that place', () => {
    const b = stack()
    b.arrive({ name: 'Stats', fullPath: '/stats' }, 'push')
    expect(b.tab).toBe('you')
    expect(b.back()).toEqual({ path: '/' })
  })

  it('keeps a long trail to a size, its first page always', () => {
    const b = stack()
    for (let i = 0; i < 200; i++) b.arrive({ name: 'ExploreArtist', fullPath: `/explore/artist/${i}` }, 'push')
    expect(b.depth()).toBe(60)
    expect(b.stacks.home[0].path).toBe('/')
  })
})
