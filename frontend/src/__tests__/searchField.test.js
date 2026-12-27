// A person typing into Search right away must not lose letters, and the
// keyboard comes when it is asked for. Seen on a real phone, 2026-11-04: the
// keyboard opened by itself, and "Sauti Sol Melanin" became "Sol Melanin".
import { describe, it, expect, vi, afterEach } from 'vitest'

vi.mock('/src/model/api', () => ({ default: {} }))

import { selectsOnFocus, termForAddress } from '/src/model/search'

describe('coming to the search field', () => {
  it('leaves an empty field alone, so the first letter typed stays', () => {
    expect(selectsOnFocus('')).toBe(false)
  })

  it('has words ready to be typed over, on a computer', () => {
    expect(selectsOnFocus('sauti sol')).toBe(true)
  })

  it('does not select anything on a touch screen', () => {
    expect(selectsOnFocus('sauti sol', { touch: true })).toBe(false)
  })

  it('does not select when it is only the window that came back: that is the middle of a word', () => {
    expect(selectsOnFocus('sauti ', { windowCameBack: true })).toBe(false)
  })
})

describe('the address and the field', () => {
  it('puts the address in the field when nobody is typing', () => {
    expect(termForAddress('', 'sauti sol', false)).toBe('sauti sol')
    expect(termForAddress('old', 'sauti sol', false)).toBe('sauti sol')
  })

  it('leaves what is being typed: it is newer than the address', () => {
    expect(termForAddress('sauti sol mel', 'sauti', true)).toBe('sauti sol mel')
  })

  it('is not news when only spaces differ', () => {
    expect(termForAddress('sauti ', 'sauti', false)).toBe('sauti ')
  })
})

describe('a phone asking for the search field', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  function phone(h = 800, w = 400) {
    const heard = {}
    vi.stubGlobal('window', {
      innerWidth: w,
      innerHeight: h,
      addEventListener: (name, fn) => (heard[name] = fn),
      matchMedia: () => ({ matches: true, addEventListener() {} }),
      history: { state: {} },
    })
    vi.stubGlobal('document', { documentElement: { style: { setProperty() {} }, classList: { toggle() {} } }, addEventListener() {}, createElement: () => ({ style: {} }), activeElement: null })
    vi.stubGlobal('localStorage', { getItem: () => null, setItem() {} })
    vi.stubGlobal('requestAnimationFrame', (fn) => fn())
    vi.stubGlobal('cancelAnimationFrame', () => {})
    return heard
  }

  it('leaves no wish behind when Search is where it already is', async () => {
    phone()
    const push = vi.fn()
    vi.doMock('/src/router', () => ({ default: { currentRoute: { value: { name: 'Search' } }, push } }))
    const { useUi } = await import('/src/model/ui')
    const ui = useUi()
    const tick = ui.searchFocusTick.value
    ui.focusSearch()
    await vi.dynamicImportSettled()
    expect(ui.searchFocusTick.value).toBe(tick + 1)
    expect(ui.searchWantsFocus.value).toBe(false)
    expect(push).not.toHaveBeenCalled()
  })

  it('goes to Search and asks for the field when it is elsewhere', async () => {
    phone()
    const push = vi.fn()
    vi.doMock('/src/router', () => ({ default: { currentRoute: { value: { name: 'Home' } }, push } }))
    const { useUi } = await import('/src/model/ui')
    const ui = useUi()
    ui.focusSearch()
    await vi.dynamicImportSettled()
    expect(ui.searchWantsFocus.value).toBe(true)
    expect(push).toHaveBeenCalledWith({ name: 'Search' })
  })
})

describe('a keyboard on a tablet on its side', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  it('does not turn it into a phone, which would take away the field being typed in', async () => {
    const heard = {}
    const win = {
      innerWidth: 1280,
      innerHeight: 800,
      addEventListener: (name, fn) => (heard[name] = fn),
      matchMedia: () => ({ matches: true, addEventListener() {} }),
      history: { state: {} },
    }
    vi.stubGlobal('window', win)
    const field = { tagName: 'INPUT' }
    vi.stubGlobal('document', { documentElement: { style: { setProperty() {} }, classList: { toggle() {} } }, addEventListener() {}, createElement: () => ({ style: {} }), activeElement: field })
    vi.stubGlobal('localStorage', { getItem: () => null, setItem() {} })
    vi.stubGlobal('requestAnimationFrame', (fn) => fn())
    vi.stubGlobal('cancelAnimationFrame', () => {})
    const { useUi } = await import('/src/model/ui')
    const ui = useUi()
    expect(ui.isCompact.value).toBe(false)
    win.innerHeight = 420
    heard.resize()
    expect(ui.keyboardOpen.value).toBe(true)
    expect(ui.isCompact.value).toBe(false)
  })

  it('still is a phone when the window really is that short', async () => {
    const heard = {}
    const win = {
      innerWidth: 900,
      innerHeight: 400,
      addEventListener: (name, fn) => (heard[name] = fn),
      matchMedia: () => ({ matches: true, addEventListener() {} }),
      history: { state: {} },
    }
    vi.stubGlobal('window', win)
    vi.stubGlobal('document', { documentElement: { style: { setProperty() {} }, classList: { toggle() {} } }, addEventListener() {}, createElement: () => ({ style: {} }), activeElement: null })
    vi.stubGlobal('localStorage', { getItem: () => null, setItem() {} })
    vi.stubGlobal('requestAnimationFrame', (fn) => fn())
    vi.stubGlobal('cancelAnimationFrame', () => {})
    const { useUi } = await import('/src/model/ui')
    expect(useUi().isCompact.value).toBe(true)
  })
})
