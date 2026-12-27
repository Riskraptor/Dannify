import { ref } from 'vue'

// The page's own name, as its header says it: the phone's top bar shows it
// once the header has scrolled by, and Now Playing names it as where the
// music came from. On its own, so the song lists can read it without the
// rest of the interface's state (model/ui.js shares it as ui.pageTitle).
export const pageTitle = ref('')

// The colour of the page's picture (an artist's photo, an album's cover) as
// 'r g b', dark enough for white words: the phone's top bar takes it once
// the page has scrolled under it. '' for none.
export const pageTone = ref('')

// Whether the page's own large title has gone under the top bar
// (model/titleUnderBar.js): false while it is still in sight, and null for a
// page without one, which the bar names as soon as it scrolls.
export const titleUnder = ref(null)

// The page starts with a photo under the clear top bar (an artist's): the
// bar's buttons sit on dark rounds to be seen on it.
export const pagePicture = ref(false)
