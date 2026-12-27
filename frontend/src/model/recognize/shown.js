// The little that the button needs at start: whether it is shown, and how to
// open the sheet. Everything else (the microphone, the recognizer, the sheet)
// is loaded the first time it is pressed, so it costs the start nothing.

import { computed } from 'vue'
import { isTv } from '/src/desktop/bridge'
import { isOff } from '/src/model/control'

/** Whether the button is shown: not on a television (no microphone to
 *  speak of), and not while the owner has the part switched off. */
export const recognizeShown = computed(() => !isTv && !isOff('recognize'))

/** The sheet, listening at once. */
export function openRecognize() {
  return import('/src/model/recognize/recognizer').then((m) => m.openRecognize())
}
