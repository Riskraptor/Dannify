// A page change or a new look the browser skips (another began, the window
// was hidden) ends quietly: none of the transition's promises is left
// rejected for the console to report.
import { describe, it, expect, vi, afterEach } from 'vitest'

const unhandled = []
const onUnhandled = (e) => unhandled.push(e)
process.on('unhandledRejection', onUnhandled)

function skipped() {
  return (update) => {
    const done = Promise.resolve().then(() => update())
    const abort = () => Promise.reject(Object.assign(new Error('Transition was skipped'), { name: 'AbortError' }))
    return { ready: abort(), updateCallbackDone: done.then(abort), finished: done.then(abort) }
  }
}

vi.stubGlobal('matchMedia', () => ({ matches: false }))
vi.stubGlobal('requestAnimationFrame', (f) => setTimeout(f, 0))
// Vue looks for a document when it loads; the stand-in comes after.
const { restyle, travel, traveling } = await import('/src/model/smoothChange')
vi.stubGlobal('document', {
  visibilityState: 'visible',
  fonts: { ready: Promise.resolve() },
  querySelector: () => null,
  startViewTransition: skipped(),
})

afterEach(() => {
  unhandled.length = 0
})

describe('a transition the browser skips', () => {
  it('still makes the change, and leaves no error behind', async () => {
    let changed = 0
    await restyle(() => changed++)
    let went = 0
    await travel(async () => went++)
    await new Promise((r) => setTimeout(r, 20))
    expect(changed).toBe(1)
    expect(went).toBe(1)
    expect(traveling.value).toBe(false)
    expect(unhandled).toEqual([])
    process.off('unhandledRejection', onUnhandled)
  })
})
