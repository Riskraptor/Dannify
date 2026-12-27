// A lookup that goes wrong is not "none found": the panel says the lyrics did
// not load, with a way to ask again, and a reload over words already shown
// keeps them and says how it went.
import { describe, it, expect, vi, beforeEach } from 'vitest'

let answer = null
vi.mock('/src/model/api', () => ({
  default: {
    getLyrics: async () => {
      if (answer instanceof Error) throw answer
      return { data: answer }
    },
  },
}))
vi.mock('/src/model/player/transport', () => ({ play: () => {}, seek: () => {} }))

const state = await import('/src/model/player/state')
const lyrics = await import('/src/model/player/lyrics')

function refused(status, data) {
  return Object.assign(new Error('refused'), { response: { status, data } })
}

describe('a lookup that went wrong', () => {
  beforeEach(() => {
    state.playlist.value = [{ type: 'stream', title: 'A song', artist: 'Someone', duration: 200 }]
    state.currentIndex.value = 0
  })

  it('is told apart from none found, and forgotten by the next answer', async () => {
    answer = refused(500, { detail: 'boom' })
    await lyrics.loadLyricsForCurrent()
    expect(lyrics.lyricsFailed.value).toBe(true)
    expect(lyrics.lyricsLines.value).toEqual([])

    answer = { synced: [], plain: null }
    await lyrics.loadLyricsForCurrent()
    expect(lyrics.lyricsFailed.value).toBe(false)

    answer = new TypeError('Failed to fetch')
    await lyrics.loadLyricsForCurrent()
    expect(lyrics.lyricsFailed.value).toBe(true)
    answer = { synced: [{ time: 1, text: 'hello' }] }
    await lyrics.loadLyricsForCurrent()
    expect(lyrics.lyricsFailed.value).toBe(false)
    expect(lyrics.lyricsLines.value[0].text).toBe('hello')
  })

  it('is not a failure when the owner has switched lyrics off', async () => {
    answer = refused(403, { detail: 'switched_off', feature: 'lyrics' })
    await lyrics.loadLyricsForCurrent()
    expect(lyrics.lyricsFailed.value).toBe(false)
  })

  it('on a reload keeps the words shown, and says it came to nothing', async () => {
    answer = { synced: [{ time: 1, text: 'kept' }] }
    await lyrics.loadLyricsForCurrent()
    answer = refused(502, {})
    expect(await lyrics.refreshLyrics()).toBe(false)
    expect(lyrics.lyricsLines.value[0].text).toBe('kept')
    expect(lyrics.lyricsFailed.value).toBe(false)
    answer = { synced: [{ time: 1, text: 'new' }] }
    expect(await lyrics.refreshLyrics()).toBe(true)
    expect(lyrics.lyricsLines.value[0].text).toBe('new')
  })
})
