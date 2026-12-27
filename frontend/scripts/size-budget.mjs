// The interface's weight, checked after every build so it can only go one
// way without somebody deciding it should. Run after `vite build`:
//
//   node scripts/size-budget.mjs
//
// The main script is what every start reads before anything is drawn;
// everything that can wait is split off into files fetched when needed
// (pages, dialogs, other languages). Raise a limit on purpose, never by
// accident.

import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { gzipSync } from 'node:zlib'

const BUDGET = {
  // KB, minified. From 620 for 4.18 (the one gate the owner's pause puts in
  // front of everything, the owner's changes as they come, the update page's
  // model and English for both, which have to be there at the first frame),
  // and from 665 for 5.0 (your devices: the player as shown, its button and
  // the line saying where music plays, on every screen; room links; and the
  // icons of the chat and the devices, all of which are in the main script),
  // and from 700 after 5.0 (private chats' place in the room's state, why a
  // song did not play told apart, notifications that open the right place),
  // and from 712 for 5.2 (OpenTune's feel on a phone: the glass dock and mini
  // player, the player's new face and its card that grows from the mini
  // player, the lyrics' looks and moves, the cover colouring the whole app,
  // the wallpaper's palette, the library's tiles, the rooms' fixes, and the
  // button that names a song, its listening loaded only when pressed), and
  // from 760 for the lyrics' romanised lines, the "did not load" state told
  // apart from "none found" and the owner's lyrics switch said in the panel
  // (1 KB measured, 2 allowed; the words without timing and the romanising
  // itself now load only when wanted), and
  // from 762 for live radio and podcasts (5 KB measured: only what the
  // player itself must know, a station kept between runs and shown live, the
  // ways in, and an episode picked up where it was left; radio's own code,
  // its pages, its station card and every word come when first wanted), and
  // from 767 for the rest of 5.2's last round (5 KB measured: the phone's
  // volume row and its line to Android, Name that song from Quick Settings and
  // the home screen, Home's shelves that swipe, Your devices said plainly, the
  // 5.2 tour, a search that answers before it settles, an artist page shown
  // from its first answer, and the next mix fetched while a song plays).
  // From 774 for Home's shortcuts to Name that song, radio and podcasts
  // (5.2.0 fix 2): on the first screen, so in the first script.
  // From 776 for the next upgrade: a Dannify profile and likes kept without
  // a Google account (they decide what the bar and the heart show from the
  // first screen), playlist covers and sorting, and about 1.5 KB that the
  // toolchain reinstalled from the same lock file adds by itself. The editors,
  // pictures, channel list and sorting load only when used.
  mainScript: 786,
  // KB, compressed as it travels. From 210 for listening together (4.16: the
  // player's hook for a room, the room's state and its ways in on every
  // screen; the engine and its window come only when a room is used), and
  // from 212 for 4.18, from 226 for 5.0, from 237 after it and from 241 for
  // what lets finished animations go, which saves far more than it weighs, and
  // from 242 for 5.2 (as mainScript says), and from 258 for the lyrics'
  // romanised lines and states (as mainScript says), and from 259 for live
  // radio and podcasts (as mainScript says), and from 261 for the rest of
  // 5.2's last round (as mainScript says).
  mainScriptGzip: 266,
  // KB: every script and style together, compressed. Every language is
  // counted though one is ever read; raised from 520 for the guided tour and
  // the special days' pages, which say everything in all six, and from 560
  // for the phone's own interface (4.16: its bar, places, sheets and pages),
  // and from 575 for the lyrics search and the owner's switches (4.16:
  // their windows, opened only when wanted, and their words in all six),
  // and from 600 for listening together (its window, engine and words), and
  // from 625 for 4.18 (the room's chat, the welcome back, the update page and
  // their words in all six, each language in a file of its own), and from
  // 685 for 5.0 (the chat's replies, stickers, pictures and files, the
  // devices' picker, pairing and settings, and their words in all six), and
  // from 740 after it (private chats, the live device picker, saying why a song
  // did not play, and their words in all six), and from 765 for 5.2 (naming a
  // song by its sound, more lyrics sources, the new looks and their words in
  // all six), and from 808 for the sound panel of 5.2 (fifteen bands and
  // their arithmetic, AutoEq's headphone search, the remixes, and their words
  // in all six: about 10 KB, all of it fetched only when the panel or
  // Settings opens, or when something is to be shaped), and from 818 for the
  // lyrics audit (romanised lines and their switch, the states and the glass
  // cards, and their words in all six: about 5 KB), and from 823 for live
  // radio and podcasts (their pages and places, the station lists and card,
  // playing a station, the podcasts' places, and their words in all six:
  // about 26 KB measured, all but the English words fetched only when radio
  // or podcasts are opened or played), and from 849 for the rest of 5.2's
  // last round (the volume row, the Listen shortcuts, the devices' words, the
  // 5.2 tour and the speed work, with their words in all six: about 7 KB),
  // and from 858 for the phone's updates made a must (its full-screen ask and
  // its words in all six) and station names kept short, and from 861 for
  // "Add a station" (its sheet, your stations, and their words in all six:
  // about 4 KB, all fetched only when radio is opened), and from 865 for the
  // phone's sound sheet that closes by its button, a pull or Back, the song
  // rows' ⋮ button and the picture of Android's switch (about 1.5 KB).
  // From 868 for 5.2.0 fix 2 (the shortcuts, the sound sheet in three tabs).
  // From 870 for the same (profile, likes, channels, playlist covers and sort).
  totalGzip: 884,
}

const assets = join(import.meta.dirname, '..', 'dist', 'assets')
const files = readdirSync(assets).filter((f) => /\.(js|css)$/.test(f))
const main = files.filter((f) => /^index-.*\.js$/.test(f))
if (main.length !== 1) {
  console.error(`expected one main script in dist/assets, found ${main.length}: run vite build first`)
  process.exit(1)
}

const kb = (n) => Math.round((n / 1024) * 10) / 10
const mainBytes = readFileSync(join(assets, main[0]))
const measured = {
  mainScript: kb(statSync(join(assets, main[0])).size),
  mainScriptGzip: kb(gzipSync(mainBytes, { level: 9 }).length),
  totalGzip: kb(files.reduce((sum, f) => sum + gzipSync(readFileSync(join(assets, f)), { level: 9 }).length, 0)),
}

let over = false
for (const [name, limit] of Object.entries(BUDGET)) {
  const value = measured[name]
  const ok = value <= limit
  over ||= !ok
  console.log(`${ok ? 'ok  ' : 'OVER'} ${name.padEnd(15)} ${String(value).padStart(7)} KB  (budget ${limit} KB)`)
}
if (over) {
  console.error('\nThe interface is heavier than its budget. Split off what can wait, or raise the budget on purpose.')
  process.exit(1)
}
