// A lyric line lights when it is heard, not when the song's own clock
// reaches it: the sound's way out (more over Bluetooth) is taken off.
import { describe, it, expect, vi } from 'vitest'

vi.mock('/src/model/api', () => ({ default: {} }))
vi.mock('/src/model/player/transport', () => ({ play: () => {}, seek: () => {} }))

const state = await import('/src/model/player/state')
const lyrics = await import('/src/model/player/lyrics')

describe('the line that is lit', () => {
  it('follows what is heard', () => {
    lyrics.lyricsLines.value = [
      { time: 10, text: 'first' },
      { time: 12, text: 'second' },
    ]
    state.heardDelay.value = 0
    lyrics.updateActiveLyric(11.8)
    expect(lyrics.activeLyricIndex.value).toBe(1) // a quarter second early, as before
    state.heardDelay.value = 0.3 // Bluetooth: heard 0.3 s behind
    lyrics.updateActiveLyric(11.8)
    expect(lyrics.activeLyricIndex.value).toBe(0)
    lyrics.updateActiveLyric(12.1)
    expect(lyrics.activeLyricIndex.value).toBe(1)
    state.heardDelay.value = 0
  })
})
