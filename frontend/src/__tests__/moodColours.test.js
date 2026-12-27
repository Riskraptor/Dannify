// White words on every mood's tile: 4.5:1 or better, on all of them.
import { describe, it, expect, vi } from 'vitest'

vi.mock('/src/model/api', () => ({ default: {} }))

import { COLOURS } from '/src/model/moods'

function luminance(hex) {
  const part = (i) => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * part(1) + 0.7152 * part(3) + 0.0722 * part(5)
}

describe('a mood tile', () => {
  it('can be read in white, whatever its colour', () => {
    for (const colour of COLOURS) {
      expect(1.05 / (luminance(colour) + 0.05), colour).toBeGreaterThanOrEqual(4.5)
    }
  })
})
