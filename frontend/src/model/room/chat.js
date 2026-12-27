// What a room's chat needs that is only words: who is named in a message,
// how messages group, each person's colour and initial. No Vue here, and no
// HTML: a message is always shown as text.

// A formatter costs far more to make than to use, and a long chat draws hundreds
// of rows: each one is made once.
const formatters = new Map()
function made(kind, locale, make) {
  const key = `${kind}|${locale}`
  if (!formatters.has(key)) formatters.set(key, make())
  return formatters.get(key)
}

// Half of an emoji alone (a lone surrogate): what a cut in the middle of one
// leaves. The relay could not send it on, and closed the line of everyone in
// the room over it.
const LONE = /[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g

/** *text* at most *n* long (in what JavaScript counts), never cut in the
 *  middle of an emoji, and with no half of one left in it. */
export function cut(text, n) {
  let s = String(text ?? '').replace(LONE, '\ufffd')
  if (s.length <= n) return s
  const last = s.charCodeAt(n - 1)
  s = s.slice(0, last >= 0xd800 && last <= 0xdbff ? n - 1 : n)
  return s
}

// What the relay takes out of a message or a name (rooms/server.py, clean_text
// and clean_name), and the white space Python trims at either end.
const CONTROLS = /[\u0000-\u0008\u000b-\u001f\u007f‪-‮⁦-⁩]/g
const NAME_CONTROLS = /[\u0000-\u001f\u007f‪-‮⁦-⁩]/g
const SPACE = '\\t\\n\\v\\f\\r \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000'
const EDGES = new RegExp(`^[${SPACE}]+|[${SPACE}]+$`, 'g')

/** A message as the relay passes it on: no controls or marks that turn text
 *  around, at most one empty line in a row, trimmed, at most *max* long. Made
 *  so here first, what this device sends is what comes back, and is known for
 *  its own (it was not, and went again after a dropped line: twice). */
export function cleanSay(text, max = 300) {
  return cut(String(text ?? '').replace(CONTROLS, '').replace(/\n{3,}/g, '\n\n').replace(EDGES, ''), max).replace(EDGES, '')
}

/** A name as the relay keeps it ('' for none). */
export function cleanName(text, max = 32) {
  return cut(String(text ?? '').replace(NAME_CONTROLS, '').replace(EDGES, ''), max).replace(EDGES, '')
}

/** A name set apart inside a sentence, so one written right to left (or
 *  ending in a figure or a mark) does not turn the words around it. */
export function isolate(name) {
  return `⁨${String(name || '')}⁩`
}

/** A message of only an emoji or three: shown large, as people expect. */
export function onlyEmoji(text) {
  const s = String(text || '').trim()
  if (!s || s.length > 40) return false
  if (!/^(?:\p{Extended_Pictographic}|\p{Emoji_Modifier}|\p{Regional_Indicator}|️|‍|⃣|\s)+$/u.test(s)) return false
  let count = 0
  try {
    for (const seg of made('graphemes', undefined, () => new Intl.Segmenter(undefined, { granularity: 'grapheme' })).segment(s)) if (seg.segment.trim()) count += 1
  } catch {
    count = [...s.replace(/\s/g, '')].length
  }
  return count > 0 && count <= 3
}

/** The first letter of a name, as an avatar shows it. */
export function initial(name) {
  const first = [...String(name || '').trim()][0]
  return first ? first.toLocaleUpperCase() : '?'
}

/** The same hue for the same name, on every device. */
export function hueOf(name) {
  let h = 0
  for (const ch of String(name || '')) h = (h * 31 + ch.codePointAt(0)) % 360
  return h
}

/** An avatar's colours. */
export function tint(name) {
  return { background: `hsl(${hueOf(name)} 62% 42%)` }
}

/** A name in its colour, readable on the room window in either theme. */
export function nameColor(name) {
  return `hsl(${hueOf(name)} 70% var(--rp-name-l, 62%))`
}

const BOUNDARY = /[\s.,!?;:)\]}"'’…-]/
// An @ straight after a letter or a figure is an address (ana@mail.com),
// not a mention.
const WORDY = /[\p{L}\p{N}_]/u

function lower(s) {
  return String(s || '').toLocaleLowerCase()
}

function standsAlone(s, at, length) {
  const before = at > 0 ? s.charAt(at - 1) : ''
  const after = s.charAt(at + 1 + length)
  return !(before && WORDY.test(before)) && (!after || BOUNDARY.test(after))
}

/** Whether *text* says @name (whole, any case). */
export function names(text, name) {
  const want = lower(name).trim()
  if (!want) return false
  const s = lower(text)
  let i = s.indexOf('@' + want)
  while (i >= 0) {
    if (standsAlone(s, i, want.length)) return true
    i = s.indexOf('@' + want, i + 1)
  }
  return false
}

/** The ids of the people *text* names with @, longest names first so that
 *  "@Ana Maria" is not taken for "@Ana". */
