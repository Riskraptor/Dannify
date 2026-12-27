// How the words of a song light up as they are sung: one look for every
// lyrics view, chosen in Settings and kept on this device.
//
//   fluid    the lines further from the one sung are smaller, dimmer and
//            softly blurred; the word being sung fills with a soft edge
//   karaoke  every line the same size and sharp; the sung words glow
//   focus    the line sung stands out from lines drawn much smaller and
//            more blurred
//   minimal  no blur and no change of size: only light and shade
//   bounce   as fluid, and each word gives a little hop as it starts
//   reveal   the words still to come are barely there, and appear as sung

import { ref } from 'vue'

const KEY = 'dn.lyricsStyle'
export const LYRICS_STYLES = ['fluid', 'karaoke', 'focus', 'minimal', 'bounce', 'reveal']

function read() {
  try {
    const kept = localStorage.getItem(KEY)
    return LYRICS_STYLES.includes(kept) ? kept : 'fluid'
  } catch {
    return 'fluid'
  }
}

export const lyricsStyle = ref(read())

export function setLyricsStyle(style) {
  if (!LYRICS_STYLES.includes(style)) return
  lyricsStyle.value = style
  try {
    localStorage.setItem(KEY, style)
  } catch {
    // A browser that keeps nothing: the choice lasts until it is closed.
  }
}
