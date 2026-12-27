// The tours, as data. Each step points at something named with data-tour
// (`target`), says where its words go (`place`), which page it is on
// (`route`, with its `query` when it needs one), and whether it waits for the
// person to try it (`try`: 'type' in the box, or 'click' on `tryTarget`). A
// step whose target is not on screen is passed over when it is `optional`,
// and said in the middle otherwise. Its words are tour.<id>Title,
// tour.<id>Text and, for a try, tour.<id>Try.

export const TOURS = {
  welcome: [
    { id: 'hello', icon: 'ph:hand-waving-fill' },
    { id: 'search', target: 'search', place: 'bottom', try: 'type' },
    { id: 'links', icon: 'ph:link-bold' },
    { id: 'lately', target: 'lately', place: 'bottom', route: 'Home', optional: true },
    { id: 'mixes', target: 'mixes', place: 'top', route: 'Home', optional: true },
    { id: 'library', target: 'library', place: 'right' },
    { id: 'player', target: 'player', place: 'top', try: 'click', tryTarget: 'np-cover' },
    { id: 'lyrics', target: 'lyrics-btn', place: 'top' },
    { id: 'rooms', target: 'rooms', place: 'top' },
    { id: 'sound', target: 'sound', place: 'top' },
    { id: 'stats', target: 'nav-stats', place: 'right' },
    { id: 'phone', target: 'get-phone', place: 'right', optional: true },
    { id: 'keys', icon: 'ph:keyboard-fill' },
    { id: 'settings', target: 'nav-settings', place: 'right' },
    { id: 'done', icon: 'ph:confetti-fill', celebrate: true },
  ],
}

// A phone's own: the search field is on the Search page, the library and the
// stats are places on the bottom bar, the player is the mini player, and
// settings are behind your picture. A phone has no volume to scroll or lyrics
// button on its bar, so those steps are not there.
export const PHONE_TOURS = {
  welcome: [
    { id: 'hello', icon: 'ph:hand-waving-fill' },
    { id: 'search', target: 'search', place: 'bottom', route: 'Search', try: 'type' },
    { id: 'links', icon: 'ph:link-bold' },
    { id: 'lately', target: 'lately', place: 'bottom', route: 'Home', optional: true },
    { id: 'mixes', target: 'mixes', place: 'top', route: 'Home', optional: true },
    { id: 'library', target: 'library', place: 'top' },
    { id: 'player', target: 'player', place: 'top', optional: true, try: 'click', tryTarget: 'np-cover' },
    { id: 'lyricsPhone', icon: 'ph:microphone-stage-fill' },
    { id: 'roomsPhone', icon: 'ph:users-three-fill' },
    { id: 'stats', target: 'nav-stats', place: 'top' },
    { id: 'settings', target: 'me', place: 'bottom' },
    { id: 'done', icon: 'ph:confetti-fill', celebrate: true },
  ],
}

// Where updates are: About, in Settings.
const ABOUT = { route: 'Settings', query: { pane: 'about' } }

