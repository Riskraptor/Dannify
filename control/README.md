# Dannify control

The owner's site. One person signs in and controls every installed copy of
Dannify: pause it (now or at a time, for a while or until resumed, with a
welcome back), switch parts off (for every copy, a steady share of them, or a
few devices), show a notice (with a link), require a version, send an
emergency fix, set the offline lease and the listening rooms' limits, plan
changes for later, look back at every change and restore any of them. It
also shows what every copy is under right now, the apps on the hub's line
live (by platform and version, and how many confirmed the newest file), what
the live host serves, the releases and their downloads, and the owner's own
account: password, phrase, username, authenticator, recovery codes, sessions,
sign-ins and a lock. And it reviews the lyrics people send, and manages the
Render services.

Nothing is installed on the copies for this: they already read it
(`Backend/dannify/live.py` and `control.py` in the app).

## How it reaches every copy

Copies read two signed files:

| File | Signed with | Says |
| --- | --- | --- |
| the base file (`live.json`) | the release key (`packaging/live_details.py`, never this site) | everything, including where updates and rooms come from |
| the control file | the control key (this site) | only `pause`, `off`, `notice`, `required`, `emergency`, `lease`, `welcome`, `limits`, `signed_at` |

Each comes with a `.dsig`: the Ed25519 signature, as hex, over
`dannify-release-v1\n<kind>\n<version>\n<sha256 of the exact file bytes>`
(kind `live-control` for this site's file). Of the two files, the one with
the higher `version` decides those fields.

Where copies read them:

- **The live host** (`LIVE_SITE`, the Render static site `dannify-live`),
  first, from 4.18: `/live.json`, `/control/live.json` (each with `.dsig`),
  and `/v.json` (`{"base": N, "control": M, "support": S}`, unsigned: it only
  says when to look). Copies from 4.18 look at `v.json` every 30 seconds
  while on screen and every 2 minutes otherwise.
- **The public repository** (`config/live.json` on `main`, and on the
  `control` branch): where copies before 4.18 read, through GitHub's
  five-minute cache, every quarter of an hour.

Every time this site publishes, it:

1. reads every place both files are served (the live host and GitHub, at
   once) and works out what every copy is under now: of each file, the
   highest version believed;
2. applies the one change asked for, and **restates everything else still in
   force** (something that has ended by itself is left out and shown as such);
3. gives the file a version above every version seen anywhere (believed or
   not), and `signed_at` the time;
4. shows the change in plain words, a preview of what people see, and the
   exact JSON with its SHA-256, and waits for a new one-time code (or a
   recovery code);
5. checks the live host's `v.json` once more, and (with the mirror on) the
   public repository through git: if anything newer appeared, nothing is
   published;
6. **public mirror** (`PUBLIC_MIRROR=1`): commits the file and its signature
   to the public repository's `control` branch over SSH with the deploy key;
7. serves the new file at its **feed**, `/feed/control/live.json` (and
   `.dsig`), then calls the live host's **deploy hook**; the host's build
   takes the newest of the file committed with it, the one it serves and
   this feed, and writes `v.json`;
8. watches `v.json` (every 5 seconds, for at most 3 minutes) until the host
   serves the new version, and shows each step as it happens: signed, on the
   mirror, sent to the live host, live on the host, then copies from 4.18
   within about 30 seconds and older ones within about 20 minutes;
9. keeps the file in the state repository's history.

With neither the mirror nor a deploy hook, publishing refuses and says why:
a change would reach no copy.

**A cold start never goes backwards.** Before it serves the feed or
publishes, the site learns the newest control file signed with its own key
from the live host, the public `control` branch and the state repository's
history, and takes the highest. Until one of them has answered, the feed
answers 503 (the host's build tries again).

What the control key cannot do, by design: move where updates, the files or
listening rooms come from. Only the release key can. A control key that
leaked could stop copies, never send them anything; the base file can then
name a new one (`control_keys`) with no app update.

## Times

A pause, a part switched off, a notice and the welcome back can start later
(`"from"`, Unix seconds) and end by themselves (`"until"`). Times are typed
and shown in the owner's time zone (Settings; Africa/Nairobi unless
`DISPLAY_TZ` says otherwise), with UTC beside them, and every countdown ticks.

- **Copies before 4.18 ignore `from`** and act at once. So when something is
  set for later, the site asks what older copies should do, and says it
  plainly:
  - *Only copies from 4.18* (the default): the entry's `versions` start at
    `4.18.0` (raised if the owner's own range started lower), so older copies
    are left out of it entirely;
  - *Every copy*: older copies act on it as soon as they get it;
  - *Plan it*: nothing is published now. It waits in **Plans & timeline**,
    the overview says when it is due, a calendar file (`.ics`) reminds the
    owner, and the owner publishes it then, with a fresh code.
- **No copy waits for a notice's `from` yet** (`live.status` in the app does
  not read it), so a notice for later is best planned; the site says so.
- **This site cannot publish by itself at a time.** On Render's free plan it
  sleeps after 15 minutes unused, so a timer on the server is not reliable;
  and every publish needs a fresh code anyway. A plan waits for the owner.

## Some copies only

A pause or a part switched off can be for some copies only, besides
platforms and versions (both obeyed from 5.0, `control._applies` in the app):

- **A share of copies** (`percent`, 1 to 99; presets 1, 5, 10, 25, 50 and a
  slider): each copy works out for itself whether it is in it, from a hash of
  its random install id and the entry's key (the part's name; for a pause,
  its name). So it is the same copies at every look, and raising the share
  keeps them and adds more. A new pause has a new name, so a new share; the
  pause's own changes (its end, longer) keep it.
