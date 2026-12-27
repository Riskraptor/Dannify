// A television's remote: four arrows and OK, and nothing to point with. The
// arrows move the focus to the nearest thing in their direction (the
// sidebar, a card in a row, the player), OK presses what has the focus, and
// what is focused is always drawn plainly enough to see from across the room
// (html.is-tv in index.css).
//
// Lists and fields that use the arrows themselves keep them: a song list
// moves its own cursor, a text field its caret, a slider its value. When they
// have nowhere further to go, the focus moves on.

const FOCUSABLE = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
  '[role="button"]',
  '[role="tab"]',
  '[role="link"]',
  '[role="menuitem"]',
  '[role="option"]',
].join(',')

const DIRS = {
  ArrowUp: 'up',
  ArrowDown: 'down',
  ArrowLeft: 'left',
  ArrowRight: 'right',
}

function shown(el) {
  if (el.closest('[inert], [aria-hidden="true"], [hidden]')) return false
  const r = el.getBoundingClientRect()
  if (r.width < 2 || r.height < 2) return false
  const style = getComputedStyle(el)
  return style.visibility !== 'hidden' && style.display !== 'none' && Number(style.opacity) > 0.05
}

// Where the focus can go: inside an open dialog or sheet if there is one
// (its own world), else the whole page.
function scope() {
  const layers = [...document.querySelectorAll('[role="dialog"][aria-modal="true"], [role="alertdialog"][aria-modal="true"], .cm-layer')]
  return layers.length ? layers[layers.length - 1] : document.body
}

/**
 * The best of *rects* to move to from *from* in *dir*: ahead of it, and the
 * nearest, the distance along the way counted twice and a step to the side
 * once (moving down a row of cards keeps to its column, which is no step to
 * the side at all). Pure, for the tests.
 */
export function pick(from, dir, rects) {
  // Ahead means past this one's edge (a hair's overlap allowed): something
  // beside it that only reaches lower, a button at the foot of the side bar,
  // is not "down" from a card.
  const EDGE = 6
  const OFF_THE_ROW = 100000
  // How far apart two spans are along the other axis: none if they overlap.
  const apart = (a0, a1, b0, b1) => (b1 >= a0 && b0 <= a1 ? 0 : Math.min(Math.abs(b0 - a1), Math.abs(a0 - b1)))
  // On the same row: sharing more than an edge. A row of the list that ends
  // where the player's buttons begin is not on their row.
  const sameRow = (a0, a1, b0, b1) => b1 > a0 + 1 && b0 < a1 - 1
  let best = -1
  let bestScore = Infinity
  rects.forEach((r, i) => {
    let ahead, along, side
    if (dir === 'down') {
      ahead = r.top >= from.bottom - EDGE
      along = Math.max(0, r.top - from.bottom)
      side = apart(from.left, from.right, r.left, r.right)
    } else if (dir === 'up') {
      ahead = r.bottom <= from.top + EDGE
      along = Math.max(0, from.top - r.bottom)
      side = apart(from.left, from.right, r.left, r.right)
    } else if (dir === 'right') {
      ahead = r.left >= from.right - EDGE
      along = Math.max(0, r.left - from.right)
      side = apart(from.top, from.bottom, r.top, r.bottom)
    } else {
      ahead = r.right <= from.left + EDGE
      along = Math.max(0, from.left - r.right)
      side = apart(from.top, from.bottom, r.top, r.bottom)
    }
    if (!ahead) return
    // The next thing along counts for more than a step to the side: down
    // from a page's words is its play button, not the list below it. Left and
    // right keep to the row they are on while it goes on at all: the player's
    // song title went up to a button of the sidebar, a hand's width nearer
    // than the next button of its own row.
    const across = dir === 'left' || dir === 'right'
    const offRow = across && !sameRow(from.top, from.bottom, r.top, r.bottom)
    const score = along * 2 + side + (offRow ? OFF_THE_ROW : 0)
    if (score < bestScore) {
      bestScore = score
      best = i
    }
  })
  return best
}

// What can be seen of it, up and down, inside the panes that scroll it. Going
// down, what is scrolled out of sight is where the next thing is, and it comes
// into view; going sideways it is on no row that can be seen, and a long list
// running on behind the player bar took the arrows from the player's own row.
function seenRect(el) {
  const r = el.getBoundingClientRect()
  let top = r.top
  let bottom = r.bottom
  for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
    if (!/auto|scroll|hidden/.test(getComputedStyle(p).overflowY)) continue
    const box = p.getBoundingClientRect()
    top = Math.max(top, box.top)
    bottom = Math.min(bottom, box.bottom)
  }
  return { left: r.left, right: r.right, top, bottom }
}

function candidates(from, dir) {
  const sideways = dir === 'left' || dir === 'right'
  const list = [...scope().querySelectorAll(FOCUSABLE)].filter((el) => {
    if (el === from || el.contains(from) || (from && from.contains(el)) || !shown(el)) return false
    if (!sideways) return true
    const seen = seenRect(el)
    return seen.bottom > seen.top
  })
  // Up and down stay out of the sidebar from the page: down from the end of a
  // short list is the player, not whichever of the sidebar's buttons is nearer.
  if (sideways || !from || !from.closest || from.closest('.shell-side, .shell-player')) return list
  return list.filter((el) => !el.closest('.shell-side'))
}

function focusOn(el) {
  el.focus({ preventScroll: true })
  el.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' })
}

/** Somewhere to start: the page's own first thing, not the sidebar's. */
function firstInPage() {
  const main = scope() === document.body ? document.querySelector('.shell-main') || document.body : scope()
  return [...main.querySelectorAll(FOCUSABLE)].find(shown) || null
}

