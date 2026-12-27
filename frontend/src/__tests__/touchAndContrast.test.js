// What was measured on the running app and put right in its styles: a finger's
// height to land on, and words that can be read. Read from the styles themselves,
// since these tests have no browser to measure in.
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const src = join(import.meta.dirname, '..')
const read = (path) => readFileSync(join(src, path), 'utf8')
const index = read('index.css')

function block(text, selector) {
  const at = text.indexOf(`${selector} {`)
  expect(at, selector).toBeGreaterThanOrEqual(0)
  return text.slice(at, text.indexOf('}', at))
}

const channel = (v) => {
  const c = v / 255
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
}
const luminance = ([r, g, b]) => 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)
const over = (fg, alpha, bg) => fg.map((v, i) => v * alpha + bg[i] * (1 - alpha))
function contrast(fg, alpha, bg) {
  const a = luminance(over(fg, alpha, bg))
  const b = luminance(bg)
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
}

describe('faint words, on a dark palette', () => {
  const faintest = (name) => Number(index.match(new RegExp(`${name}: ([0-9.]+);`))[1])
  // The default palette's words, on its panel, a menu, and a sheet (measured).
  const words = [240, 240, 243]
  const surfaces = [[18, 18, 21], [27, 27, 32], [37, 37, 43]]

  it('read at 4.5:1 on everything they sit on', () => {
    for (const name of ['--fg-40', '--fg-45', '--fg-50']) {
      for (const surface of surfaces) {
        expect(contrast(words, faintest(name), surface), `${name} on ${surface}`).toBeGreaterThanOrEqual(4.5)
      }
    }
  })
})

describe('a red button', () => {
  it('has dark words: white on the danger red is 2.9:1', () => {
    expect(block(index, '.btn-danger')).not.toContain('text-white')
  })
})

describe('the lines of lyrics around the one playing', () => {
  const lyrics = read('components/lyrics/LyricsLines.vue')
  const words = [240, 240, 243]
  const under = [12, 12, 14]

  it('recede and can still be read, four lines away', () => {
    expect(contrast(words, 0.72 * (1 - 4 * 0.08), under)).toBeGreaterThanOrEqual(4.5)
    expect(contrast(words, 0.62 * (0.95 - 4 * 0.04), under)).toBeGreaterThanOrEqual(4.5)
    expect(lyrics).toContain('opacity: calc(1 - var(--d) * 0.08)')
    expect(lyrics).toContain('opacity: calc(0.95 - var(--d) * 0.04)')
  })
})

describe('a finger', () => {
  it('has 48 px for the seek bar in Now Playing, and the bar is no thicker', () => {
    const now = read('components/phone/PhoneNowPlaying.vue')
    expect(block(now, '.pnp-seek :deep(.rs)')).toContain('height: 48px')
    expect(block(now, '.pnp-seek :deep(.rs-track)')).toContain('height: 6px')
  })

  it('has 44 px for any slider', () => {
    const slider = read('components/ui/RangeSlider.vue')
    expect(slider.slice(slider.indexOf('@media (pointer: coarse)'))).toContain('height: 44px')
  })

  it('finds the Sound sheet’s sliders the height they should be: in a column they folded to 4 px', () => {
    expect(block(read('components/shell/SoundPanel.vue'), '.snd-row > .rs')).toContain('flex: none')
  })

  it('has room around the words that are pressed', () => {
    const touch = index.slice(index.indexOf('Touch screens'))
    for (const name of ['.shelf-more::before', '.lately-more::before', '.more-link::before', '.more-btn::before', '.show-all::before', '.bio-more::before']) {
      expect(touch, name).toContain(name)
    }
    expect(touch).toContain('.filter .field')
  })
})
