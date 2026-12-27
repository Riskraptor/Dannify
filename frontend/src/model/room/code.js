// A room's code: six of these, no 0 or O, no 1 or I (rooms/server.py).

export const ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
export const CODE_LEN = 6
const ONE = '[A-HJ-NP-Z2-9]'
const WHOLE = new RegExp(`^${ONE}{6}$`)
// Written out in an invite, upper case, alone or split in two halves.
const WRITTEN = new RegExp(`(?:^|[^A-Za-z0-9])(${ONE}{3})[ \\u00a0-]?(${ONE}{3})(?![A-Za-z0-9])`, 'g')

/** What was typed, as a code's letters: upper case, and only those a code
 *  has (spaces, dashes and look-alikes left out). */
export function codeLetters(text) {
  return String(text || '')
    .toUpperCase()
    .split('')
    .filter((c) => ALPHABET.includes(c))
    .join('')
}

/** Whether *text* has letters no code has (0, O, 1, I, or anything else
 *  that is not a space or a dash): for a hint while typing. */
export function hasStrangers(text) {
  return /[^A-Za-z2-9\s-]|[01oOiI]/.test(String(text || ''))
}

/** The invite link in *text*, if any: its code, and when it ends (ms, 0 for
 *  a link that does not say). dannify://join/ABC234, or the website's
 *  /Dannify/join/?c=ABC234&e=<seconds>. */
export function linkIn(text) {
  const s = String(text || '')
  const app = s.match(/dannify:\/\/join\/?(?:\?(?:code|c)=)?([A-Za-z0-9]{6})(?![A-Za-z0-9])/i)
  if (app) return { code: app[1].toUpperCase(), ends: 0 }
  // The website's room page (from 5.0): https://<site>/r/ABC234.
  const page = s.match(/https:\/\/[A-Za-z0-9.-]+\/r\/([A-Za-z0-9]{6})(?![A-Za-z0-9])([^\s]*)/i)
  if (page) {
    const ends = (page[2] || '').match(/[?&#]e=(\d{9,11})/)
    return { code: page[1].toUpperCase(), ends: ends ? Number(ends[1]) * 1000 : 0 }
  }
  const site = s.match(/\/Dannify\/join\/?(?:\?c=|#)([A-Za-z0-9]{6})(?![A-Za-z0-9])([^\s]*)/i)
  if (!site) return null
  const ends = (site[2] || '').match(/[?&#]e=(\d{9,11})/)
  return { code: site[1].toUpperCase(), ends: ends ? Number(ends[1]) * 1000 : 0 }
}

/**
 * The room's code in whatever was pasted or shared: an invite link, the
 * code alone (spaced, dashed, any case), or a message with the code written
 * in it ("Join my room: ABC 234"). Null when there is none, or more than one
 * and no telling which.
 */
export function findCode(text) {
  const s = String(text || '')
  const link = linkIn(s)
  if (link) return { ...link, link: true }
  const bare = s.trim().replace(/[\s-]/g, '').toUpperCase()
  if (WHOLE.test(bare)) return { code: bare, ends: 0, link: false }
  const written = new Set([...s.matchAll(WRITTEN)].map((m) => m[1] + m[2]))
  if (written.size === 1) return { code: [...written][0], ends: 0, link: false }
  if (written.size > 1) {
    // Words in capitals beside it ("PLEASE JOIN ABC234"): the one with a figure.
    const figured = [...written].filter((c) => /\d/.test(c))
    if (figured.length === 1) return { code: figured[0], ends: 0, link: false }
  }
  return null
}

/** Whether a code is whole. */
export function isCode(text) {
  return WHOLE.test(String(text || ''))
}
