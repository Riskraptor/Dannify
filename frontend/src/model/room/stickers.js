// Dannify's own stickers: drawn here, the same on every device, sent to a
// room by name ('dannify/wave') and drawn again from that name. A name this
// copy does not know is shown as words, never fetched from anywhere.
//
// Each is a small SVG on a 120 x 120 square; what moves is marked with an
// st-* class (components/room/RoomSticker.vue animates them, and holds still
// for those who asked for less motion).

const INK = '#0c1a12'
const GREEN = '#2ee27a'
const SHADE = '#1fae5c'

const body = `<path d="M60 16c24 0 42 17 42 42 0 27-17 48-42 48S18 85 18 58c0-25 18-42 42-42z" fill="${GREEN}"/><path d="M19 52c3 25 19 42 41 42s38-17 41-42c1 2 1 4 1 6 0 27-17 48-42 48S18 85 18 58c0-2 0-4 1-6z" fill="${SHADE}"/><ellipse cx="42" cy="33" rx="9" ry="5" fill="#fff" opacity=".35" transform="rotate(-28 42 33)"/>`
const eyes = `<ellipse cx="47" cy="56" rx="5" ry="7" fill="${INK}"/><ellipse cx="73" cy="56" rx="5" ry="7" fill="${INK}"/><circle cx="49" cy="53" r="1.8" fill="#fff"/><circle cx="75" cy="53" r="1.8" fill="#fff"/>`
const happyEyes = `<path d="M41 58q6-8 12 0M67 58q6-8 12 0" stroke="${INK}" stroke-width="4" fill="none" stroke-linecap="round"/>`
const cheeks = `<ellipse cx="37" cy="70" rx="6" ry="4" fill="#ff7a93" opacity=".55"/><ellipse cx="83" cy="70" rx="6" ry="4" fill="#ff7a93" opacity=".55"/>`
const smile = `<path d="M50 71q10 10 20 0" stroke="${INK}" stroke-width="4" fill="none" stroke-linecap="round"/>`
const grin = `<path d="M47 68q13 16 26 0z" fill="${INK}"/><path d="M53 76q7 4 14 0q-7-5-14 0z" fill="#ff6b81"/>`
const note = (x, y, color, cls = 'st-float', delay = 0) =>
  `<g class="${cls}" style="animation-delay:${delay}s"><g transform="translate(${x} ${y})" fill="${color}"><ellipse cx="0" cy="0" rx="5" ry="4" transform="rotate(-20)"/><rect x="3" y="-17" width="2.6" height="17"/><path d="M5.6-17q8 2 6 9" stroke="${color}" stroke-width="2.6" fill="none"/></g></g>`
const heart = (x, y, s, color = '#ff4d6d') =>
  `<path transform="translate(${x} ${y}) scale(${s})" d="M0 6C-9-2-12-8-7-12c3-2 6-1 7 2 1-3 4-4 7-2 5 4 2 10-7 18z" fill="${color}"/>`
const sparkle = (x, y, s, color, delay) =>
  `<g class="st-twinkle" style="animation-delay:${delay}s"><path transform="translate(${x} ${y}) scale(${s})" d="M0-12C1-4 4-1 12 0 4 1 1 4 0 12-1 4-4 1-12 0-4-1-1-4 0-12z" fill="${color}"/></g>`

const svg = (inner) => `<svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${inner}</svg>`

