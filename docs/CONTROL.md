# Owner control

Every copy of Dannify (Windows, macOS, Linux, Android phones and TVs) reads one small file from the repository, `config/live.json`, signed with the release key. Whoever holds that key can pause every copy, switch parts of it off, and move where updates come from. Nobody else can, the people using Dannify included.

This page is the owner's guide: what each switch does, how to use it, how fast it arrives, and what it cannot do.

## The switches

| Switch | What happens in every copy | Undo |
| --- | --- | --- |
| `--pause ID --pause-text "…"` | Everything stops. Nothing plays, downloads stop where they are (kept on the list as "Stopped for now"), and the window shows only your words with a **Check again** button. The app's own server refuses every request except the few the screen needs and updating. | `--resume` |
| `--pause …` with `--emergency VERSION --from VERSION --note "…"` | The same, and the paused screen offers the fix build. Installing it is the way back: send the fix, then `--resume` once it is out. | `--resume`, `--no-emergency` |
| `--off downloads,lyrics_publish --off-text "…"` | Those parts stop; the rest works. Reaching for one says "Downloading is switched off for now." with your words. Running downloads stop as for a pause. | `--on downloads` or `--on all` |
| `--repo Owner/Name --page https://…` | Updates come from that repository from now on, and people are sent to that page to update by hand. The phone's twice-a-day check follows it too. | `--no-repo` |
| `--source https://…` | One more address the control file is fetched from (up to 5), for networks that cannot reach GitHub. | `--no-sources` |
| `--room-server wss://…` | Listening rooms go through that relay (`rooms/server.py`) instead of the one built in. | `--no-room-servers` |
| `--lease 30` | A copy that has not fetched the control file for 30 days stops (as for a pause, with "Connect to the internet once") until it connects. | `--no-lease` |
| `--require VERSION` | Copies older than VERSION show only "update to keep using Dannify". | `--no-require` |
| `--notice ID --notice-text "…"` | One line everyone sees once. | `--no-notice` |

`--clients FILE` is in a table of its own below: the ways Dannify asks for a song.

Parts that `--off` can name: `streaming` (songs from the internet; saved music still plays), `downloads`, `browse` (search, Home, artists, albums), `lyrics`, `lyrics_search`, `lyrics_publish`, `account` (YouTube Music sign-in and everything done with it; signing out always works), `links` (shared Spotify and YouTube links), `share`, `reports`, `listenbrainz`, `updates`, `rooms` (listening together; the relay itself is yours to stop too, below), `recognize` (Name that song), `lyrics_more` (all the extra lyrics sources at once), `lyrics_lrcred`, `lyrics_kugou`, `lyrics_qq` (one of them).

**The extra lyrics sources** (`Backend/dannify/lyrics_more.py`) are lrc.red, which re-hosts Apple Music's lyrics, KuGou and QQ Music. None of them is an offered service either: no agreement, no documentation, and any of them can change, block or object at any time. Each is on by default and has a switch of its own in every copy's Settings. If one breaks, gives wrong lyrics, or you are asked to stop, sign `--off lyrics_kugou` (or `lyrics_more` for all three): every copy leaves it out of the very next lookup, no release needed, and its switch in Settings says "Off for now". Nothing is refused and nothing looks broken: the lyrics simply come from LRCLIB and YouTube Music, as they did before the extra sources existed, and songs already looked up are looked up again without it. `--on lyrics_kugou` gives it back.

**Name that song** asks Shazam's own lookup, the one its Android app uses (`Backend/dannify/recognize.py`). That lookup is not an offered service: there is no agreement or documentation behind it, and Apple can change or block it at any time. If it breaks, or you are asked to stop, sign `--off recognize`: every copy that has the feature hides the button and its server refuses the part at once, no release needed. Until then, a broken lookup only makes the sheet say, calmly, that naming songs is not working right now. Only a fingerprint of the sound is sent (`Backend/dannify/fingerprint.py`, Dannify's own code, written from the format's public description); the recording never leaves the device, and nothing identifies the person.

A pause and every switch can be narrowed:

- `--hours 6` ends it by itself after six hours.
- `--only-platforms android` (or `windows`, `macos`, `linux`, comma-separated).
- `--only-versions 4.16.0-4.16.2` (both ends included; leave one side empty for "and older" or "and newer": `-4.16.2`, `4.16.0-`).

## When songs stop playing everywhere

Each copy asks for a song in the order `clients` gives (the identities in `Backend/dannify/clients.json`), and looks after itself: one that stops working is passed over from the next song on, left alone for ten minutes and then up to six hours, and asked again later behind a song that is already playing. Nobody hears any of that, and it needs nothing from you.

