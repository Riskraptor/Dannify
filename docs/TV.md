# Dannify on a television

Where Dannify stands on TVs, and the way to every other one.

## Now: Android TV, Google TV and Fire TV

The Android app is a TV app too (branch `tv`). The same APK:

- installs on a television and appears in its launcher (no touch screen
  needed, the TV launcher's entry, a 320 x 180 dp banner drawn by
  `packaging/brand/make_icons.py`);
- knows it is on one (`Screen.isTv`: the television mode, the leanback
  feature, or Fire TV's own) and tells the page before it draws
  (`html.is-tv`);
- is moved with a remote (`frontend/src/model/tvNav.js`): the arrows go to the
  nearest thing in their direction, OK presses it, Back goes back, the
  remote's play and pause work through the media session. The focus is
  always drawn plainly, and never left in the air.

Tried on the Google TV emulator (Android 16, 1080p, x86_64): the welcome,
Home's rows, an artist, a playlist, playing a song, the player's menu, Back.

That covers Sony, TCL, Hisense, Philips, Xiaomi and other Google TV and
Android TV sets, Chromecast with Google TV, Nvidia Shield and Amazon's Fire TV
(installed from the APK).

### The 32-bit catch

Dannify for Android is built for 64-bit processors (arm64-v8a, x86_64). Many
televisions and sticks run 32-bit Android even on 64-bit chips: most Fire TV
Sticks, Chromecast with Google TV, many budget sets. They cannot install it.

The Python inside the app (Chaquopy) supports 32-bit ARM (armeabi-v7a) only
for Python 3.11 and older; Dannify uses 3.14. Reaching those sets means one
of:

1. **A second, 32-bit APK on Python 3.11.** The backend kept to what 3.11
   can run (checked in CI), and the Android native workflow built for
   armeabi-v7a too (pydantic-core, the media tool, QuickJS). The most
   televisions, for the most work.
2. **Waiting for Chaquopy** to support 32-bit on newer Pythons. No date.

Option 1 is the one that reaches "any Android TV". What it takes, as found on
2026-10-25:

- **The backend runs on 3.11 already.** Every module parses as 3.11, and the
  whole test suite passes on CPython 3.11.17 (888 passed, 15 skipped; the one
  more skip is a test that needs a newer Python). CI would keep it so.
- **pydantic-core is the hard part.** Chaquopy's package index has no build
  of it, and cibuildwheel's Android platform is for Python 3.13 and later,
  64-bit only. Chaquopy's older build tool (`server/pypi/build-wheel.py`,
  Linux) builds Rust packages for armeabi-v7a on 3.11: a recipe for
  pydantic-core (maturin, the `rust` requirement), in a CI job of its own.
- The media tool and QuickJS built for armeabi-v7a by the same scripts.
- A third APK (`-arm32`) in the release workflow and `publish.ps1`, the
  updater choosing it on a 32-bit device, and the download page offering it
  to "older TVs and sticks".

## Next: every other smart TV

Samsung (Tizen), LG (webOS), Vizio, Roku and the rest cannot run Android
apps. Three ways reach them, in the order they are worth doing:

1. **Play on TV, by casting (DLNA / UPnP).** Nearly every smart TV, and many
   speakers, take music sent to them over the home network. Dannify on a
   computer or a phone finds them (SSDP), and sends the song: the TV plays it
   from a short-lived, unguessable address the app serves on the network for
   that song only. The player's devices button lists them, as Spotify's does.
   No TV app to install at all. The largest reach for the least.
2. **Google Cast**, for Chromecast and TVs with Chromecast built in (many
   Android TVs, Vizio, some Sony and Philips): the same "Play on TV",
   through the Cast SDK on the phone.
3. **TV apps of their own** for Samsung (Tizen .wgt) and LG (webOS .ipk):
   Dannify's interface as a TV web app, talking to a Dannify on the same
   network for its music. Each needs that maker's developer account and
   store review, and a Dannify running elsewhere in the house.

AirPlay (Apple TV, and Samsung and LG sets that take AirPlay 2) can come
with 1, from a Mac or an iPhone later.