const ART = {
  wave: svg(
    `<g class="st-wave"><path d="M96 66c9-5 15-15 13-26" stroke="${GREEN}" stroke-width="13" stroke-linecap="round" fill="none"/><circle cx="109" cy="38" r="7.5" fill="${GREEN}"/></g>${body}${eyes}${cheeks}${smile}`
  ),
  dance: svg(
    `<g class="st-sway">${body}${happyEyes}${cheeks}${grin}</g>${note(16, 34, '#ffd166', 'st-float', 0)}${note(100, 26, '#7cc6ff', 'st-float', 0.6)}`
  ),
  headphones: svg(
    `${body}${happyEyes}${cheeks}${smile}<path d="M24 60a36 36 0 0 1 72 0" stroke="#273043" stroke-width="7" fill="none" stroke-linecap="round"/><rect x="13" y="52" width="15" height="26" rx="7" fill="#ff5c8a"/><rect x="92" y="52" width="15" height="26" rx="7" fill="#ff5c8a"/>${note(100, 22, '#ffd166', 'st-float', 0.3)}`
  ),
  love: svg(
    `${body}<g class="st-beat">${heart(47, 55, 0.95)}</g><g class="st-beat" style="animation-delay:.12s">${heart(73, 55, 0.95)}</g>${cheeks}${grin}`
  ),
  lol: svg(
    `${body}<path d="M40 50l11 6-11 6M80 50l-11 6 11 6" stroke="${INK}" stroke-width="4.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/>${grin}<g class="st-drip"><path d="M28 60q-5 9 0 12 5-3 0-12z" fill="#5cc8ff"/></g><g class="st-drip" style="animation-delay:.4s"><path d="M92 60q-5 9 0 12 5-3 0-12z" fill="#5cc8ff"/></g>`
  ),
  wow: svg(
    `${body}<circle cx="46" cy="55" r="9" fill="#fff"/><circle cx="74" cy="55" r="9" fill="#fff"/><circle cx="46" cy="56" r="4.5" fill="${INK}"/><circle cx="74" cy="56" r="4.5" fill="${INK}"/><ellipse cx="60" cy="78" rx="6" ry="8" fill="${INK}"/><g class="st-pop" stroke="#ffd166" stroke-width="4" stroke-linecap="round"><path d="M60 4v9M34 10l4 8M86 10l-4 8"/></g>`
  ),
  cool: svg(
    `${body}<path d="M32 50h56v5c0 8-6 14-13 14s-12-5-13-12h-4c-1 7-6 12-13 12s-13-6-13-14z" fill="${INK}"/><path d="M38 53h10" stroke="#fff" stroke-width="2.5" stroke-linecap="round" opacity=".7" class="st-glint"/><path d="M51 78q10 3 19-4" stroke="${INK}" stroke-width="4" fill="none" stroke-linecap="round"/>`
  ),
  sleep: svg(
    `${body}<path d="M41 58q6 5 12 0M67 58q6 5 12 0" stroke="${INK}" stroke-width="4" fill="none" stroke-linecap="round"/>${cheeks}<ellipse cx="60" cy="76" rx="4" ry="3" fill="${INK}"/><g class="st-zz" fill="#9db4ff" font-family="system-ui,sans-serif" font-weight="900"><text x="84" y="30" font-size="16">z</text><text x="96" y="16" font-size="12">z</text></g>`
  ),
  party: svg(
    `${body}${happyEyes}${cheeks}${grin}<path d="M47 22l16-28 13 30z" fill="#7c5cff"/><path d="M52 14l15 5M57 5l12 4" stroke="#ffd166" stroke-width="3"/><circle cx="63" cy="-6" r="5" fill="#ff5c8a" transform="translate(0 4)"/><g class="st-confetti"><rect x="14" y="20" width="6" height="10" rx="2" fill="#ffd166" transform="rotate(20 17 25)"/><rect x="98" y="30" width="6" height="10" rx="2" fill="#5cc8ff" transform="rotate(-25 101 35)"/><rect x="24" y="96" width="6" height="10" rx="2" fill="#ff5c8a" transform="rotate(40 27 101)"/></g>`
  ),
  feels: svg(
    `${body}<path d="M41 54q6-4 12 0M67 54q6-4 12 0" stroke="${INK}" stroke-width="4" fill="none" stroke-linecap="round"/><path d="M51 80q9-7 18 0" stroke="${INK}" stroke-width="4" fill="none" stroke-linecap="round"/><g class="st-drip"><path d="M44 60q-4 8 0 11 4-3 0-11z" fill="#5cc8ff"/></g><g class="st-drip" style="animation-delay:.5s"><path d="M76 60q-4 8 0 11 4-3 0-11z" fill="#5cc8ff"/></g>`
  ),
  vinyl: svg(
    `<g class="st-spin"><circle cx="60" cy="60" r="48" fill="#141414"/><circle cx="60" cy="60" r="40" fill="none" stroke="#2b2b2b" stroke-width="2"/><circle cx="60" cy="60" r="32" fill="none" stroke="#2b2b2b" stroke-width="2"/><circle cx="60" cy="60" r="17" fill="${GREEN}"/><path d="M53 54l6 6-6 6" stroke="${INK}" stroke-width="3" fill="none" stroke-linecap="round" stroke-linejoin="round"/><circle cx="60" cy="60" r="2.6" fill="#141414"/><path d="M28 36a40 40 0 0 1 20-14" stroke="#fff" stroke-width="3" opacity=".25" fill="none" stroke-linecap="round"/></g>`
  ),
  fire: svg(
    `<g class="st-flicker"><path d="M60 8c6 22 30 30 30 60a30 30 0 0 1-60 0c0-16 8-24 14-32 0 10 4 16 10 18-4-18 0-32 6-46z" fill="#ff6b2c"/><path d="M60 52c4 12 16 16 16 32a16 16 0 0 1-32 0c0-8 4-12 8-16 0 5 2 8 5 9-2-9 0-17 3-25z" fill="#ffd166"/></g>`
  ),
  heart: svg(`<g class="st-beat">${heart(60, 62, 3.4)}<ellipse cx="42" cy="40" rx="8" ry="5" fill="#fff" opacity=".4" transform="rotate(-35 42 40)"/></g>`),
  play: svg(
    `<circle class="st-ring" cx="60" cy="60" r="46" fill="none" stroke="${GREEN}" stroke-width="4"/><circle cx="60" cy="60" r="38" fill="${GREEN}"/><path d="M52 42l26 18-26 18z" fill="${INK}" stroke="${INK}" stroke-width="4" stroke-linejoin="round"/>`
  ),
  loud: svg(
    `<path d="M22 48h16l22-18v60L38 72H22z" fill="#273043" stroke="#273043" stroke-width="6" stroke-linejoin="round"/><g fill="none" stroke="${GREEN}" stroke-width="7" stroke-linecap="round"><path class="st-wave1" d="M72 46q8 14 0 28"/><path class="st-wave2" d="M84 36q16 24 0 48"/><path class="st-wave3" d="M96 26q24 34 0 68"/></g>`
  ),
  stars: svg(`${sparkle(38, 44, 2.2, '#ffd166', 0)}${sparkle(84, 34, 1.4, '#7cc6ff', 0.4)}${sparkle(76, 84, 1.8, GREEN, 0.8)}`),
}

/** The stickers in the order the picker shows them: 'dannify/<name>'. */
export const STICKERS = Object.keys(ART).map((name) => `dannify/${name}`)

/** What a sticker shows, in words for those who cannot see it (or a message's
 *  summary, or a notification). One this copy does not know: just "Sticker". */
export function stickerLabel(sticker, t) {
  const m = /^dannify\/([a-z0-9_-]{1,40})$/.exec(String(sticker || ''))
  if (!m || !Object.prototype.hasOwnProperty.call(ART, m[1])) return t('rooms.sticker')
  return t('rooms.stickerNamed', { what: t(`rooms.sticker_${m[1]}`) })
}

/** The drawing for *sticker*, or '' for one this copy does not know. */
export function stickerArt(sticker) {
  const m = /^dannify\/([a-z0-9_-]{1,40})$/.exec(String(sticker || ''))
  return (m && Object.prototype.hasOwnProperty.call(ART, m[1]) && ART[m[1]]) || ''
}
