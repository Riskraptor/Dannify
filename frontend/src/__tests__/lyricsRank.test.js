import { describe, expect, it } from 'vitest'
import { rankResults, timedAlike, wordsKey } from '../model/lyrics/rank'

const lines = (words, start = 10, step = 5) => words.map((text, i) => ({ time: start + i * step, text }))
const WORDS = ['hello', 'it is me', 'I was wondering', 'if after all']

function result(id, source, { synced = [], plain = '', match = 70, ...rest } = {}) {
  return { id, source, synced, plain, match, this: false, ...rest }
}

describe('lyrics found by hand, as one list', () => {
  it('knows the same words in another case, timing or punctuation', () => {
    expect(wordsKey({ synced: lines(WORDS) })).toBe(wordsKey({ plain: 'Hello!\nIt is me.\nI was wondering\nIf after all' }))
  })

  it('shows the same words once: timed before words alone, then the surer', () => {
    const ranked = rankResults([
      [result('ytm:a', 'ytm', { plain: WORDS.join('\n'), match: 90 })],
      [result('lrclib:1', 'lrclib', { synced: lines(WORDS), match: 60 }), result('lrclib:2', 'lrclib', { synced: lines(WORDS, 30), match: 75 })],
    ])
    expect(ranked).toHaveLength(1)
    expect(ranked[0].id).toBe('lrclib:2')
  })

  it('is surer of words found in two places, and of timing that agrees', () => {
    const one = result('lrclib:1', 'lrclib', { synced: lines(WORDS), match: 70 })
    const two = result('ytm:b', 'ytm', { synced: lines(WORDS, 10.3), match: 68 })
    expect(timedAlike(one, two)).toBe(true)
    const [only] = rankResults([[one], [two]])
    expect(only.sure).toBe(82)
    const far = result('ytm:c', 'ytm', { synced: lines(WORDS, 40), match: 68 })
    expect(rankResults([[one], [far]])[0].sure).toBe(76)
  })

  it('puts the recording itself first, then the surest, and the timed one of two about as sure', () => {
    const ranked = rankResults([
      [result('ytm:this', 'ytm', { plain: 'other words', match: 60, this: true })],
      [
        result('lrclib:low', 'lrclib', { synced: lines(['a', 'b', 'c']), match: 40 }),
        result('lrclib:plain', 'lrclib', { plain: 'x\ny\nz', match: 82 }),
        result('lrclib:timed', 'lrclib', { synced: lines(['d', 'e', 'f']), match: 80 }),
      ],
    ])
    expect(ranked.map((r) => r.id)).toEqual(['ytm:this', 'lrclib:timed', 'lrclib:plain', 'lrclib:low'])
  })
})
