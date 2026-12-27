// A new song's lyrics are "on their way" from the moment it starts, though
// they are asked for a moment later: the panel shows them loading, never
// "No lyrics found", and an answer still out for the song before is dropped.
import { describe, it, expect, vi, beforeEach } from 'vitest'

let release = null
vi.mock('/src/model/api', () => ({
  default: {
    // Held until the test lets it go: an answer that arrives late.
    getLyrics: () => new Promise((resolve) => (release = () => resolve({ data: { synced: [{ time: 1, text: 'old song' }] } }))),
  },
}))
vi.mock('/src/model/player/transport', () => ({ play: () => {}, seek: () => {} }))

const state = await import('/src/model/player/state')
const lyrics = await import('/src/model/player/lyrics')

describe('a new song', () => {
  beforeEach(() => {
    state.playlist.value = [{ type: 'stream', title: 'First', artist: 'Someone', duration: 200 }]
    state.currentIndex.value = 0
  })

  it('shows its lyrics loading until they are asked for and answered', () => {
    lyrics.lyricsLines.value = [{ time: 1, text: 'the last song' }]
    lyrics.expectLyrics(true)
    expect(lyrics.lyricsLines.value).toEqual([])
    expect(lyrics.lyricsLoading.value).toBe(true)
  })

  it('has nothing to wait for when it is a station', () => {
    lyrics.expectLyrics(false)
    expect(lyrics.lyricsLoading.value).toBe(false)
  })

  it('drops an answer still out for the song before', async () => {
    const asked = lyrics.loadLyricsForCurrent()
    // The next song starts before the first one's lyrics come back.
    state.playlist.value = [{ type: 'stream', title: 'Second', artist: 'Someone', duration: 200 }]
    lyrics.expectLyrics(true)
    release()
    await asked
    expect(lyrics.lyricsLines.value).toEqual([])
    // Still on their way: the second song's own lookup has not run yet.
    expect(lyrics.lyricsLoading.value).toBe(true)
  })
})