// What each version brought, shown where it is: the "new" tour, after its
// update and from Settings. By version (major.minor), newest first; each has
// a computer's steps and a phone's. The steps between the first and the last
// are also the version's highlights, when its release notes cannot be had.
export const NEW_TOURS = {
  '5.3': {
    desktop: [
      { id: 'newHello', icon: 'ph:sparkle-fill' },
      { id: 'n53Profile', icon: 'ph:user-circle-fill' },
      { id: 'n53Likes', icon: 'ph:heart-fill' },
      { id: 'n53Playlists', icon: 'ph:playlist-fill' },
      { id: 'newDone', icon: 'ph:confetti-fill', celebrate: true },
    ],
    phone: [
      { id: 'newHello', icon: 'ph:sparkle-fill' },
      { id: 'n53Profile', icon: 'ph:user-circle-fill' },
      { id: 'n53Likes', icon: 'ph:heart-fill' },
      { id: 'n53Playlists', icon: 'ph:playlist-fill' },
      { id: 'newDone', icon: 'ph:confetti-fill', celebrate: true },
    ],
  },
  '5.2': {
    desktop: [
      { id: 'newHello', icon: 'ph:sparkle-fill' },
      { id: 'n52LookPc', icon: 'ph:palette-fill' },
      { id: 'n52ListenPc', icon: 'ph:waveform-bold' },
      { id: 'n52Radio', icon: 'ph:radio-fill' },
      { id: 'n52Sound', target: 'sound', place: 'top', optional: true, icon: 'ph:faders-fill' },
      { id: 'n52Lyrics', target: 'lyrics-btn', place: 'top', optional: true, icon: 'ph:microphone-stage-fill' },
      { id: 'newDone', icon: 'ph:confetti-fill', celebrate: true },
    ],
    phone: [
      { id: 'newHello', icon: 'ph:sparkle-fill' },
      { id: 'n52Look', icon: 'ph:palette-fill' },
      { id: 'n52Listen', icon: 'ph:waveform-bold' },
      { id: 'n52Radio', icon: 'ph:radio-fill' },
      { id: 'n52Sound', icon: 'ph:faders-fill' },
      { id: 'n52Lyrics', icon: 'ph:microphone-stage-fill' },
      { id: 'n52Widgets', icon: 'ph:squares-four-fill' },
      { id: 'newDone', icon: 'ph:confetti-fill', celebrate: true },
    ],
  },
  '5.0': {
    desktop: [
      { id: 'newHello', icon: 'ph:sparkle-fill' },
      { id: 'n50Chat', target: 'rooms', place: 'top', optional: true, icon: 'ph:chats-circle-fill' },
      { id: 'n50Devices', target: 'devices', place: 'top', optional: true, icon: 'ph:devices-fill' },
      { id: 'n50Steady', icon: 'ph:wifi-high-fill' },
      { id: 'n50Lyrics', icon: 'ph:microphone-stage-fill' },
      { id: 'newDone', icon: 'ph:confetti-fill', celebrate: true },
    ],
    phone: [
      { id: 'newHello', icon: 'ph:sparkle-fill' },
      { id: 'n50Chat', icon: 'ph:chats-circle-fill' },
      { id: 'n50Background', icon: 'ph:moon-stars-fill' },
      { id: 'n50Notify', icon: 'ph:bell-ringing-fill' },
      { id: 'n50Devices', icon: 'ph:devices-fill' },
      { id: 'n50Lyrics', icon: 'ph:microphone-stage-fill' },
      { id: 'newDone', icon: 'ph:confetti-fill', celebrate: true },
    ],
  },
  '4.18': {
    desktop: [
      { id: 'newHello', icon: 'ph:sparkle-fill' },
      { id: 'n418Update', target: 'update-hero', place: 'bottom', ...ABOUT, icon: 'ph:rocket-launch-fill' },
      { id: 'n418Rooms', target: 'rooms', place: 'top', optional: true, icon: 'ph:chats-circle-fill' },
      { id: 'n418Live', icon: 'ph:lightning-fill' },
      { id: 'n418Welcome', icon: 'ph:hand-waving-fill' },
      { id: 'newDone', icon: 'ph:confetti-fill', celebrate: true },
    ],
    phone: [
      { id: 'newHello', icon: 'ph:sparkle-fill' },
      { id: 'n418Update', target: 'update-hero', place: 'bottom', ...ABOUT, icon: 'ph:rocket-launch-fill' },
      { id: 'n418Install', target: 'update-install', place: 'top', ...ABOUT, optional: true, icon: 'ph:shield-check-fill' },
      { id: 'n418Rooms', icon: 'ph:chats-circle-fill' },
      { id: 'n418Live', icon: 'ph:lightning-fill' },
      { id: 'n418Welcome', icon: 'ph:hand-waving-fill' },
      { id: 'newDone', icon: 'ph:confetti-fill', celebrate: true },
    ],
  },
  '4.17': {
    desktop: [
      { id: 'newHello', icon: 'ph:sparkle-fill' },
      { id: 'newChat', target: 'rooms', place: 'top', optional: true, icon: 'ph:chats-circle-fill' },
      { id: 'newLyrics', icon: 'ph:microphone-stage-fill' },
      { id: 'newSync', icon: 'ph:arrows-clockwise-bold' },
      { id: 'newPhone', target: 'get-phone', place: 'right', optional: true, icon: 'ph:device-mobile-fill' },
      { id: 'newDone', icon: 'ph:confetti-fill', celebrate: true },
    ],
    phone: [
      { id: 'newHello', icon: 'ph:sparkle-fill' },
      { id: 'newChat', icon: 'ph:chats-circle-fill' },
      { id: 'newLyrics', icon: 'ph:microphone-stage-fill' },
      { id: 'newSync', icon: 'ph:arrows-clockwise-bold' },
      { id: 'newDone', icon: 'ph:confetti-fill', celebrate: true },
    ],
  },
}

function minor(version) {
  const found = /^v?(\d+)\.(\d+)/.exec(String(version || ''))
  return found ? [Number(found[1]), Number(found[2])] : null
}

/**
 * The "new" tour's entry for *version*: its own, else the newest one older
 * than it (a fix release shows its release's), else the newest there is.
 */
function entryFor(version) {
  const want = minor(version)
  const keys = Object.keys(NEW_TOURS)
  if (!want) return NEW_TOURS[keys[0]]
  const own = `${want[0]}.${want[1]}`
  if (NEW_TOURS[own]) return NEW_TOURS[own]
  const older = keys
    .map((k) => ({ k, v: minor(k) }))
    .filter(({ v }) => v[0] < want[0] || (v[0] === want[0] && v[1] < want[1]))
    .sort((a, b) => b.v[0] - a.v[0] || b.v[1] - a.v[1])[0]
  return NEW_TOURS[older ? older.k : keys[0]]
}

/** The "new" tour of *version*, a phone's or a computer's. */
export function newTour(version, phone) {
  const entry = entryFor(version)
  return phone ? entry.phone : entry.desktop
}

/** The steps of *name* ('welcome' or 'new') for *version*. */
export function tourSteps(name, { phone = false, version = '' } = {}) {
  if (name === 'new') return newTour(version, phone)
  const set = phone ? PHONE_TOURS : TOURS
  return set[name] || set.welcome
}

/**
 * What *version* brought, in Dannify's own words (its tour's steps between
 * the first and the last): `[{ id, icon }]`, the words being
 * tour.<id>Title and tour.<id>Text. Only a version with a tour of its own
 * has any.
 */
export function highlightsOf(version, phone = false) {
  const want = minor(version)
  if (!want || !NEW_TOURS[`${want[0]}.${want[1]}`]) return []
  return newTour(version, phone)
    .slice(1, -1)
    .map(({ id, icon }) => ({ id, icon: icon || 'ph:sparkle-fill' }))
}

export function hasHighlights(version) {
  return highlightsOf(version).length > 0
}