- **Only these devices** (`devices`): install ids, 32 hex characters, made at
  random per install (`hub.install_id`), never personal. At most 200 per
  entry; they are written in lower case, once each.

A share or devices, not both. Copies before 5.0 have no install id and would
act for everyone, so an entry with either is kept to versions from 5.0.0
(`versions.from` raised; refused when its `to` is older). A welcome back
after such a pause goes to the same copies: it takes the pause's platforms,
versions and devices, and, for a share, the pause's name as its own.

## Limits

`limits` (copies from 5.0, and the hub, which reads them from the file
pushed to it; `control.DEFAULT_LIMITS` in the app). Only what differs from
the built-in value is written; a limit this site does not know is restated.

| Limit | Built in | Bounds here |
| --- | --- | --- |
| `edit_window`: seconds a chat message can be edited or unsent | 60 | 10 s to 1 h |
| `idle_remind`: seconds of paused music before a room is reminded | 600 | 1 min to 6 h |
| `idle_end`: seconds before the room's music session ends (after the reminder) | 1800 | 5 min to 7 days |
| `image_max`: bytes of a picture sent to a room | 1,500,000 | 100 KB to 10 MB |
| `file_max`: bytes of a document sent to a room | 8,000,000 | 100 KB to 50 MB |

## Live: the apps on the line

The overview asks the hub (`GET /stats` with the stats token): apps online
now, by platform and by version, rooms, and people in rooms; and of the
newest control file, "Confirmed by N of M apps online": N is the apps that
said they applied that version or a newer one, M the apps online now (an
app that applied it and closed still counts, so N can pass M for a while).
The cards are asked again every 20 to 30 seconds while on screen. After a
publish, the steps and the result page follow the count every few seconds
for up to ten minutes, until every app online has it. Copies before 5.0 do
not report, and a hub from before 5.0 gives no counts: the site says so.

## Lyrics people send

The hub posts each submission to `POST /api/lyrics`, with `Authorization:
Bearer <ROOMS_STATS_TOKEN>` and `Content-Type: application/json`:

```
{"video_id": "dQw4w9WgXcQ",         YouTube's id, 11 of A-Z a-z 0-9 _ -
 "title": "Song", "artist": "Who",  1-200 and 0-200 characters
 "lines": [{"t": 12.5, "text": "..."}],
                                    1-400 lines; t in seconds, 0 to 6 h,
                                    never going back when synced (may be
                                    left out or null when not); text 0-300
 "synced": true,
 "from_app": "<install id>",        32 hex characters
 "submitted_at": 1800000000}        Unix seconds, the last 30 days
```

