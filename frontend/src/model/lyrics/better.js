// Whether lyrics that came later are worth swapping in for the ones on
// screen while the song plays: any over none, word by word over line by line.

const hasWords = (lines) => Array.isArray(lines) && lines.some((l) => Array.isArray(l.words) && l.words.length)

/** Whether *next* (an answer with `synced` lines) beats the lines shown, *now*. */
export function isBetter(now, next) {
  if (!next || !Array.isArray(next.synced) || !next.synced.length) return false
  if (!now.length) return true
  return hasWords(next.synced) && !hasWords(now)
}
