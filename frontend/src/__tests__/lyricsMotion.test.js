import { describe, expect, it, beforeEach, vi } from 'vitest'
import { moveFor, settle, MOVE_MIN, MOVE_MAX } from '/src/model/lyrics/useLyricsFollow'

// A small store in place of the browser's.
const kept = new Map()
globalThis.localStorage = {
  getItem: (k) => (kept.has(k) ? kept.get(k) : null),
  setItem: (k, v) => kept.set(k, String(v)),
  clear: () => kept.clear(),
}

describe('the move onto the next line', () => {
  const lines = [{ time: 10 }, { time: 10.2 }, { time: 10.6 }, { time: 14 }]

  it('takes the pause before that line, within its bounds', () => {
    // 0.2 s apart: as quick as a move gets.
    expect(moveFor(lines, 1)).toBe(MOVE_MIN)
    // 0.4 s apart: that long.
    expect(moveFor(lines, 2)).toBeCloseTo(400, 6)
    // 3.4 s apart: no slower than the slowest move.
    expect(moveFor(lines, 3)).toBe(MOVE_MAX)
  })

  it('takes the slowest move for a first line or a line that is not there', () => {
    expect(moveFor(lines, 0)).toBe(MOVE_MAX)
    expect(moveFor(lines, 9)).toBe(MOVE_MAX)
    expect(moveFor([], 0)).toBe(MOVE_MAX)
  })
})

describe('the curve a move follows', () => {
  it('starts at the start and ends at the end', () => {
    expect(settle(0)).toBe(0)
    expect(settle(1)).toBe(1)
    expect(settle(-1)).toBe(0)
    expect(settle(2)).toBe(1)
  })

  it('only ever goes forward', () => {
    let last = 0
    for (let t = 0.05; t <= 1; t += 0.05) {
      const y = settle(t)
      expect(y).toBeGreaterThanOrEqual(last)
      last = y
    }
  })

  it('covers most of the way early and lands softly', () => {
    // Brisk: past half way well before half the time is up.
    expect(settle(0.35)).toBeGreaterThan(0.5)
    // Soft landing: the last tenth of the time moves very little.
    expect(1 - settle(0.9)).toBeLessThan(0.02)
  })
})

describe('the look of the words', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.resetModules()
  })

  it('is fluid until another is chosen, and the choice is kept', async () => {
    const first = await import('/src/model/lyrics/style')
    expect(first.lyricsStyle.value).toBe('fluid')
    first.setLyricsStyle('karaoke')
    expect(first.lyricsStyle.value).toBe('karaoke')
    vi.resetModules()
    const again = await import('/src/model/lyrics/style')
    expect(again.lyricsStyle.value).toBe('karaoke')
  })

  it('ignores a look it does not know', async () => {
    const m = await import('/src/model/lyrics/style')
    m.setLyricsStyle('sparkles')
    expect(m.lyricsStyle.value).toBe('fluid')
    localStorage.setItem('dn.lyricsStyle', 'sparkles')
    vi.resetModules()
    const again = await import('/src/model/lyrics/style')
    expect(again.lyricsStyle.value).toBe('fluid')
  })
})

describe('better lyrics arriving during the song', () => {
  it('takes word timing over lines, and anything over nothing', async () => {
    const { isBetter } = await import('/src/model/lyrics/better')
    const lines = [{ time: 1, text: 'a b' }]
    const worded = [{ time: 1, text: 'a b', words: [{ time: 1, text: 'a ' }, { time: 1.4, text: 'b' }] }]
    expect(isBetter(lines, { synced: worded })).toBe(true)
    expect(isBetter([], { synced: lines })).toBe(true)
    // Not lines for lines, not worse, not nothing.
    expect(isBetter(lines, { synced: lines })).toBe(false)
    expect(isBetter(worded, { synced: lines })).toBe(false)
    expect(isBetter(lines, { synced: [] })).toBe(false)
    expect(isBetter(lines, null)).toBe(false)
  })
})