Nothing else is taken (an unknown field is refused). Answers: 202 `{"ok":
true, "id": "<12 hex>"}`; 400 `{"ok": false, "error": "<field>", "why":
"..."}`; 401 wrong token; 413 over 128 KiB; 415 not JSON; 429 more than 30 a
minute from one address, or more than 120 a minute with the token (requests
without it never count against that); 503 `{"error": "state"}` without the
state repository (or before the lyrics are read), `{"error": "full"}` when
there is no room. One app has at most one submission waiting per song (a new
one replaces it) and ten in all; 150 wait at most; 200 are taken in a day at
most (the hub sends one a minute from each app at most).

Submissions are taken into memory and saved together: a minute after the
first of a burst, then at most every ten minutes; at once with any decision
the owner makes; and as the site stops. The lyrics have a lock of their own,
never the account's, so a sign-in never waits on them. When approving or
taking back, `approved.json` is written first: if that fails, nothing
changed; if only the waiting list then fails, the page says so, and it is
saved with the next save.

**Lyrics** lists them (waiting, approved, rejected). Approving, rejecting or
taking back needs a fresh code (tick several to do them with one) and is in
the activity. Approved lyrics are kept in `approved.json` (one per
`video_id`, the newest approval wins), as submitted plus `id`,
`received_at`, `approved_at`, with a `version` that goes up with every
approval or taking back. A rejected one keeps only its title, not its lines.

**To the apps.** `GET /feed/lyrics.json` (and `.dsig`), public like the
control feed (rate-limited, 503 until the state repository is read, 404 with
none or before anything is approved):

```
{"version": 3, "signed_at": 1800000000,
 "lyrics": {"dQw4w9WgXcQ": {"title": "...", "artist": "...", "synced": true,
                            "lines": [{"t": 12.5, "text": "..."}], "approved_at": 1800000000}}}
```

