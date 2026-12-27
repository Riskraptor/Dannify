// Romanised lines (model/lyrics/roman.js): which lines want one, the whole
// song asked for at once, kept per song, and nothing at all when turned off
// or when the server cannot say.
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref, nextTick } from 'vue'

const lines = ref([])
const plain = ref(null)
vi.mock('/src/model/player/lyrics', () => ({ lyricsLines: lines, lyricsPlain: plain }))

const asked = []
let fail = false
vi.mock('/src/model/api', () => ({
  default: {
    romanizeLyrics: async (texts) => {
      asked.push(texts)
      if (fail) throw new Error('no such route')
      return { data: { roman: texts.map((t) => `roman:${t}`) } }
    },
  },
}))

const kept = new Map()
vi.stubGlobal('localStorage', { getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)) })

const roman = await import('/src/model/lyrics/roman')
const settle = async () => {
  await nextTick()
  await new Promise((r) => setTimeout(r, 0))
}

describe('which lines want a romanised line', () => {
  it('those in a script read in another alphabet, not Latin with accents', () => {
    for (const text of ['夜に駆ける', '사랑해', '我爱你', 'Кукла', 'Σ\'αγαπώ', 'حبيبي', 'तुम ही हो', 'שלום', '⼆⼈']) {
      expect(roman.needsRoman(text), text).toBe(true)
    }
    for (const text of ['Hello', 'Café déjà vu', 'Ça va ?', '♪', '', null, '1, 2, 3']) {
      expect(roman.needsRoman(text), String(text)).toBe(false)
    }
  })

  it('each once, in order', () => {
    expect(roman.romanWanted(['a', 'あ', 'b', 'い', 'あ'])).toEqual(['あ', 'い'])
  })
})

describe('the romanised lines of the song on screen', () => {
  beforeEach(() => {
    fail = false
    asked.length = 0
    roman.setRomanOn(true)
  })

  it('are asked for at once, and kept for the song', async () => {
    const { romanOf } = roman.useRoman()
    lines.value = [{ time: 0, text: 'Hello' }, { time: 1, text: '君を' }, { time: 2, text: '愛してる' }]
    await settle()
    expect(asked.at(-1)).toEqual(['君を', '愛してる'])
    expect(romanOf.value.get('君を')).toBe('roman:君を')
    expect(romanOf.value.get('Hello')).toBeUndefined()

    const before = asked.length
    lines.value = [{ time: 0, text: 'Hello again' }]
    await settle()
    expect(romanOf.value.size).toBe(0)
    expect(asked.length).toBe(before, 'nothing to ask for Latin lines')

    lines.value = [{ time: 0, text: 'Hello' }, { time: 1, text: '君を' }, { time: 2, text: '愛してる' }]
    await settle()
    expect(asked.length).toBe(before, 'the song asked about before is kept')
    expect(romanOf.value.get('愛してる')).toBe('roman:愛してる')
  })

  it('come from words without timing too', async () => {
    const { romanOf } = roman.useRoman()
    lines.value = []
    plain.value = 'Привет\n\nworld'
    await settle()
    expect(asked.at(-1)).toEqual(['Привет'])
    expect(romanOf.value.get('Привет')).toBe('roman:Привет')
    plain.value = null
  })

  it('are none when turned off, and the choice is kept', async () => {
    const { romanOf } = roman.useRoman()
    lines.value = [{ time: 0, text: 'Кукла колдуна' }]
    await settle()
    expect(romanOf.value.size).toBe(1)
    roman.setRomanOn(false)
    await settle()
    expect(romanOf.value.size).toBe(0)
    expect(localStorage.getItem('dn.lyricsRoman')).toBe('0')
    roman.setRomanOn(true)
    await settle()
    expect(romanOf.value.size).toBe(1)
  })

  it('are none, quietly, when the server cannot say', async () => {
    const { romanOf } = roman.useRoman()
    fail = true
    lines.value = [{ time: 0, text: 'ほかの歌' }]
    await settle()
    expect(romanOf.value.size).toBe(0)
  })
})