You only need this if every one of them stops working at once, or to give copies that have not updated a better list. It takes the release key (the owner's site cannot do it), and needs no update.

Test which identities work today, on the network that matters, then:

```powershell
Backend\.venv\Scripts\python packaging\live_details.py --clients packaging\clients-refresh.json
```

`packaging/clients-refresh.json` is the list as measured in November 2026: both VISIONOS identities first. Edit it, keeping this shape:

- Each identity needs `clientName`, `clientVersion`, `clientId` and `userAgent`. From the next release, one without all four is not taken; copies already out would fail every song they asked with it, so always give all four.
- `_order` is who is asked first. A new order is followed from the top, and an identity whose version changed starts with a clean sheet.
- `_chains` is what the slow way tries when none of them will play a song (each a list of the extractor's own client names). Copies from before this field pass over it and keep the ones built in.

A file with a lower version than one already taken is refused, as with everything here. Copies take it within a minute or so of it going up (How fast it arrives, below).

## How to use it

You need the release key and this repository. In PowerShell, from the repository folder:

```powershell
if (Test-Path 'E:\App Signatures\release-signing.key') {
  $env:DANNIFY_RELEASE_KEY = (Get-Content -Raw 'E:\App Signatures\release-signing.key').Trim()
}
```

The key stays in that window only; close it when you are done. Start from what is on GitHub now, on a branch of its own (main takes changes only through a pull request):

```powershell
git fetch origin
git switch -c control/pause-1 origin/main
```

Then, for example, to pause everything:

```powershell
Backend\.venv\Scripts\python packaging\live_details.py --pause security-1 --pause-text "Dannify is paused while a problem is fixed. Back soon."
```

The tool raises the file's version by one, signs it, checks it exactly as the app checks it, and prints what every copy will be told. Nothing has gone out yet. To send it:

```powershell
git add config/live.json config/live.json.dsig
git commit -m "Pause Dannify while a problem is fixed"
git push -u origin HEAD
gh pr create --base main --fill
gh pr merge --merge --admin
```

Copies take it once it is merged into main. Changes under `config/` do not start a GitHub Actions run, on the pull request or on main. Then check what copies actually fetch:

```powershell
Backend\.venv\Scripts\python packaging\live_details.py --online
```

To end the pause, the same with `--resume`.

With no options, the tool shows what the file in this checkout says, and whether its signature is good.

## How fast it arrives

- **A copy that is open** looks at the file every 15 minutes, and again whenever its window comes back to the screen (a phone taken out of a pocket) and when someone presses **Check again**. GitHub caches the file for up to 5 minutes, so a change reaches open copies within about 20 minutes, usually sooner.
- **A copy that is closed** obeys from the moment it starts: it reads the file at start, and a pause it already knew of is in force before the first song plays.
- **A copy that is offline** keeps the last file it fetched, so a pause it has seen stays in force offline. One that has never seen the pause carries on until it connects, unless a lease is set (below).

An unchanged file costs a few bytes per look (the request carries the last answer's ETag and gets a 304), so frequent looks do not cost the people using Dannify anything worth counting.

## What a paused copy does

- **Desktop (Windows, macOS, Linux):** the window shows the paused screen over everything; music stops and cannot be started from the keyboard's media keys or the system's media controls (the server refuses the audio); downloads stop.
- **Android phones:** the same screen; the notification's and lock screen's play buttons do nothing (the app pauses itself the moment anything plays); the home-screen widget opens the app, which shows the screen.
- **Android TV:** the same screen, with **Check again** ready under the remote's select button.

Saved music is not deleted, settings are not touched, and nothing is lost: when the pause ends, the window starts again and everything is where it was.

## The listening rooms relay

Listening together goes through one small service, `rooms/server.py`, running as **dannify-rooms** on your Render workspace (free plan, Frankfurt, deployed from `main`): https://dannify-rooms.onrender.com. It passes on what the host plays and keeps the time; no sound and nothing personal goes through it, and nothing is stored.

- Free means it sleeps after 15 minutes with nobody in a room, and the first room after that waits up to a minute while it wakes (the app says so). Render's free plan has 750 hours a month for the whole workspace, shared with Danstore; a relay that sleeps when unused stays well inside that.
- To stop rooms at once for everyone: `--off rooms` here, or suspend the service in Render's dashboard.
- To move it (a paid plan that never sleeps, another host): deploy `rooms/` there and sign `--room-server wss://…/ws`.

## Who can and cannot change any of this

The file is believed only when:

1. its signature is the release key's (Ed25519, checked against the public key built into every copy), and
2. its version is not older than the newest version that copy has ever taken.

So:

- **Someone who edits the file** (on GitHub, on a mirror, on the network, or on their own disk) breaks the signature; it is ignored.
- **Someone who puts an older signed file back** (to undo a pause) is refused: every copy remembers the newest version it has taken, apart from the file itself (`live.seen.json`).
- **Someone who deletes the kept file** to get out of a pause stays paused: the pause is remembered with the version, and only a newer signed file ends it.
- **Someone who points their copy at another update repository** cannot: shipped copies take the repository only from the signed file (or the one built in), never from a setting or an environment variable.
- **A mirror or a moved repository that goes bad** cannot take control away: the original repository is always asked too, and the newest signed version wins. Signing `--no-repo` there takes a move back.
- **The window cannot be made to skip a pause**: the app's own server refuses the requests, whatever the window does.

### The limits, said plainly

- **This binds the copies you sign.** Dannify's source is public. Someone who builds their own copy from source can take any of this out of it. Signed builds obey; home-made ones are outside anyone's control. Anything that must never be got round (paid features, one day) has to be served by a server that checks (see Accounts and subscriptions).
- **A copy that never connects never hears.** That is what the lease is for. From 4.17 every copy has one built in: 30 days without fetching the file and it stops until it connects once (`--lease N` changes the days, `--no-lease` turns it off). A new copy gets 3 days for its first connection; a used one whose memory was deleted gets none. Staying offline, blocking the address, or deleting files is no way round a pause, a switch or a required update for longer than the lease.
- **Clocks.** How long it has been is not the device's clock alone: the time GitHub's server gave with the last answer, the latest time the clock ever showed, and the hours the app has run since (counted by a clock that only goes forward) all count, whichever is longest. A clock stopped or turned back gains nothing; one behind where it has been stops the copy with "Check the date and time" until it is put right. A clock set forward still ends an `--hours` pause early: for a pause that must hold, leave `--hours` out and resume by hand.
- **An old signed file put back** (by someone with their own certificate in the middle) could keep a copy counting as connected. `--lease-fresh` closes that: only a file signed within the lease counts, and you then sign it again at least that often (the owner's site does it for you).
- **Copies older than 4.16.0 do not know the pause.** They only read `required`. To reach them, sign `--require 4.16.0` (with the release out for every platform first): they update to a version that obeys.
- **The release key is the root of all of it.** It signs releases and this file. Keep it off any machine that is not yours, and keep a second copy somewhere safe and offline. If it is ever lost, signed copies can no longer be paused or updated; if it is ever leaked, someone else could do both. Either way, the way out is a new key, shipped in a release installed by hand (as happened once, in 4.7).

## Accounts and subscriptions, when they come

Nothing here is built yet; this is how they fit, so nobody can go past what their account allows.

1. **The truth lives on a server you run.** An account server signs short-lived entitlement tokens with a key of its own (an "entitlement key", separate from the release key): `{account, device, plan, features, issued, expires}`, valid for days, not months.
2. **The app checks them offline** against the entitlement key's public half, built into every copy. The live file (signed with the release key) can name a new entitlement key, so it can be rotated without an update, and only the release key can do that.
3. **Revoking is short expiry plus the live file.** A token not renewed lapses within days; for at once, the live file carries `accounts: {not_before: TIME, revoked: [...]}`, and every copy drops tokens issued before that time or listed there. Lock sign-ups or sign everyone out the same way.
4. **What is paid is served, not unlocked.** A client-side check stops honest people from going past their plan, and the signed builds obey it, but a home-made copy can skip any check. So whatever is worth paying for (catalogue access, cloud features, more devices) has to come from the server, which refuses a token that does not allow it. Then a patched copy gets nothing it was not given.
5. **Plans map to the same switches.** `off` already names the parts; a plan is a list of parts it allows, and the live file can change that list for everyone at once.
6. **No passwords in Dannify.** Sign-in through the browser (OAuth, or a one-time code by email), so the app never holds a password, as it already does for YouTube Music.

The live file keeps an `accounts` field reserved for this; copies today ignore it.

## Where it is in the code

- `Backend/dannify/live.py`: fetching, verifying, keeping and remembering the file; sources and timing.
- `Backend/dannify/control.py`: what the pause, switches, update move and lease mean for this copy; what the server refuses.
- `Backend/dannify/gateway.py`: where every request is checked.
- `frontend/src/model/control.js`, `frontend/src/components/shell/PausedScreen.vue`: what the window shows.
- `android/app/src/main/java/app/dannify/UpdateCheck.kt`: the phone's background update check, following a moved repository.
- `packaging/live_details.py`: the owner's tool.
- Tests: `Backend/tests/test_control.py`, `Backend/tests/test_live.py`, `frontend/src/__tests__/control.test.js`.