Compact JSON, UTF-8, a newline at the end; the newest approvals first, at
most 2,000 songs and 4,000,000 bytes (the oldest left out); nothing about who
sent them. `signed_at` is when it last changed, so a version is always the
same bytes. The `.dsig` is the control key's Ed25519 signature, as hex and a
newline, over `dannify-release-v1\nlyrics\n<version>\n<sha256 hex of the exact
bytes>`: the control file's statement with the kind `lyrics`, so neither can
pass for the other. Apps check it with `live.CONTROL_KEYS` (or the release
file's `control_keys`). After each approval or taking back the site calls
`LIVE_DEPLOY_HOOK` (at most once a minute; one owed is sent at the end of
the minute), and the live host's build serves the newest of this feed and
what it serves now as `lyrics.json`, with `"lyrics": <version>` in `v.json`.

The approved lyrics are kept in one sealed state file of at most about
1.4 MB, which holds a few hundred songs (300 at most): the feed's caps are
above that, for when they are kept in more than one file.

## Render services

With `RENDER_API_KEY` set, **Services** lists every service the key sees
(Render's REST API, `https://api.render.com/v1`): name, type, region, plan,
suspended or not, and the last deploy with its status. Dannify's (by name)
are marked and listed first; others (Danstore) are shown too. Suspend,
resume and deploy again are each for one service picked on its own review
page, need a fresh code, and are written to the activity. The service is
looked up in a list asked of Render just then, so nothing outside the
workspace is acted on. This site cannot suspend itself (nothing here could
resume it): it knows itself by `RENDER_SERVICE_ID`, which Render sets on every
service, and also by its address and its name. The key is sent only to
api.render.com, never on a redirect (a redirect is an answer, not followed),
and never shown or logged. Without it, the page says how to add it.

## The owner's account, kept between restarts

Render's free plan keeps no disk; the `OWNER_*` environment variables are
only the starting state. With `STATE_KEY` and `STATE_DEPLOY_KEY` set, the
site keeps, in the private repository `STATE_REPO` (branch `STATE_BRANCH`),
six files, each sealed with AES-256-GCM under `STATE_KEY`:

- `owner.json`: the username, the password's and the phrase's scrypt hashes,
  the one-time-code secret, the recovery codes' scrypt hashes (each marked
  when used), the site lock, and when each was last changed;
- `activity.json`: every sign-in (time, address, browser, result) and every
  change (what, when, from where). Never anything typed;
- `plans.json`: the changes planned for later;
- `history.json`: every control file this site published;
- `lyrics.json` and `approved.json`: lyrics people sent, waiting or
  rejected, and the ones approved.

Each file is a small envelope (`format`, `v`, `name`, `rev`, `saved_at`,
`nonce`, `sealed`); `format`, `v`, `name` and `rev` are bound into the
encryption, so a file cannot be edited, renamed or given another revision
without the key. Every save goes on top of the revision it read (git refuses
a push that is not), and within a process an older revision is never taken
after a newer one. The repository's visibility is checked on GitHub's API
when the site starts: a public one is refused.

- An account change is **saved first and used only once saved**. When the
  repository cannot be written, the change is refused: it is never kept only
  in memory, since a restart would silently undo it.
- Once `owner.json` exists, it is what counts: changing `OWNER_PASS_HASH` on
  Render does nothing any more. To start again from the environment, delete
  `owner.json` from the state repository.
- Without `STATE_KEY` and `STATE_DEPLOY_KEY`, the account pages show
  everything, change nothing, and name the one step that turns changes on.
- When the state repository is set but cannot be read (or a file there does
  not open with `STATE_KEY`), **signing in waits** and says so, tried again
  every 20 seconds: falling back to the environment's older password would
  undo a change made because it leaked. The release key and
  `packaging/live_details.py` still work meanwhile.
- A used recovery code is marked at once in the process and saved in the
  state repository straight after; if that save fails and the site restarts
  before it is retried, that one code would work once more.

## Security

- **Signing in, two steps.** Username, password and security phrase; then a
  6-digit code from an authenticator app (TOTP, RFC 6238: SHA-1, 30 seconds,
  one step either side), or one of the ten recovery codes. A code works once:
  no code from the same or an earlier time step is taken again, and after a
  restart none from before it.
- **Secrets as hashes.** The password, the phrase and every recovery code
  are kept only as scrypt hashes (n=2^15, r=8, p=1, 16-byte random salt),
  compared in constant time. All three parts of the first step are always
  checked, and a wrong answer never says which part was wrong.
- **Wrong tries.** Per address: 5 in 15 minutes and that address waits 15
  minutes, then 30, 60 ... (up to a day). For everyone: 20 in an hour, from
  anywhere, and nobody can sign in for an hour. Three wrong codes end a
  sign-in, or a signed-in session (also when confirming a change). Every try
  is recorded with the address and the browser, never with what was typed.
- **Fresh code for every change.** Every publish, and every account change
  (password, phrase, username, authenticator, recovery codes, the lock),
  needs a new one-time code or an unused recovery code. A password change
  also needs the current password.
- **A new authenticator** is a new secret shown as a QR code drawn by this
  site (`qr.py`, SVG) and as text; the old one keeps working until a code
  from the new one proves it is in the app.
- **Sessions.** The cookie `__Host-dn` (Secure, HttpOnly, SameSite=Strict,
  Path=/) holds 32 random bytes; the session is on the server, kept by the
  SHA-256 of that id. A new id after each sign-in step. A session ends after
  15 minutes without a request, 8 hours in all, at sign-out, or when ended
  from another. At most five at a time; the owner sees them all (browser,
  address, since when) and can sign any out; a new sign-in is told to the
  others. A new password, phrase, username or authenticator signs out every
  other session and gives this one a new id.
- **The lock.** "Lock signing in" refuses every sign-in until it is lifted
  (or until a time). Sessions already open keep working. It shows a lock
  code: with `UNLOCK_SITE` set to it, the lock is lifted when the site
  starts (then remove the variable).
- **Forms.** Every POST needs the session's CSRF token and must come from
  this site: its `Origin`, or (because `Referrer-Policy: no-referrer` makes a
  browser send `Origin: null`) the browser's own `Sec-Fetch-Site:
  same-origin`, which no page can set.
- **Headers on every answer.** `Content-Security-Policy: default-src 'none';
  script-src 'self'; style-src 'self'; ...; frame-ancestors 'none';
  require-trusted-types-for 'script'; trusted-types dn`, HSTS,
  `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
  `Permissions-Policy`, `X-Content-Type-Options: nosniff`, `Cache-Control:
  no-store` (the stylesheet and script, named by their hash, are cached for
  good), COOP and CORP, `X-Robots-Tag: noindex`. With `SITE_URL` set,
  requests for any other host are refused.
- **The page's script** is this site's own (`static/app.js`), loaded with
  Subresource Integrity, with no `eval` and nothing from elsewhere. HTML is
  only put in from this site's own answers, through the one Trusted Types
  policy allowed. No inline script, no inline style. Every page works
  without the script, in a plainer way (the menu and the tabs are CSS; a guided flow shows all its steps).
- **Public paths.** Besides signing in, only the feed is served without
  signing in (the exact signed bytes, `no-store`), rate-limited per address;
  and `POST /api/lyrics` takes the hub's submissions with the shared token
  (rate-limited before the token is checked; it only adds to the queue).
- **Every action, a fresh code.** Publishing, account changes, a Render
  service suspended, resumed or deployed again, and lyrics approved,
  rejected or taken back.
- **Secrets stay in.** The site does not start if a secret is missing or
  malformed, and the error names only the variable. Once read, the secrets
  are taken out of the process environment. git and ssh run with a minimal
  environment of their own; each deploy key is written once to a file only
  the process can read (0600 in a 0700 folder) and removed at exit; GitHub's
  SSH host key is pinned. The deploy hook's address is never logged or
  shown. Settings and hashes never print their values.
- **Only the control branch.** The site refuses `CONTROL_BRANCH=main`, and
  commits nothing to the public repository but the control file and its
  `.dsig`; `STATE_REPO` may not be the public repository.

What it does not protect against: someone who has the password, the phrase
and the authenticator (or a recovery code). A crowd of wrong tries can keep
the owner out for an hour; in that hour the release key and
`packaging/live_details.py` still work.

## Environment

Secrets (required; the site will not start without them):

| Variable | What |
| --- | --- |
| `OWNER_USER` | The username to start with (1 to 64 characters). |
| `OWNER_PASS_HASH` | The starting password's scrypt hash, from `make_owner.py`. |
| `OWNER_PHRASE_HASH` | The starting security phrase's scrypt hash, from `make_owner.py`. |
| `OWNER_TOTP_SECRET` | The starting one-time-code secret (base32, at least 128 bits), from `make_owner.py --totp`. |
| `CONTROL_SIGNING_KEY` | The control key's private half: 32 bytes as 64 hex characters. |
| `DEPLOY_KEY` | The public repository's deploy key (an unencrypted OpenSSH key; real newlines, or `\n`). Required while `PUBLIC_MIRROR=1`. |
| `ROOMS_STATS_TOKEN` | Shared with the rooms relay, for its counts. At least 32 characters. |

Secrets that may be left out (the site then says what it cannot do):

| Variable | What |
| --- | --- |
| `LIVE_DEPLOY_HOOK` | The live host's Render deploy hook, `https://api.render.com/deploy/srv-...?key=...`. Never shown or logged. Without it, the live host takes a new file only at its next build. |
| `STATE_KEY` | 32 random bytes as 64 hex characters: seals the owner's state. From `make_owner.py --state`. Keep a copy safe: without it the saved account cannot be opened. |
| `STATE_DEPLOY_KEY` | The state repository's deploy key (its own, not `DEPLOY_KEY`), from `make_owner.py --state`. |
| `UNLOCK_SITE` | The lock code the site showed when signing in was locked: lifts that lock at start. Remove it afterwards. |
| `RENDER_API_KEY` | A Render API key (Account settings, API keys): turns on the Services page. Never shown or logged; sent only to api.render.com. |

Settings (optional):

| Variable | Default | What |
| --- | --- | --- |
| `LIVE_SITE` | `https://dannify-live.onrender.com` | The live host copies from 4.18 read first. |
| `PUBLIC_MIRROR` | `1` | `1`: also commit to the public repository's control branch, which copies before 4.18 read. `0` when they have all updated. |
| `STATE_REPO` | `Riskraptor/dannify-owner-state` | The private repository the owner's state is kept in. |
| `STATE_BRANCH` | `main` | Its branch. |
| `DISPLAY_TZ` | `Africa/Nairobi` | The time zone times are shown and read in, until the owner picks one in Settings. |
| `PUBLIC_REPO` | `Riskraptor/Dannify` | Where the public files are. |
| `CONTROL_BRANCH` | `control` | The public mirror's branch. Never `main`. |
| `ROOMS_URL` | `https://dannify-rooms.onrender.com` | The rooms relay. |
| `SITE_URL` | (none) | This site's own address, like `https://dannify-control.onrender.com`. Set it: only that host is then served, and forms must come from exactly that origin. |
| `RENDER_SERVICE_ID` | (set by Render) | This service's own id: the one service the Services page never suspends. Not a secret; one that is not a service id is ignored. |
| `FORWARDED_HOPS` | `1` | `0` reads no `X-Forwarded-For`; otherwise the client is the right-most address in it that is not Cloudflare's or a private one (Render's own proxies). |
| `COMMIT_NAME`, `COMMIT_EMAIL` | `Riskraptor`, `262344856+Riskraptor@users.noreply.github.com` | Who the commits are by. |

