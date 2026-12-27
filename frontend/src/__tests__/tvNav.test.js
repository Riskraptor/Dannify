import { describe, it, expect, vi, afterEach } from 'vitest'
import { letArrowThrough, listKeeps, onKey, pick, sliderKeeps } from '/src/model/tvNav'

const box = (left, top, w = 100, h = 100) => ({ left, top, right: left + w, bottom: top + h })

describe('a remote’s arrows', () => {
  // A row of three cards, a second row under it, and a sidebar on the left.
  const cards = [box(200, 100), box(320, 100), box(440, 100), box(200, 240), box(320, 240), box(440, 240)]
  const side = box(0, 260, 160, 40)
  const all = [...cards, side]

  it('goes along the row', () => {
    expect(pick(cards[0], 'right', all)).toBe(1)
    expect(pick(cards[1], 'left', all)).toBe(0)
  })

  it('keeps to its column going down and up', () => {
    expect(pick(cards[1], 'down', all)).toBe(4)
    expect(pick(cards[5], 'up', all)).toBe(2)
  })

  it('reaches the sidebar from the first card, and comes back', () => {
    expect(pick(cards[3], 'left', all)).toBe(6)
    expect(pick(side, 'right', all)).toBe(3)
  })

  it('stays put at an edge', () => {
    expect(pick(cards[2], 'right', all)).toBe(-1)
    expect(pick(cards[0], 'up', all)).toBe(-1)
  })
})

describe('a remote’s arrows, past the edge', () => {
  it('does not take a button beside a card that only reaches lower for "down"', () => {
    const card = box(100, 100, 200, 260)
    const sideButton = box(10, 330, 60, 40)
    const nextRow = box(100, 420, 200, 260)
    expect(pick(card, 'down', [sideButton, nextRow])).toBe(1)
  })
})

describe('a remote’s arrows, along the player', () => {
  // The player's row, its seek line under it, and a sidebar button up and to
  // the right of the song's title.
  const title = box(80, 658, 64, 21)
  const save = box(180, 662, 32, 32)
  const repeat = box(707, 651, 32, 32)
  const more = box(920, 662, 32, 32)
  const last = box(1232, 662, 32, 32)
  const sidebar = box(170, 590, 38, 38)
  const row = [save, repeat, more, last, sidebar]

  it('keeps to the row while the row goes on', () => {
    expect(pick(title, 'right', row)).toBe(0)
    expect(pick(save, 'right', row)).toBe(1)
    expect(pick(repeat, 'right', row)).toBe(2)
  })

  it('leaves the row only when it has nothing further', () => {
    expect(pick(box(100, 100, 40, 40), 'left', [box(0, 400, 40, 40)])).toBe(0)
  })

  it('does not take a button that only touches its row for one on it', () => {
    const inList = box(864, 412, 44, 44)
    const titleInList = box(350, 415, 200, 38)
    const repeat = box(515, 456, 44, 44)
    expect(pick(inList, 'left', [repeat, titleInList])).toBe(1)
  })

  it('stays on the last button', () => {
    expect(pick(last, 'right', [title, save, repeat, more, sidebar])).toBe(-1)
  })
})

describe('a slider, on a remote', () => {
  it('moves until it has nowhere further to go', () => {
    expect(sliderKeeps('ArrowRight', 0.5)).toBe(true)
    expect(sliderKeeps('ArrowLeft', 0.5)).toBe(true)
    expect(sliderKeeps('ArrowRight', 1)).toBe(false)
    expect(sliderKeeps('ArrowLeft', 0)).toBe(false)
  })

  it('never keeps up and down: they are the way out', () => {
    expect(sliderKeeps('ArrowUp', 0.5)).toBe(false)
    expect(sliderKeeps('ArrowDown', 0.5)).toBe(false)
  })
})

describe('along the player, with a long list behind it', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('stays on the player’s row: the list reaching down behind the bar is not on it', () => {
    const rect = (left, top, right, bottom) => ({ left, top, right, bottom, width: right - left, height: bottom - top })
    const body = { querySelectorAll: () => list }
    const pane = { getBoundingClientRect: () => rect(280, 40, 1280, 640), parentElement: body, isPane: true }
    const bar = { getBoundingClientRect: () => rect(0, 640, 1280, 720), parentElement: body }
    const item = (r, parent, name) => ({
      name,
      tagName: 'BUTTON',
      getBoundingClientRect: () => r,
      parentElement: parent,
      contains: (el) => el && el.name === name,
      closest: () => null,
      focus: vi.fn(),
      scrollIntoView: vi.fn(),
      getAttribute: () => null,
    })
    const title = item(rect(80, 658, 144, 679), bar, 'title')
    const songs = item(rect(296, 92, 1232, 1816), pane, 'songs')
    const shuffle = item(rect(537, 651, 569, 683), bar, 'shuffle')
    const list = [songs, shuffle]
    vi.stubGlobal('document', { activeElement: title, body, querySelectorAll: () => [] })
    vi.stubGlobal('getComputedStyle', (el) => ({ overflowY: el.isPane ? 'auto' : 'visible', visibility: 'visible', display: 'block', opacity: '1' }))
    onKey({ key: 'ArrowRight', defaultPrevented: false, preventDefault: vi.fn() })
    expect(shuffle.focus).toHaveBeenCalled()
    expect(songs.focus).not.toHaveBeenCalled()
  })
})

