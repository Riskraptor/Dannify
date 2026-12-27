// A station's first song, whatever list it was started from: its id found
// wherever the row keeps it, and its name and artists under the names the
// player reads. A library song started its station nameless, and a device
// controlled from here said it could not find the song.
import { describe, it, expect, vi } from 'vitest'

vi.mock('/src/model/api', () => ({ default: { getRadio: async () => ({ data: { songs: [] } }) } }))
vi.mock('/src/model/player/transport', () => ({ playAt: () => {} }))
vi.mock('/src/model/player/queue', () => ({ setPlaylist: () => {} }))
vi.mock('/src/model/library', () => ({ useLibrary: () => ({ tracks: { value: [] } }) }))
vi.mock('/src/model/prefetch', () => ({ warmStream: () => {} }))
vi.mock('/src/model/player/makeTrack', () => ({ trackFromSong: (s) => ({ title: s.name, video_id: s.video_id }) }))

const { radioSeedSong } = await import('/src/model/player/radio')

describe('a station started from a row', () => {
  it('takes a library song by its own field names', () => {
    const row = {
      title: 'Ozalima',
      artistText: 'Mbosso',
      artists: [{ name: 'Mbosso', local: true }],
      cover: '/cover/x',
      duration: 201,
      raw: { file: 'Mbosso - Ozalima.dnf', title: 'Ozalima', artist: 'Mbosso', video_id: 'abcdefghijk' },
    }
    const song = radioSeedSong(row)
    expect(song.video_id).toBe('abcdefghijk')
    expect(song.name).toBe('Ozalima')
    expect(song.artists).toEqual(['Mbosso'])
    expect(song.duration).toBe(201)
  })

  it('finds the id on the row’s track when the raw song has none', () => {
    const row = { title: 'Wewe', artistText: 'Harmonize', raw: { title: 'Wewe' }, track: { video_id: 'ZYXWVUTSRQP' } }
    expect(radioSeedSong(row).video_id).toBe('ZYXWVUTSRQP')
    expect(radioSeedSong(row).artists).toEqual(['Harmonize'])
  })

  it('takes a plain song as it is', () => {
    const song = radioSeedSong({ name: 'Mayday', artists: [{ name: 'Fally Ipupa' }], song_id: 'QQQQQQQQQQQ' })
    expect(song.video_id).toBe('QQQQQQQQQQQ')
    expect(song.artists).toEqual(['Fally Ipupa'])
  })

  it('has no station for a song with no YouTube id', () => {
    expect(radioSeedSong({ title: 'Home video', raw: { file: 'a.dnf' } })).toBe(null)
    expect(radioSeedSong({ name: 'x', song_id: '4uLU6hMCjMI75M1A2tKUQC' })).toBe(null)
  })
})