## Setting it up

1. **Your secrets.** On your own machine, from the repository root:

   ```
   python -m control.make_owner --totp --stats-token --state --user Riskraptor
   ```

   It asks for the password and the phrase (each twice, never shown) and
   prints `OWNER_PASS_HASH`, `OWNER_PHRASE_HASH`, `OWNER_TOTP_SECRET` (with its
   `otpauth://` address: add it to your authenticator app),
   `ROOMS_STATS_TOKEN`, `STATE_KEY` and `STATE_DEPLOY_KEY` (with the deploy
   key's public half). Nothing is written to disk unless you give `--out
   FILE`. Close the window when the values are in Render.

2. **The state repository.** Make `STATE_REPO` (private, empty is fine). Add
   the public half printed for `STATE_DEPLOY_KEY` under Settings, Deploy
   keys, with **Allow write access**.

3. **The public repository's deploy key** (while the mirror is on):
   `ssh-keygen -t ed25519 -N "" -C dannify-control -f dannify-control-deploy`;
   add the `.pub` to Riskraptor/Dannify (Deploy keys, write access), put the
   private half in `DEPLOY_KEY`, then delete both files. Keep `main`
   protected, and consider a ruleset on `control` that blocks deleting it
   and force pushes.

4. **The live host's deploy hook.** On Render, the `dannify-live` static
   site, Settings, Deploy Hook: copy it into `LIVE_DEPLOY_HOOK`.

5. **The control key.** `CONTROL_SIGNING_KEY` is the private half of the key
   built into copies from 5.0 (`3d0f4ce4…753f`; the release file's
   `control_keys` names it for older copies, since `ce769ed2…88bc` leaked),
   kept with the release key, never in a repository.

6. **Render.** A web service from this repository (branch `main`, root
   directory empty):

   - Runtime: Python, with `PYTHON_VERSION` set to `3.12.15`
   - Build command: `pip install -r control/requirements.txt`
   - Start command:
     `uvicorn control.app:app --host 0.0.0.0 --port $PORT --workers 1 --no-server-header --no-proxy-headers --limit-concurrency 64`
   - Health check path: `/healthz`
   - One instance, one worker: sessions, the counts of wrong tries and the
     publish in flight live in the process.

   On the free plan the site sleeps after 15 minutes unused and wakes in
   about a minute on the next visit (or when the live host's build asks the
   feed); sessions end with it. After a wake, wait for a new code if the
   first is refused.

7. **The relay's counts.** Set the same `ROOMS_STATS_TOKEN` on the
   `dannify-rooms` service.

## The pages

Calm and step by step, in Dannify's own colours (its charcoal neutrals and
its green), light or dark as the device says (or as picked in Settings). A
menu down the left on a computer; on a phone, tabs along the bottom (Home,
Pause, Lyrics, History, More) and the whole menu as a sheet from "More".
Each page puts what is so now first, in plain words; then what can be done.
Help is folded away at the end of each page ("Good to know"), and what only
a developer needs under "Technical details".

Every change is a short **guided flow**, one decision per step (for a pause:
what people will see, when, which apps), with a numbered stepper; Back and
Next move between steps, each step checked before the next. Without the
script every step shows one under the other, and the last button sends the
same one form, so nothing about what is posted changed. Then **Check &
confirm** (what will change, in words, with a preview of what people see,
what stays, and the exact file folded away; the button is red when the
change stops something), a fresh code, and **Done**: what changed, in words,
and whether the apps have it yet.

The menu's names: Home (the overview), Pause apps, Switch parts off,
Announcements (notices), Updates, Lyrics, Plans & timeline, History, Room
limits, Offline time (the lease), Servers (Render's services), Security (the
account) and Settings. What each holds:

- **Home** (the overview): first the state in one line (every copy running,
  paused or set to pause) and four cards: apps online now (kept fresh),
  the newest version and the one most apps run, what is paused now, lyrics
  waiting; then "What would you like to do?". Below, every copy running, paused or set to pause, with live
  countdowns; everything in force (limits too); what the live host serves
  (`v.json`) and since when, the public mirror on or off, and the last
  publish's progress; the apps on the hub's line now, by platform and by
  version, with rooms and people in them; how many apps online confirmed the
  newest control file, as a ring; the next seven days as a timeline; the
  latest release with its downloads per platform and a chart of downloads
  per release; where each file was read and which decides; security at a
  glance; the last changes; quick actions; plans that are due.
- **Pause & resume**: words in six languages with ready-made ones; start now
  or at a time; end when undone, after a length (15 min to a week, or any) or
  at a time; platforms, versions, a share of copies or devices; a preview of
  the pause screen. While paused: resume with a welcome back (six languages,
  shown for 1, 3 or 7 days, with its own preview), change when it ends, make
  it longer.
- **Parts**: each part, what switching it off does, its state and times;
  switch one or several off with words, times and scope (a share or devices
  too); switch on.
- **Notices** (announcements): words in six languages, an https link with
  its words in six languages, start and end, a preview.
- **Updates**: the required version (platforms, notes) and the emergency fix,
  picked from the real releases; warnings when a version has no release, is a
  pre-release, or has no file for a platform; every release's downloads per
  platform.
- **Lease**: days, fresh files only, and when to sign again before every copy
  stops.
- **Limits**: the listening rooms' limits, each built in, ready-made or
  typed (seconds, minutes, hours; KB, MB) within bounds.
- **Lyrics**: what people sent, to approve or reject (see above).
- **Servers**: the Render services (see above).
- **Plans & timeline**: a timeline (24 hours, 7 days, 30 days) of everything
  set for a time; what starts and ends next; plans, with publish, calendar
  file and remove.
- **History**: every control file published, what each changed in plain
  words, the file's lines that changed, and **Restore this state** (signed
  now as the next version, after the usual review).
- **Security** (the account): overview, password and phrase and username,
  two-factor (new authenticator with a QR code), recovery codes, sessions and
  every sign-in, the lock, and the activity log.
- **Settings**: time zone, light or dark (as the device says, or either), motion (as the device says, full, or calm), and
  how the site is set up (never a secret).

## Tests

No network and no push: GitHub, the live host and the relay are answered from
memory, git runs against repositories in a temporary folder, and the state
repository is a dict.

```
pip install -r control/requirements-test.txt
python -m pytest control
python -m pytest rooms/test_server.py
```

## Files

- `app.py`: what uvicorn runs; reads and checks the settings.
- `config.py`: the environment, checked.
- `security.py`: hashes, one-time codes, recovery codes, limits on tries,
  sessions.
- `account.py`: the owner's account and records; `statestore.py`: kept
  sealed in the private repository.
- `livefile.py`: the file, its signature, and what copies make of it.
- `changes.py`: each form, turned into the next state (and its times).
- `describe.py`: the state in plain words; `timefmt.py`: times in the
  owner's zone and UTC; `words.py`: ready-made words in six languages.
- `sources.py`: what is read from the live host, GitHub and the relay.
- `delivery.py`: the feed, the deploy hook, watching `v.json`.
- `render.py`: Render's API for the Services page; `lyrics.py`: the lyrics
  people send, checked and kept.
- `publisher.py`: the public mirror; `gitops.py`: git over SSH, hardened.
- `web.py`, `pages.py`, `ui.py`, `charts.py`, `qr.py`, `static/`: the site.
- `make_owner.py`: the owner's secrets.
