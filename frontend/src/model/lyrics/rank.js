// Lyrics found by hand, from wherever they were found, as one list: the
// surest first. Each result comes with how sure it is that these are the
// words of the recording asked about (`match`, 0 to 100, one scale for every
// source: Backend/dannify/lyrics.py, match_score). Here:
//
// - The same words found more than once are one result: the best of them
//   (timed before words alone, then the surer).
// - Found in more than one place, the words are surer; timed alike in more
//   than one place (most lines within half a second), the timing is too.
// - Then the surest first, and where two are about as sure, the timed one.

const SAME_TIME = 0.5

/** The words, without their timing, case or punctuation: what makes two
 *  results the same lyrics. */
export function wordsKey(r) {
  const lines = r.synced && r.synced.length ? r.synced.map((l) => l.text) : String(r.plain || '').split('\n')
  return lines
    .map((l) =>
      String(l || '')
        .toLowerCase()
        .replace(/[^\p{L}\p{N}]+/gu, '')
    )
    .filter(Boolean)
    .slice(0, 12)
    .join('|')
}

function timed(r) {
  return !!(r.synced && r.synced.length)
}

/** Most of their first lines sung within SAME_TIME of each other. */
export function timedAlike(a, b) {
  if (!timed(a) || !timed(b)) return false
  const x = a.synced.filter((l) => l.text).slice(0, 12)
  const y = b.synced.filter((l) => l.text).slice(0, 12)
  const n = Math.min(x.length, y.length)
  if (n < 3) return false
  let close = 0
  for (let i = 0; i < n; i++) if (Math.abs(x[i].time - y[i].time) <= SAME_TIME) close++
  return close / n >= 0.75
}

/** All the results, from every source, as one list, surest first. */
export function rankResults(lists) {
  const groups = new Map()
  for (const r of lists.flat()) {
    const key = wordsKey(r) || r.id
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(r)
  }
  const out = []
  for (const same of groups.values()) {
    same.sort((a, b) => Number(timed(b)) - Number(timed(a)) || (b.match || 0) - (a.match || 0))
    const best = same[0]
    const places = new Set(same.map((r) => r.source)).size
    let sure = best.match || 0
    if (places > 1) sure += 6
    if (same.slice(1).some((r) => timedAlike(best, r))) sure += 6
    out.push({ ...best, sure: Math.min(100, sure) })
  }
  return out.sort((a, b) => {
    if (a.this !== b.this) return a.this ? -1 : 1
    if (Math.abs(b.sure - a.sure) > 3) return b.sure - a.sure
    return Number(timed(b)) - Number(timed(a)) || b.sure - a.sure
  })
}
