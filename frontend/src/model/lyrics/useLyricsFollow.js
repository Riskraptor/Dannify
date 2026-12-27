// Keeping the line being sung where the eye expects it in the lyrics view,
// and handing the scrolling to the user when they want to read ahead.
//
// The view moves on before a line starts, so it arrives as the voice does:
// each move takes the pause before the next line, held between 320 and 520
// ms, on a curve that starts briskly and settles slowly. The four lines under
// the new one trail a little behind it, each starting 7% of the move later
// than the one above, so the spacing opens and closes like an accordion.

import { ref, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'

// How long the user's own scrolling wins before the view glides back to the
// line that is playing. The countdown runs whether or not playback is
// paused: "where am I?" should never need a second click.
export const RESUME_MS = 3000
// A move is the gap before the next line, within these bounds (ms).
export const MOVE_MIN = 320
export const MOVE_MAX = 520
// How many lines trail the one arriving, and how far behind each starts.
export const TRAIL_ROWS = 4
export const TRAIL_STEP = 0.07
// A line lights this much before its time (model/player/lyrics.js).
const LIGHT_EARLY = 0.25

/** How long the move onto line *idx* takes (ms): the pause before it. */
export function moveFor(lines, idx) {
  const line = lines[idx]
  const before = lines[idx - 1]
  if (!line || !before) return MOVE_MAX
  const gap = (line.time - before.time) * 1000
  return Math.min(MOVE_MAX, Math.max(MOVE_MIN, gap))
}

// cubic-bezier(0.33, 0, 0.1, 1): brisk to start, a long soft landing.
export function settle(t) {
  if (t <= 0) return 0
  if (t >= 1) return 1
  // Solve x(u) = t for the curve's parameter, then read y(u).
  const x1 = 0.33
  const x2 = 0.1
  const cx = 3 * x1
  const bx = 3 * (x2 - x1) - cx
  const ax = 1 - cx - bx
  let u = t
  for (let i = 0; i < 6; i++) {
    const x = ((ax * u + bx) * u + cx) * u - t
    const dx = (3 * ax * u + 2 * bx) * u + cx
    if (Math.abs(x) < 1e-5 || !dx) break
    u -= x / dx
  }
  u = Math.min(1, Math.max(0, u))
  const cy = 0
  const by = 3 * (1 - 0) - cy
  const ay = 1 - cy - by
  return ((ay * u + by) * u + cy) * u
}

/**
 * @param {object} o
 * @param {import('vue').Ref<HTMLElement|null>} o.container  the scroller
 * @param {import('vue').Ref<number>} o.active  index of the line playing
 * @param {import('vue').Ref<Array<{time:number}>>} o.lines  the lines
 * @param {() => number} [o.now]  the song's time, as the lines are timed
 * @param {() => boolean} [o.playing]  whether the song is playing
 * @param {number} [o.anchor]  where the line sung sits, as a share of the height
 */
export function useLyricsFollow({ container, active, lines, now = null, playing = null, anchor = 0.5 }) {
  const els = new Map()
  const suspended = ref(false)
  // Restarts the countdown animation on the "current line" pill.
  const suspendTick = ref(0)
  let autoScrolling = false
  let autoTimer = null
  let resumeTimer = null
  // The move under way: the line it goes to, and its frame.
  let target = -1
  let raf = 0
  let lookRaf = 0
  const still = typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  // A finger's screen (a phone, a tablet): the move is the system's own
  // smooth scroll, which runs off the page's thread, so nothing the page is
  // busy with can make it stutter. Rows moved by hand each frame to trail
  // behind it did, on a phone, at every line.
  const native =
    typeof window !== 'undefined' && !!window.matchMedia && window.matchMedia('(pointer: coarse)').matches

  function setLineEl(el, idx) {
    if (el) els.set(idx, el)
    else els.delete(idx)
  }

  function topFor(idx) {
    const el = els.get(idx)
    const box = container.value
    if (!el || !box) return null
    const at = anchor >= 0.5 ? box.clientHeight * anchor - el.clientHeight / 2 : box.clientHeight * anchor
    return Math.max(0, el.offsetTop - at)
  }

  function clearTrail() {
    for (const el of els.values()) if (el.style.translate) el.style.translate = ''
  }

  function stop() {
    if (raf) cancelAnimationFrame(raf)
    raf = 0
    clearTrail()
  }

  // Onto line *idx*: at once (a new song, a jump), or as a move of *ms*.
  function moveTo(idx, ms, instant = false) {
    const box = container.value
    const to = topFor(idx)
    if (!box || to == null) return
    stop()
    target = idx
    autoScrolling = true
    clearTimeout(autoTimer)
    const from = box.scrollTop
    const span = to - from
    if (instant || still || Math.abs(span) < 1) {
      box.scrollTop = to
      autoTimer = setTimeout(() => (autoScrolling = false), 80)
      return
    }
    if (native && typeof box.scrollTo === 'function') {
      box.scrollTo({ top: to, behavior: 'smooth' })
      // Ours until it lands: the browser's smooth scroll takes about this.
      autoTimer = setTimeout(() => (autoScrolling = false), ms + 260)
      return
    }
    const trail = []
    for (let k = 1; k <= TRAIL_ROWS; k++) {
      const el = els.get(idx + k)
      if (el) trail.push([el, k * TRAIL_STEP])
    }
    const start = performance.now()
    const at = (t) => from + span * settle(t)
    const frame = (time) => {
      const t = Math.min(1, (time - start) / ms)
      box.scrollTop = at(t)
      // The rows under it, each where the move was a moment ago.
      for (const [el, lag] of trail) {
        const behind = at(Math.max(0, t - lag)) - at(t)
        el.style.translate = Math.abs(behind) < 0.5 ? '' : `0 ${-behind}px`
      }
      if (t < 1) {
        raf = requestAnimationFrame(frame)
      } else {
        raf = 0
        clearTrail()
        autoTimer = setTimeout(() => (autoScrolling = false), 80)
      }
    }
    raf = requestAnimationFrame(frame)
  }

  // Centre the line playing. `instant` on song changes and big jumps, so the
  // view never seems to lag behind the song.
  function scrollToActive(instant = false) {
    moveTo(active.value, moveFor(lines.value || [], active.value), instant)
  }

  // Each frame while the song plays: the next line's move starts early enough
  // to land as it is sung.
  function look() {
    lookRaf = 0
    if (!suspended.value && now && (!playing || playing())) {
      const list = lines.value || []
      const next = active.value + 1
      const line = list[next]
      if (line && next !== target) {
        const ms = moveFor(list, next)
        if (now() >= line.time - LIGHT_EARLY - ms / 1000) moveTo(next, ms)
      }
    }
    lookRaf = requestAnimationFrame(look)
  }

  function resume() {
    suspended.value = false
    scrollToActive(false)
  }

  /** The user scrolled or moved through the lines: theirs for a while. */
  function hold() {
    if (autoScrolling) return
    stop()
    target = -1
    suspended.value = true
    suspendTick.value++
    clearTimeout(resumeTimer)
    resumeTimer = setTimeout(resume, RESUME_MS)
  }

  function jumpToCurrent() {
    clearTimeout(resumeTimer)
    suspended.value = false
    scrollToActive(true)
  }

  watch(active, (idx, prev) => {
    if (suspended.value) return
    // Already on its way there (started early), or there.
    if (idx === target) return
    const instant = prev == null || Math.abs(idx - prev) > 2
    nextTick(() => scrollToActive(instant))
  })

  // A new song's lines: forget the old ones and land on the right place.
  watch(lines, () => {
    els.clear()
    clearTimeout(resumeTimer)
    suspended.value = false
    target = -1
    nextTick(() => scrollToActive(true))
  })

  // Opened mid-song: on the current line, not the top of the song.
  onMounted(() => {
    nextTick(() => scrollToActive(true))
    if (now && typeof requestAnimationFrame === 'function') lookRaf = requestAnimationFrame(look)
  })
  onBeforeUnmount(() => {
    clearTimeout(resumeTimer)
    clearTimeout(autoTimer)
    stop()
    if (lookRaf) cancelAnimationFrame(lookRaf)
  })

  return { setLineEl, suspended, suspendTick, hold, jumpToCurrent, scrollToActive }
}
