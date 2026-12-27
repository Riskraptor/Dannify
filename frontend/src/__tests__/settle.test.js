// A finished animation lets go of its element, which then looks just as it did.
import { describe, it, expect, vi } from 'vitest'
import { letGo } from '/src/model/settle'

function animation({ state = 'finished', last = { offset: 1, easing: 'ease', transform: 'none', opacity: '1' } } = {}) {
  const el = { animate: vi.fn() }
  return { playState: state, cancel: vi.fn(), effect: { target: el, pseudoElement: null, getKeyframes: () => [{ offset: 0 }, last] } }
}
// What the element's style says before and after the animation is let go of.
const styles = (...each) => {
  const queue = [...each]
  return () => queue.shift()
}

describe('a finished animation', () => {
  it('that ends as the element is anyway is simply let go of', () => {
    const a = animation()
    const same = { transform: 'none', opacity: '1' }
    expect(letGo(a, styles(same, same))).toBe(true)
    expect(a.cancel).toHaveBeenCalled()
    expect(a.effect.target.animate).not.toHaveBeenCalled()
  })

  it('that ends on the same look written another way is let go of too', () => {
    const a = animation()
    const ended = { transform: 'matrix(1, 0, 0, 1, 0, 0)', opacity: '1' }
    const rest = { transform: 'none', opacity: '1' }
    expect(letGo(a, styles(ended, rest))).toBe(true)
    expect(a.effect.target.animate).not.toHaveBeenCalled()
  })

  it('that ends somewhere else keeps that pose', () => {
    const a = animation()
    expect(letGo(a, styles({ transform: 'none', opacity: '0' }, { transform: 'none', opacity: '1' }))).toBe(true)
    expect(a.effect.target.animate).toHaveBeenCalledWith({ transform: 'none', opacity: '0' }, expect.objectContaining({ duration: 0, fill: 'forwards' }))
  })

  it('still running is left alone', () => {
    const a = animation({ state: 'running' })
    expect(letGo(a, styles())).toBe(false)
    expect(a.cancel).not.toHaveBeenCalled()
  })
})
