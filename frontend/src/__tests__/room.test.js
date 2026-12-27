// A listening room's sense of time and of where the song should be
// (model/room/clock.js, follow.js).
import { describe, it, expect, vi } from 'vitest'
import { ServerClock } from '/src/model/room/clock'
const searched = []
vi.mock('/src/model/api', () => ({
  default: {
    search: async (q) => {
      searched.push(q)
      return { data: [{ video_id: 'not-an-id' }, { song_id: 'abcdefghijk' }] }
    },
  },
}))
import { correction, findId, heardTrack, pictureOf, roomTrack, sameSong, songOf, targetOf, JUMP, NUDGE } from '/src/model/room/follow'

describe('the relay clock', () => {
  it('learns the distance from one answer, half the round trip after it', () => {
    let local = 1000
    const clock = new ServerClock(() => local)
    // Sent at 1000, the relay said 50_040 at the middle, back at 1080.
    expect(clock.record(1000, 50_040, 1080)).toBe(true)
    expect(clock.ready).toBe(true)
    local = 2000
    expect(clock.now()).toBe(2000 + (50_040 + 40 - 1080))
  })

  it('trusts the fast answers and barely moves for a slow one', () => {
    const clock = new ServerClock(() => 0)
    clock.record(1000, 10_020, 1040) // trip 40: offset 9000
    const before = clock.offset
    clock.record(2000, 11_500, 3000) // trip 1000, held up somewhere: says 9000 + 0
    clock.record(3000, 13_000, 3800) // a slow one that is off by +700
    expect(Math.abs(clock.offset - before)).toBeLessThan(60)
  })

  it('throws away answers that make no sense', () => {
    const clock = new ServerClock(() => 0)
    expect(clock.record(0, 100, 50)).toBe(false)
    expect(clock.record(500, 100, 400)).toBe(false) // came back before it left
    expect(clock.record(1000, 100, 1000 + 120_000)).toBe(false) // too old
    expect(clock.ready).toBe(false)
  })
})

describe('where the room is', () => {
  it('moves on from where the host was, at its speed', () => {
    expect(targetOf({ playing: true, pos: 60, at: 10_000, rate: 1 }, 12_500)).toBeCloseTo(62.5)
    expect(targetOf({ playing: true, pos: 60, at: 10_000, rate: 1.5 }, 12_000)).toBeCloseTo(63)
    expect(targetOf({ playing: false, pos: 60, at: 10_000 }, 99_000)).toBe(60)
    expect(targetOf(null, 1)).toBe(0)
  })

  it('leaves a small drift alone, nudges a middling one, jumps a big one', () => {
    expect(correction(0.03)).toEqual({ jump: false, rate: 1 })
    expect(correction(0.3)).toEqual({ jump: false, rate: 1 + NUDGE })
    expect(correction(-0.3)).toEqual({ jump: false, rate: 1 - NUDGE })
    expect(correction(JUMP + 0.01).jump).toBe(true)
    expect(correction(-2).jump).toBe(true)
  })

  it('knows the same song by its id, or by its name without one', () => {
    expect(sameSong({ video_id: 'dQw4w9WgXcQ', title: 'x' }, { id: 'dQw4w9WgXcQ', title: 'y' })).toBe(true)
    expect(sameSong({ video_id: 'dQw4w9WgXcQ' }, { id: 'aaaaaaaaaaa' })).toBe(false)
    expect(sameSong({ video_id: '', title: 'Suzanna ', artist: 'Sauti  Sol' }, { id: '', title: 'suzanna', artist: 'sauti sol' })).toBe(true)
    expect(sameSong(null, { id: 'x' })).toBe(false)
  })
})

describe('a song heard from the room', () => {
  it('keeps a picture only from where songs’ pictures come from', () => {
    expect(pictureOf('https://i.ytimg.com/vi/x/hq.jpg')).toBe('https://i.ytimg.com/vi/x/hq.jpg')
    expect(pictureOf('https://lh3.googleusercontent.com/abc=w544-h544')).toBe('https://lh3.googleusercontent.com/abc=w544-h544')
    expect(pictureOf('https://i.scdn.co/image/ab67')).toBe('https://i.scdn.co/image/ab67')
    // Anywhere else would tell whoever is behind it who is in the room.
    expect(pictureOf('https://tracker.example/pixel.png?room=ABC234')).toBe('')
    expect(pictureOf('https://i.ytimg.com.evil.example/x.jpg')).toBe('')
    expect(pictureOf('https://user@i.ytimg.com/x.jpg')).toBe('')
    expect(pictureOf('https://i.ytimg.com:8443/x.jpg')).toBe('')
    expect(pictureOf('http://i.ytimg.com/x.jpg')).toBe('')
    expect(pictureOf('/cover?file=x.dnf')).toBe('')
    expect(pictureOf(null)).toBe('')
  })

  it('comes with its picture cleaned, and nothing else changed', () => {
    const track = { id: 'dQw4w9WgXcQ', title: 'Song', artist: 'A', cover: 'https://evil.example/x.png' }
    expect(heardTrack(track)).toEqual({ ...track, cover: '' })
    expect(heardTrack('nope')).toBe(null)
  })
})

describe('an invite', () => {
  it('gives its room code from a link, or from the code typed any way', async () => {
    const { codeFrom, inviteIn, inviteLink } = await import('../model/room/state')
    expect(inviteIn('Listen with me on Dannify. Room code ABC234: ' + inviteLink('ABC234'))).toBe('ABC234')
    expect(inviteIn('dannify://join/xyz789')).toBe('XYZ789')
    expect(inviteIn('https://riskraptor.github.io/Dannify/join/#QWE234')).toBe('QWE234')
    expect(inviteIn('just words, and ABC234')).toBe('', 'a code alone is not a link')
    expect(codeFrom('abc 234')).toBe('ABC234')
    expect(codeFrom('ABC-234')).toBe('ABC234')
    expect(codeFrom('ABC10O')).toBe('', 'no 0, O, 1 or I in a code')
    expect(codeFrom('not a code')).toBe('')
  })
})

describe('a song as it travels between devices', () => {
  it('goes as its id, words, picture and length, and nothing else', () => {
    const track = {
      type: 'local', file: 'C:/Music/a.mp3', url: '/downloads/a.mp3', video_id: 'abcdefghijk', title: 'Malaika',
      artist: 'Fadhili William', album: 'Best', cover: '/cover/a.jpg', duration: 201.5,
      _song: { cover_url: 'https://i.ytimg.com/vi/x/hq.jpg' },
    }
    expect(roomTrack(track)).toEqual({
      id: 'abcdefghijk', title: 'Malaika', artist: 'Fadhili William', album: 'Best',
      cover: 'https://i.ytimg.com/vi/x/hq.jpg', duration: 201.5,
    })
    expect(roomTrack(null)).toBe(null)
  })

  it('comes back as a song the player can queue', () => {
    expect(songOf({ id: 'abcdefghijk', title: 'Malaika', artist: 'Fadhili William', album: '', cover: '', duration: 201 })).toEqual({
      name: 'Malaika', artists: ['Fadhili William'], album_name: '', cover_url: '', duration: 201,
      video_id: 'abcdefghijk', song_id: 'abcdefghijk',
    })
  })

  it('without an id, is looked up by its name and artist', async () => {
    expect(await findId({ title: 'Malaika', artist: 'Fadhili William' })).toBe('abcdefghijk')
    expect(searched).toEqual(['Malaika Fadhili William'])
  })
})
