// While this device controls another, the lyrics are that device's song, lit
// at where it is there; this device's own come back with the controls.
import { describe, it, expect, vi } from 'vitest'
import { nextTick } from 'vue'

const asked = []
vi.mock('/src/model/api', () => ({
  default: {
    getLyrics: async (params) => {
      asked.push(params)
      const there = params.title === 'There'
      return { data: { synced: [{ time: 0, text: there ? 'one there' : 'one here' }, { time: 20, text: there ? 'two there' : 'two here' }] } }
    },
  },
}))
const pressed = []
vi.mock('/src/model/player/transport', () => ({ play: () => pressed.push('play'), seek: (s) => pressed.push(['seek', s]) }))

const state = await import('/src/model/player/state')
const lyrics = await import('/src/model/player/lyrics')
const settle = async () => {
  await nextTick()
  await new Promise((r) => setTimeout(r, 0))
}

describe('lyrics for the device controlled', () => {
  it('are that song’s, lit at where it is there, and this device’s own come back', async () => {
    state.playlist.value = [{ type: 'stream', title: 'Here', artist: 'Me', duration: 200 }]
    state.currentIndex.value = 0
    state.currentTime.value = 1
    await lyrics.loadLyricsForCurrent()
    expect(lyrics.lyricsLines.value[0].text).toBe('one here')

    const there = { type: 'stream', title: 'There', artist: 'You', duration: 180, video_id: 'dQw4w9WgXcQ' }
    lyrics.lyricsElsewhere.value = { track: there, at: 25, playing: true }
    await settle()
    expect(asked.at(-1)).toMatchObject({ title: 'There', artist: 'You', duration: 180, video_id: 'dQw4w9WgXcQ' })
    expect(lyrics.lyricsLines.value[1].text).toBe('two there')
    expect(lyrics.activeLyricIndex.value).toBe(1)

    // This device's own clock (a frame drawn here) does not move the line.
    lyrics.updateActiveLyric(1)
    expect(lyrics.activeLyricIndex.value).toBe(1)
    // Four times a second, the same song a little further on: no new fetch.
    const fetched = asked.length
    lyrics.lyricsElsewhere.value = { track: there, at: 2, playing: false }
    await settle()
    expect(asked.length).toBe(fetched)
    expect(lyrics.activeLyricIndex.value).toBe(0)

    // A line tapped: sought there, and played there since it is paused there.
    lyrics.seekToLyric(1)
    expect(pressed).toEqual([['seek', 20], 'play'])

    lyrics.lyricsElsewhere.value = null
    await settle()
    expect(asked.at(-1)).toMatchObject({ title: 'Here' })
    expect(lyrics.lyricsLines.value[0].text).toBe('one here')
  })
})
