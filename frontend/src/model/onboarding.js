import { ref } from 'vue'
import { isApp } from '/src/desktop/bridge'
import { useLibrary } from '/src/model/library'
import { tourAfterSetup } from '/src/model/tour'

// The first time Dannify opens after a fresh install, a short walk through
// the three choices worth making up front: how it looks, where saved music
// goes, and signing in to YouTube Music. Skippable at every step, and
// shown once.
//
// Never after an update. Every copy that has run before has its version in
// storage (api.js writes it on each start), so that is checked here, while
// the app is still loading and before this run has written anything. A
// library that already has songs in it is not a first run either, whatever
// storage says (a reset web profile, say).
//
// One exception: a phone's Android may close Dannify while the welcome sent
// the person to one of its own pages (allowing updates to install, from
// Android 11). The welcome then carries on where it was, once, a moment
// later (noteResume).

const KEY = 'dannify-onboarded'
const RESUME_KEY = 'dannify-onboarding-resume'
const RESUME_FRESH_MS = 10 * 60 * 1000

function read(key) {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function write(key, value) {
  try {
    localStorage.setItem(key, value)
  } catch {
    // Blocked storage: it may be shown once more, which is harmless.
  }
}

function forget(key) {
  try {
    localStorage.removeItem(key)
  } catch {
    // nothing kept
  }
}

// The step to carry on at, when Android closed the app during the welcome.
function takeResume() {
  let note = null
  try {
    note = JSON.parse(read(RESUME_KEY) || 'null')
  } catch {
    note = null
  }
  forget(RESUME_KEY)
  return note && typeof note.id === 'string' && Date.now() - (Number(note.at) || 0) < RESUME_FRESH_MS ? note.id : ''
}

/** The step the welcome carries on at, or '' to start from the beginning. */
export const resumeAt = isApp && !read(KEY) ? takeResume() : ''
const firstRun = isApp && !read(KEY) && (!read('version') || !!resumeAt)
const show = ref(false)

/** Going to one of Android's own pages from step *id*: kept, in case Android
 *  closes Dannify while it is there. */
export function noteResume(id) {
  write(RESUME_KEY, JSON.stringify({ id, at: Date.now() }))
}

/** Back from it with Dannify still running: nothing to carry on. */
export function clearResume() {
  forget(RESUME_KEY)
}

export function startOnboarding() {
  // (Read again: finished already this run, it is not started twice.)
  if (!firstRun || read(KEY)) {
    if (!read(KEY)) write(KEY, '1')
    return
  }
  // Shown at once: waiting for the library first drew Home for a moment,
  // between the first start's screen and the welcome. A library that has
  // songs after all (a reset web profile) has it step aside.
  show.value = true
  const library = useLibrary()
  Promise.resolve(library.ensureLoaded())
    .catch(() => {})
    .then(() => {
      if (library.tracks.value.length > 0) {
        show.value = false
        write(KEY, '1')
      }
    })
}

export function finishOnboarding() {
  show.value = false
  write(KEY, '1')
  clearResume()
  // Set up: now the walk round it.
  tourAfterSetup()
}

export function useOnboarding() {
  return { show, finish: finishOnboarding, resumeAt }
}
