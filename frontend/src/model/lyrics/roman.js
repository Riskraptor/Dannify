// Romanised lines: under each line of lyrics in another script (Japanese,
// Korean, Chinese, Cyrillic, Greek, Arabic, Hindi...), the same line in Latin
// letters, smaller, so it can be sung along (as OpenTune has it). On unless
// turned off in Settings, and kept on this device.
//
// The romanising is the server's (Backend/dannify/lyrics_roman.py): it has
// the tables for the Han characters, and the window stays light. The whole
// song goes at once, since whether its Han characters are Japanese or
// Chinese is decided by all of it.

import { ref, watch, effectScope } from 'vue'
import API from '/src/model/api'
import { lyricsLines, lyricsPlain } from '/src/model/player/lyrics'

const KEY = 'dn.lyricsRoman'

function read() {
  try {
    return localStorage.getItem(KEY) !== '0'
  } catch {
    return true
  }
}

export const romanOn = ref(read())

export function setRomanOn(on) {
  romanOn.value = !!on
  try {
    localStorage.setItem(KEY, on ? '1' : '0')
  } catch {
    // A browser that keeps nothing: until it is closed.
  }
}

// Letters of a script read in another alphabet. Latin with accents, digits,
// punctuation and notes are not.
const OTHER =
  /[\u0370-\u03ff\u1f00-\u1fff\u2e80-\u2fdf\u0400-\u052f\u0530-\u058f\u0590-\u05ff\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\u0900-\u0d7f\u10a0-\u10ff\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7a3\uf900-\ufaff\ufb1d-\ufdff\ufe70-\ufeff\uff66-\uff9f]/

export function needsRoman(text) {
  return !!text && OTHER.test(text)
}

/** The lines of a song worth romanising, once each, in order. */
export function romanWanted(texts) {
  const seen = new Set()
  for (const text of texts) if (needsRoman(text)) seen.add(text)
  return [...seen]
}

// The romanised line for each line's text, for the song on screen.
export const romanOf = ref(new Map())

// Songs already asked about, newest last: switching back and forth between
// two versions, or going back a song, asks nothing again.
const kept = new Map()
const KEEP = 12
let asked = 0

async function update() {
  const mine = ++asked
  const texts = (lyricsLines.value || []).length
    ? lyricsLines.value.map((l) => l.text || '')
    : String(lyricsPlain.value || '').split(/\r?\n/).map((l) => l.trim())
  const wanted = romanOn.value ? romanWanted(texts) : []
  if (!wanted.length) {
    romanOf.value = new Map()
    return
  }
  const key = wanted.join('\n')
  if (kept.has(key)) {
    romanOf.value = kept.get(key)
    return
  }
  try {
    const res = await API.romanizeLyrics(wanted)
    const roman = (res.data && res.data.roman) || []
    const map = new Map()
    wanted.forEach((text, i) => roman[i] && map.set(text, roman[i]))
    kept.set(key, map)
    while (kept.size > KEEP) kept.delete(kept.keys().next().value)
    if (mine === asked) romanOf.value = map
  } catch {
    // An older server, or none: the lyrics simply have no second line.
    if (mine === asked) romanOf.value = new Map()
  }
}

let started = false

/** The romanised lines, kept up to date with the lyrics on screen. */
export function useRoman() {
  if (!started) {
    started = true
    effectScope(true).run(() => watch([lyricsLines, lyricsPlain, romanOn], update, { immediate: true }))
  }
  return { romanOn, romanOf }
}