export function mentionsIn(text, people, selfId = '') {
  const out = []
  const sorted = [...(people || [])].sort((a, b) => String(b.name).length - String(a.name).length)
  let rest = String(text || '')
  for (const p of sorted) {
    if (p.id === selfId || out.includes(p.id)) continue
    if (names(rest, p.name)) {
      out.push(p.id)
      // Taken out, so a shorter name inside it is not found in it again.
      rest = rest.replace(new RegExp('@' + p.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'giu'), ' ')
    }
  }
  return out
}

/**
 * A message cut into what is plain and what names somebody: [{ text }, {
 * text: '@Ana', at: true, me: false }]. Only the names of people given are
 * found; everything else stays plain text.
 */
export function parts(text, people, myName = '') {
  const s = String(text || '')
  const list = [...new Set((people || []).map((p) => String(p.name || '').trim()).filter(Boolean))].sort(
    (a, b) => b.length - a.length
  )
  if (!list.length || !s.includes('@')) return [{ text: s }]
  const out = []
  let plain = ''
  let i = 0
  const low = lower(s)
  while (i < s.length) {
    if (s[i] === '@') {
      const hit = list.find((n) => low.startsWith('@' + lower(n), i) && standsAlone(s, i, n.length))
      if (hit) {
        if (plain) out.push({ text: plain })
        plain = ''
        const piece = s.slice(i, i + 1 + hit.length)
        out.push({ text: piece, at: true, me: !!myName && lower(hit) === lower(myName).trim() })
        i += piece.length
        continue
      }
    }
    plain += s[i]
    i += 1
  }
  if (plain) out.push({ text: plain })
  return out
}

/** The word being typed after an @, for the list of names to pick from:
 *  { start, query }, or null when the caret is not in one. */
export function atWord(text, caret) {
  const before = String(text || '').slice(0, caret)
  const m = before.match(/(?:^|\s)@([^\s@]{0,32})$/)
  if (!m) return null
  return { start: caret - m[1].length - 1, query: m[1] }
}

/** People whose names start with (or have a word starting with) *query*. */
export function matchPeople(people, query, selfId = '') {
  const q = lower(query)
  return (people || [])
    .filter((p) => p.id !== selfId)
    .filter((p) => !q || lower(p.name).startsWith(q) || lower(p.name).split(/\s+/).some((w) => w.startsWith(q)))
    .slice(0, 6)
}

// Messages from one person this close together are one group.
export const GROUP_GAP = 5 * 60 * 1000

/** Whether message *i* in *list* starts a new group (a new face). */
export function startsGroup(list, i) {
  const m = list[i]
  const prev = list[i - 1]
  if (!prev || m.kind !== 'said' || prev.kind !== 'said') return true
  return prev.from !== m.from || m.local - prev.local > GROUP_GAP
}

/** Whether message *i* is the last of its group. */
export function endsGroup(list, i) {
  return i === list.length - 1 || startsGroup(list, i + 1)
}

/** "now", "2 min ago", in the language given. */
export function ago(then, now = Date.now(), locale = 'en') {
  const s = Math.round((now - then) / 1000)
  let fmt
  try {
    fmt = made('ago', locale, () => new Intl.RelativeTimeFormat(locale, { numeric: 'auto', style: 'short' }))
  } catch {
    fmt = made('ago', 'en', () => new Intl.RelativeTimeFormat('en', { numeric: 'auto', style: 'short' }))
  }
  if (s < 45) return fmt.format(0, 'second')
  if (s < 3600) return fmt.format(-Math.round(s / 60), 'minute')
  if (s < 86400) return fmt.format(-Math.round(s / 3600), 'hour')
  return fmt.format(-Math.round(s / 86400), 'day')
}

/** The time of day of *local*, in the language given; '' when it cannot be said. */
export function timeOf(local, locale = 'en') {
  try {
    return made('time', locale, () => new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit' })).format(new Date(local))
  } catch {
    return ''
  }
}

/** Seconds as a countdown: "1:05". */
export function mmss(seconds) {
  const s = Math.max(0, Math.round(seconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** How long until *until* (ms), as a short duration: "4 h 20 min", "12 min",
 *  "0:42". */
export function left(until, now = Date.now(), locale = 'en') {
  const s = Math.max(0, Math.round((until - now) / 1000))
  const unit = (n, u) => {
    try {
      return new Intl.NumberFormat(locale, { style: 'unit', unit: u, unitDisplay: 'short' }).format(n)
    } catch {
      return `${n} ${u === 'hour' ? 'h' : 'min'}`
    }
  }
  if (s < 60) return `0:${String(s).padStart(2, '0')}`
  // Whole minutes first, then hours: rounding the minutes of an hour on
  // their own said "11 hr 60 min" a moment after a code was made.
  const mins = Math.ceil(s / 60)
  if (mins < 60) return unit(mins, 'minute')
  const h = Math.floor(mins / 60)
  const m = mins % 60
  return m ? `${unit(h, 'hour')} ${unit(m, 'minute')}` : unit(h, 'hour')
}