/**
 * Whether a slider at *value* (0 to 1) keeps this arrow. Left and right move
 * it until it has nowhere further to go; up and down are always the way out.
 * It used to keep all four, and the focus could never leave it again.
 */
export function sliderKeeps(key, value) {
  if (key === 'ArrowLeft') return value > 0
  if (key === 'ArrowRight') return value < 1
  return false
}

/**
 * Whether a list of *count* songs with its cursor at *cursor* keeps this arrow.
 * Past its first row and its last the focus moves on: it kept them, and the
 * buttons above a list and the player below it could not be reached from it.
 */
export function listKeeps(key, cursor, count) {
  if (key === 'ArrowDown') return cursor < count - 1
  if (key === 'ArrowUp') return cursor > 0
  return true
}

function typing(el) {
  if (!el) return false
  const tag = el.tagName
  return tag === 'TEXTAREA' || (tag === 'INPUT' && !['checkbox', 'radio', 'range', 'button', 'submit'].includes(el.type))
}

/**
 * An arrow always gets as far as onKey. Most dialogs keep the keys they get to
 * themselves (they stop them going on to the app's shortcuts), and with them went
 * the remote's arrows: the focus could not be moved at all, from Cancel to OK or
 * out of a field. What really uses an arrow says so with preventDefault.
 */
export function letArrowThrough(e) {
  if (DIRS[e.key]) e.stopPropagation = () => {}
}

// Nothing more this way, on a page with more of it: a remote's only way to read on.
function scrollOn(from, dir) {
  for (let p = from; p && p !== document.body; p = p.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(p).overflowY) && p.scrollHeight > p.clientHeight + 1) {
      p.scrollBy({ top: (dir === 'down' ? 1 : -1) * p.clientHeight * 0.6, behavior: 'smooth' })
      return
    }
  }
}

export function onKey(e) {
  if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return
  const here = document.activeElement && document.activeElement !== document.body ? document.activeElement : null
  const dir = DIRS[e.key]
  if (dir) {
    // A field keeps left and right for its caret, a slider and a list of
    // choices keep theirs; up and down leave them.
    if (here && typing(here) && (dir === 'left' || dir === 'right')) return
    if (here && (here.type === 'range' || here.tagName === 'SELECT') && (dir === 'left' || dir === 'right')) return
    if (!here) {
      const first = firstInPage()
      if (first) {
        e.preventDefault()
        focusOn(first)
      }
      return
    }
    // A menu moves its own highlight, up and down; sideways there is nothing.
    if (here.classList && here.classList.contains('cm')) {
      e.preventDefault()
      return
    }
    // On a dialog as a whole (it takes the focus so that a screen reader starts
    // at its top), not on anything in it: the arrows go in. What is inside was
    // left out as somewhere the focus already is, and a dialog could not be
    // entered at all.
    if (here.getAttribute('tabindex') === '-1') {
      const inside = [...here.querySelectorAll(FOCUSABLE)].find(shown)
      if (inside) {
        e.preventDefault()
        focusOn(inside)
        return
      }
    }
    const list = candidates(here, dir)
    const rectOf = dir === 'left' || dir === 'right' ? seenRect : (el) => el.getBoundingClientRect()
    const at = pick(rectOf(here), dir, list.map(rectOf))
    // Taken either way. Nothing further this way means the focus stays: left
    // to itself, a television's WebView moves it by its own reckoning (its
    // spatial navigation), and Right from the player's last button landed on
    // Pause.
    e.preventDefault()
    if (at >= 0) focusOn(list[at])
    else if (dir === 'up' || dir === 'down') scrollOn(here, dir)
    return
  }
  // OK on something that is pressed rather than typed in: a card, a row.
  if (e.key === 'Enter' && here && !typing(here) && !['BUTTON', 'A', 'SELECT'].includes(here.tagName)) {
    e.preventDefault()
    here.click()
  }
}

// The focus never left in the air. What had it can go (a row redrawn when a
// song starts, a page left for another): the focus then goes to what is in
// its place now, or, on a new page, to that page's first thing, so the ring
// is always somewhere to be seen and moved on from.
let lastRect = null
let lastPage = ''
function onFocusIn(e) {
  if (e.target instanceof HTMLElement && e.target !== document.body) {
    lastRect = e.target.getBoundingClientRect()
    lastPage = location.pathname + location.search
  }
}
let settling = 0
function settleFocus() {
  clearTimeout(settling)
  settling = setTimeout(() => {
    const here = document.activeElement
    if (here && here !== document.body && here.isConnected) return
    let next = null
    if (lastRect && lastPage === location.pathname + location.search) {
      const list = candidates(null)
      const cx = (lastRect.left + lastRect.right) / 2
      const cy = (lastRect.top + lastRect.bottom) / 2
      let best = Infinity
      for (const el of list) {
        const r = el.getBoundingClientRect()
        const d = Math.hypot((r.left + r.right) / 2 - cx, (r.top + r.bottom) / 2 - cy)
        if (d < best) {
          best = d
          next = el
        }
      }
    }
    next = next || firstInPage()
    if (next) next.focus({ preventScroll: true })
  }, 250)
}

let installed = false
export function installTvNav() {
  if (installed) return
  installed = true
  // After the page's own handlers: a list that moves its cursor has said so.
  window.addEventListener('keydown', letArrowThrough, true)
  window.addEventListener('keydown', onKey)
  document.addEventListener('focusin', onFocusIn)
  document.addEventListener('focusout', settleFocus)
  // A page that came in, or was redrawn, with nothing focused.
  new MutationObserver(settleFocus).observe(document.body, { childList: true, subtree: true })
}
