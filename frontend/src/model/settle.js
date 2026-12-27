// A CSS animation that has run its course and was declared `both` or `forwards`
// is still in effect: its element stays a layer of its own on the GPU, and so does
// everything painted over it. On a phone's Home that was 79 finished animations
// holding 110 layers, the whole page among them, and about 40 MB of graphics memory
// for nothing on screen moving. So each is let go of once it has finished. Most end
// as the element is anyway; one that ends somewhere else (a fade out) keeps that pose.

const LEFT_OUT = new Set(['offset', 'computedOffset', 'easing', 'composite'])

// The same look written two ways: ending on translateY(0) reads as this matrix.
const SAME = new Map([
  ['matrix(1, 0, 0, 1, 0, 0)', 'none'],
  ['matrix3d(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)', 'none'],
  ['blur(0px)', 'none'],
])
const plain = (value) => SAME.get(value) || value

/** Let go of a finished animation, the element looking exactly as it did. */
export function letGo(animation, styleOf = (el, pseudo) => getComputedStyle(el, pseudo)) {
  const effect = animation.effect
  const el = effect && effect.target
  if (!el || animation.playState !== 'finished') return false
  const frames = effect.getKeyframes()
  const last = frames[frames.length - 1]
  if (!last) return false
  const props = Object.keys(last).filter((name) => !LEFT_OUT.has(name))
  const style = styleOf(el, effect.pseudoElement || undefined)
  const pose = props.map((name) => style[name])
  animation.cancel()
  const after = styleOf(el, effect.pseudoElement || undefined)
  if (props.every((name, i) => plain(after[name]) === plain(pose[i]))) return true
  const hold = {}
  props.forEach((name, i) => (hold[name] = pose[i]))
  el.animate(hold, { duration: 0, fill: 'forwards', pseudoElement: effect.pseudoElement || undefined })
  return true
}

/** Hear every animation that ends on the page, and let go of it a moment later:
 *  whoever else was waiting for its end (a transition's classes) goes first. */
export function startSettling(root = document) {
  const waiting = new Set()
  let timer = 0
  const run = () => {
    timer = 0
    for (const el of waiting) {
      for (const animation of el.getAnimations({ subtree: true })) {
        if (animation.animationName) letGo(animation)
      }
    }
    waiting.clear()
  }
  root.addEventListener(
    'animationend',
    (e) => {
      if (e.target && e.target.getAnimations) waiting.add(e.target)
      if (!timer) timer = setTimeout(run, 60)
    },
    true
  )
}
