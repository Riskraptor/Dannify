// The bottom bar's first tap after the app opened: the first page comes before
// the window does, so nothing had told the bar of the router. Search lit up and
// the page stayed on Home until a second tap (seen on a real phone, 2026-11-04).
import { describe, it, expect, vi, afterEach } from 'vitest'

afterEach(() => vi.unstubAllGlobals())

describe('the first tap on the bottom bar', () => {
  it('goes to the place tapped, not to where the app already is', async () => {
    vi.stubGlobal('window', { innerWidth: 400, innerHeight: 800, addEventListener() {}, matchMedia: () => ({ matches: true, addEventListener() {} }), history: { state: {} } })
    vi.stubGlobal('document', { documentElement: { style: { setProperty() {} }, classList: { toggle() {} } }, addEventListener() {}, createElement: () => ({ style: {} }) })
    vi.stubGlobal('localStorage', { getItem: () => null, setItem() {} })
    const { useUi } = await import('/src/model/ui')
    const paths = { Home: '/', Search: '/search', YourLibrary: '/your-library', Stats: '/stats' }
    const router = { resolve: (to) => ({ fullPath: paths[to.name] }), push: vi.fn() }
    const ui = useUi()
    ui.switchTab('search', router)
    expect(router.push).toHaveBeenCalledWith('/search')
    expect(ui.tab.value).toBe('search')
  })
})