describe('a list of songs, on a remote', () => {
  it('keeps the arrows while it has rows to go to', () => {
    expect(listKeeps('ArrowDown', 0, 3)).toBe(true)
    expect(listKeeps('ArrowUp', 2, 3)).toBe(true)
  })

  it('lets the focus move on past its first row and its last', () => {
    expect(listKeeps('ArrowDown', 2, 3)).toBe(false)
    expect(listKeeps('ArrowUp', 0, 3)).toBe(false)
  })

  it('keeps every other key', () => {
    expect(listKeeps('Enter', 0, 3)).toBe(true)
    expect(listKeeps('PageDown', 2, 3)).toBe(true)
  })
})

describe('a dialog that keeps its keys to itself', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('still lets an arrow through to the remote’s handling', () => {
    const stop = vi.fn()
    const e = { key: 'ArrowDown', stopPropagation: stop }
    letArrowThrough(e)
    e.stopPropagation()
    expect(stop).not.toHaveBeenCalled()
  })

  it('keeps any other key, as it means to', () => {
    const stop = vi.fn()
    const e = { key: 'Escape', stopPropagation: stop }
    letArrowThrough(e)
    e.stopPropagation()
    expect(stop).toHaveBeenCalled()
  })

  it('counts a question that wants an answer as a world of its own', () => {
    const asked = []
    const here = { tagName: 'BUTTON', getBoundingClientRect: () => ({ left: 0, top: 0, right: 10, bottom: 10 }), contains: () => false, parentElement: null, getAttribute: () => null }
    vi.stubGlobal('document', {
      activeElement: here,
      body: { querySelectorAll: () => [] },
      querySelectorAll: (sel) => {
        asked.push(sel)
        return []
      },
    })
    vi.stubGlobal('getComputedStyle', () => ({ overflowY: 'visible' }))
    onKey({ key: 'ArrowDown', defaultPrevented: false, preventDefault() {} })
    expect(asked.join(' ')).toContain('role="alertdialog"')
  })
})

describe('a dialog that has the focus itself', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('lets the arrows in: its first control takes the focus', () => {
    const rect = { left: 100, top: 100, right: 500, bottom: 500, width: 400, height: 400 }
    const first = {
      getBoundingClientRect: () => ({ left: 120, top: 120, right: 200, bottom: 160, width: 80, height: 40 }),
      closest: () => null,
      focus: vi.fn(),
      scrollIntoView: vi.fn(),
    }
    const dialog = {
      tagName: 'DIV',
      getAttribute: (name) => (name === 'tabindex' ? '-1' : null),
      querySelectorAll: () => [first],
      getBoundingClientRect: () => rect,
    }
    vi.stubGlobal('document', { activeElement: dialog, body: {} })
    vi.stubGlobal('getComputedStyle', () => ({ visibility: 'visible', display: 'block', opacity: '1' }))
    const e = { key: 'ArrowDown', defaultPrevented: false, preventDefault: vi.fn() }
    onKey(e)
    expect(first.focus).toHaveBeenCalled()
    expect(e.preventDefault).toHaveBeenCalled()
  })
})

describe('an arrow with nowhere to go', () => {
  afterEach(() => vi.unstubAllGlobals())

  function press(key) {
    const rect = { left: 1232, top: 662, right: 1264, bottom: 694, width: 32, height: 32 }
    const here = {
      tagName: 'BUTTON',
      getBoundingClientRect: () => rect,
      contains: (el) => el === here,
      parentElement: null,
      getAttribute: () => null,
    }
    vi.stubGlobal('document', { activeElement: here, body: { querySelectorAll: () => [] }, querySelectorAll: () => [] })
    vi.stubGlobal('getComputedStyle', () => ({ overflowY: 'visible' }))
    const e = { key, defaultPrevented: false, preventDefault: vi.fn() }
    onKey(e)
    return e
  }

  it('is taken, so the WebView’s own navigation cannot move the focus', () => {
    expect(press('ArrowRight').preventDefault).toHaveBeenCalled()
    expect(press('ArrowDown').preventDefault).toHaveBeenCalled()
  })
})
