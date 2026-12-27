# Your Devices (device control like Spotify Connect) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Also superpowers:test-driven-development for every change and superpowers:verification-before-completion before anything is called done.

**Goal:** see your devices, choose where music plays, control it remotely and move playback between copies of Dannify on Windows, macOS, Linux and Android: no accounts, nothing kept on the server.

**Architecture:** One person's devices form a "household" sharing a random key, given by pairing (QR or a 16-letter code). Each copy's existing live line (`Backend/dannify/hub.py`) joins its household's route on the relay. The backend seals and opens every message, so the relay routes bytes it can neither read nor forge. The window's player is driven with the room engine's pieces:

- the transport hook (`roomTakes`);
- the track shapes (`roomTrack`, `songOf`, `heardTrack`);
- the position maths (`targetOf`).

**Tech Stack:**

- Python 3.12 standard library (`hmac`, `hashlib` BLAKE2b/PBKDF2, `secrets`).
- `websockets` on the relay.
- Vue 3 + Vitest.
- Kotlin (Media3) on Android.

**Spec:**

- The owner's request of 2026-10-28 ("evaluate feasibility first… then build: see devices, choose where music plays, control remotely, move playback").
- `docs/superpowers/plans/2026-10-28-dannify-5.0-roadmap.md` (WS2/WS3, decisions 5–6).
- `docs/research/2026-10-28-research-brief.md` §2, §4a, §6.

## Global Constraints
- Nothing an installed user depends on breaks: every released version keeps finding updates, switches and rooms until it updates.
- No secrets in code, repos or apps. The household key is made on the person's device and never shipped or sent to a server.
- Render stays on the free plan (750 instance hours, 5 GB outbound a month per workspace); the relay sleeps.
- No new Python dependency (a crypto wheel adds ~10 MB to every update): standard library only.
- Relay changes land in `D:\Projects\dannify-rooms\rooms\server.py` and are copied byte for byte to `D:\Projects\Dannify\rooms\server.py` (and `test_server.py`). The relay writes nothing to disk.
- Wording is calm and plain and always says "Dannify". Six languages (en, fr, es, pt, de, sw).
- Commits under the owner's identity only (Riskraptor), with no AI attribution.

## Review Focus
1. **A command sent while a line is down must never run later.** `hub.say_now` never queues, and a command older than 60 s is refused (Tasks 2, 3).
2. **A moved queue with songs the target cannot play** (no YouTube id, a local file only): the source keeps playing, and the target looks the song up by name or says why (Task 6).
3. **A device in a listening room**, as target or as controller: moves are refused with a calm reason, and play/pause go through the room's own rules (Tasks 6, 7).
4. **Volume drags and fast presses must not trip the relay's 60-messages-per-10 s close (4008)**, which would also drop switch pushes. The client limits itself to 3 frames/s; the relay refuses above 4 frames/s without closing (Tasks 1, 7).
5. **The relay restarts during a move:** there must never be two devices playing. A move carries a deadline `by`; a target that cannot start by then does not start (Tasks 6, 7).

---

## 1. Feasibility

**Verdict: feasible on all four platforms, on what 5.0 has.** Every copy keeps a live line to the relay. Rooms already carry "which song, where, playing" between devices and drive the player through `roomTakes`. Device control is the same traffic between one person's devices, plus a key.

| Limit | Honest picture | What we do |
|---|---|---|
| Relay sleeps | It sleeps after ~15 min with no inbound traffic. It pings every app every 60 s and the answers count, so it is awake whenever any Dannify anywhere runs. A cold wake takes up to ~1 min (`hub.py` waits 90 s). A deploy or restart closes lines with 1012; they come back in 1–5 s. One always-awake instance uses ~744 h in a 31-day month, so the hub must be the only free service in its workspace. | Commands are never queued for later. The picker says "Connecting to your devices…". |
| Android background | A phone is reachable only while its process and page live. **On screen:** everything works. **Playing, out of sight:** Media3's mediaPlayback foreground service keeps it alive, so pause, skip, seek, volume and moving away all work. **Paused, out of sight:** Android (Samsung within ~1 min) freezes it, and Android 12+ refuses to start a foreground service from the background. Without FCM no idle phone can be woken; that is how Spotify does it. | By default such a phone is listed as "Open Dannify on this phone to play here". An opt-in "Keep this phone ready to play" runs a data-sync service (Android 15+ allows 6 h a day; started only while on screen) with battery set to "Unrestricted", an exemption Android lists. A spike proves it first (Task 9). |
| Latency | Controller → relay → target costs about one round trip to the relay's region: roughly 150–200 ms from Nairobi to Europe, 300+ ms to US-West (estimates, measured in Task 11), plus < 10 ms locally. Expected feel: pause and volume 0.2–0.5 s; seek within a stream 0.5–2 s; a moved or new song 2–5 s (the target looks up the stream). | A two-step answer (`got`, then `done`), so "Starting on X…" shows at once. |
| Offline, LAN-only | No internet means no device control; playback itself is unaffected. Same Wi-Fi with the internet down: not in v1. | "You're offline. Your devices will show here when you're back." |
| mDNS on the LAN | Not worth it now. The backend listens on 127.0.0.1 only (a security fix). LAN discovery would need a new open port on every device, a Windows firewall prompt, macOS's local-network prompt and Android 16's Local Network Permission, and it only helps when the internet is down but Wi-Fi is up. | Sealed messages do not care how they travel, so a LAN path can be added later without changing pairing or messages. |
| What Spotify does that we can't | Wakes idle phones by push (FCM). Keeps one cloud playback state per account, so you can resume from a device that is off. Connect on speakers, TVs, cars and consoles (partner SDK, Cast). Zeroconf onto friends' speakers. Sub-second starts from its own CDN. Account recovery. | We offer: no account, no server state, all four platforms, rooms for listening in step. |

**References:**

- **Spotify:** each signed-in device keeps a cloud connection; the cloud keeps the device list and routes commands; Zeroconf on the LAN; TV sign-in by code.
- **YouTube:** "Link with TV code" (the TV shows a code, the phone types it), plus Cast/DIAL on the LAN.
- **KDE Connect:** LAN broadcast discovery; a pairing request accepted on the other device with a verification key on both screens; then pinned TLS.

We take KDE Connect's "both screens confirm", YouTube's typed code for devices without a camera, and Spotify's cloud routing.

## 2. Accounts: a household key

**Recommendation: no email and no password.** One person's devices share a random 256-bit key K. Each device keeps it with `vault._protect`:

- DPAPI on Windows;
- Keychain or Secret Service on macOS and Linux;
- the Android Keystore through `KeyVault.kt`.

It is kept in the file `household` in the data folder. The relay never sees K.

| Design | For | Against |
|---|---|---|
| **Household key + QR/code pairing (chosen)** | No personal data; standard-library crypto only; nothing stored on the server; survives the relay sleeping; works on all four shells | Removing a lost device means re-pairing the rest; anyone using a paired device can control the others |
| Per-device keys + a server registry (research §6, roadmap decision 5) | Remove one device without re-pairing | Needs durable server storage (free Key Value keeps nothing; the relay is in memory and sleeps); public-key crypto is not in Python's standard library; about three times the code |
| Email magic link | Familiar, recoverable | Stores emails, needs a mail provider, opens a browser instead of the app |
| Google sign-in | One tap on Android | Play services, and an OAuth loopback flow on desktop; no Linux or GMS-free phones |
| Passkeys | Strongest | A UI served from http://127.0.0.1 cannot use the RP ID; WebKitGTK has no WebAuthn |

For 5.0 this replaces decision 5's per-device keys and recovery key: there is nothing to recover, you pair again. A later version may add per-device X25519 keys (in pure Python) to rotate without re-pairing; the payload's `v` field allows it.

**Keys from K** (HMAC-SHA256, exact labels):

- `Ke = HMAC(K, b'dannify/dev/enc')` and `Km = HMAC(K, b'dannify/dev/mac')`.
- The route proof `R = HMAC(K, b'dannify/dev/route')[:16]`, sent once per connection.
- The route id `H = SHA-256(R)[:16]`, which the relay keys on. Knowing H does not let anyone join the route, and knowing R does not reveal K.

**Sealing** (encrypt, then MAC):

- `box = base64url(nonce16 ‖ ct ‖ tag16)`.
- `ct` is the payload XOR a BLAKE2b keystream, built like `vault._wrap_stream` (person `b'dn-dev-enc'`, key Ke).
- `tag = BLAKE2b(nonce‖ct, key=Km, person=b'dn-dev-mac', digest_size=16)`.
- The payload carries:
  - `v`;
  - `i` (8 random bytes, hex);
  - `f`, the sender's household device id: 16 hex, made when it joined, never the install id;
  - `ts` (the sender's ms);
  - `k` (the kind).
- The receiver drops a box when:
  - the tag fails;
  - `i` was seen in the last 10 min (512 kept);
  - it is stale: more than 60 s off for `cmd`/`move`, more than 10 min for anything else.

**Pairing** (the QR and the typed code carry the same secret):

1. **The door makes a code.** The door is a member, or the first device, which makes K silently. The code is 16 letters from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` (80 bits), shown as `ABCD-EFGH-JKLM-NPQR` and as a QR of `https://<site>/pair/#<code>`; the part after `#` never reaches a server. It lasts 5 min and works once.
2. **Both sides derive** the mailbox id `p = SHA-256(b'dn-pair-id\0'+code)[:16]` and the key `Kp = PBKDF2-HMAC-SHA256(code, b'dn-pair', 200_000)`. The relay sees only p and sealed frames, so it would have to guess 80 bits through PBKDF2.
3. **The visitor joins** (by camera → the site's page → `dannify://pair/<code>`, or by typing or pasting the code) and sends `seal(Kp,{k:'join', name, plat, ver, n})`.
4. **Both screens confirm.** Each works out the same two-digit number, `10 + (first two bytes of HMAC(Kp, n)) mod 90`. The door shows it among three; the person taps the one shown on the new device. If someone uses a photographed code first, the numbers differ, and the real phone says "This code was already used".
5. **The door welcomes the visitor** with `seal(Kp,{k:'welcome', key:K, name})`. The visitor saves K, joins the route and says `here`. The code is spent.

**Life of a household:**

- **Add:** pair from any member.
- **Leave** (this device): send `bye`, then forget K.
- **Remove another device you still have:** send `drop`; that copy forgets K and the rest stop listing it. This is a courtesy, not a lock.
- **A device lost or sold:** "Start over with a new key" on any device left. That device gets a new K and device id, and the others pair again (one scan each). The lost device is left alone on the old key. Rotating is starting over.
- **A new phone or a reinstall:** pair again.

**What the relay keeps** (in memory only, gone when it sleeps or restarts):

- each connection's route id H and a random 8-hex tag;
- each open pairing p → the door's connection, for at most 5 min;
- counts for `/stats`.

Nothing goes to disk, and it never logs H, R or boxes.

**Why the relay cannot control devices:**

- It never has K or Kp, so a changed or forged box fails its tag.
- Replays are dropped by `i`, and holding a command back buys at most 60 s.
- It can drop frames ("didn't answer"), and it can see who belongs together and when they talk, but not what is said.

**An attacker who knows a device id:**

- The install id (shown in Settings > About, known to the owner) plays no part in this.
- The household device id travels only inside boxes.
- H alone does not subscribe; that needs R.
- A former member holds K, which is the lost-device case: start over.
- Floods hit per-connection limits and the 12-device cap per route.

**What a command can do:** only the playback commands in §3. Songs travel only as `{id,title,artist,album,cover,duration}` (the relay's `clean_track` shape; covers go through `pictureOf`). Never a file path, a URL to fetch, a setting or a download.

## 3. Protocol

Relay frames on the hub line, after `hello` (the relay ignores them before):

| Frame | Direction | Shape |
|---|---|---|
| `hi` | relay → app | gains `features: ['dev','pair']` |
| `dev-sub` / `dev-subbed` | app → relay / reply | `{t:'dev-sub', v:1, r:<R hex32>}` → `{t:'dev-subbed', c:<own tag>, n:<others online>}` |
| `dev` | app → relay → others on the route | `{t:'dev', b}` (box ≤ 16 KB) → `{t:'dev', c:<sender tag>, b}`, never echoed to the sender |
| `dev-left` / `dev-unsub` | relay → others / app → relay | `{t:'dev-left', c}` on a close or an unsub |
| `pair-open` | door → relay | `{t:'pair-open', p}` → `{t:'pair-open', p, ok, life:300}` |
| `pair` / `pair-close` | between the door and the first visitor | `{t:'pair', p, b}`, at most 6 per pairing; a second visitor gets `{t:'error', code:'pair-used'}` |
| errors | relay → app | `route-full` (12 per route), `too-big`, `slow-down` (4 frames/s, burst 12; the line stays open) |

Sealed payloads (`v:1` plus `i`, `f`, `ts`, `k`, and `to` = a device id or `'*'`):

| k | Fields | Answer |
|---|---|---|
| `here` | name, plat, ver, caps `['cmd','vol','move','queue']`, ready `'yes'`/`'open-app'`, room `''`/`'host'`/`'guest'` | none |
| `look` | q (include the queue) | each device sends `here` + `state`, then `state` on every change for 120 s |
| `state` | s (seq), tr (track or null), pl, pos (s), rate, vol 0–1, mu, sh, rp, q? (≤ 30 tracks) | none |
| `cmd` | c: `play` `pause` `next` `prev` `seek{pos}` `vol{vol, mu}` (never `v`: the backend strips the stamps `v i f ts k to` from a body and stamps `v` as the version) `list{tracks≤31, idx}` `add{track, next}` `shuffle{on}` `repeat{mode}` | `ack` |
| `move` | tracks ≤ 31, idx, pos, pl, sh, rp, `by` (deadline, ts + 20 s) | `ack` step `got`, then step `done` once playing (or loaded, when pl is false) |
| `ack` | re, ok, step `got`/`done`, why `room`/`not-ready`/`no-song`/`unknown`/`stale`/`late`/`off` | none |
| `bye` / `drop` | drop: d | none |

**Position:** the receiver stamps `at` when it gets a state and uses `targetOf({pos, playing:pl, rate, at}, Date.now())` from follow.js. No shared clock is needed, because only one device plays (≤ 0.3 s error).

**Flows:**

- **Move:** wait 5 s for `got` and 20 s for `done`, then pause here. On a failure, keep playing here.
- **Pull:** start here from X's last state (the queue comes with `look q:true`), then send `cmd pause` to X.
- **Control:** this device's presses become `cmd`s.
- **State:** debounced 300 ms, and sent only while someone looks. Looks are refreshed every 60 s while a picker is open or this device controls another.

**Versioning:**

- Old relays pass only hello/applied/owner/push/lyrics/media to their handlers and silently ignore other line frames. Their `hi` has no `features`, so the app hides device control.
- 4.x copies never send `dev-sub`.
- The inner `v` is the payload's major version. Unknown fields are ignored and unknown kinds dropped.
- An unknown `cmd` gets `ack ok:false why:'unknown'` ("Update Dannify on X to do this"). `caps` says what each copy can do.
- The owner's switch `devices` in the signed control file is honoured through `stopIfOff('devices')`.

## 4. UX

**Where it lives:**

- **Desktop:** a devices button (`ph:devices`) in the player bar's right group, before the queue and room buttons.
- **Android:** in Now Playing's tool row, and as a line under the mini player while music plays elsewhere.
- It shows when the relay offers `dev` and the owner has not switched it off.

**The picker** (a popover on desktop, a bottom sheet on the phone):

- "This computer" or "This phone" first.
- Then each device with its platform icon, its name and one line: "Playing · Song — Artist", "Paused", "Ready", "Open Dannify on this phone to play here", "In a listening room", or dimmed "Last seen 2 days ago".
- A volume slider for the remote device being controlled.
- A footer with "Add a device" and "Manage devices".

**Tapping a device:**

- With music playing here, it moves there. If that device is playing something else, ask first: "Living room PC is playing something else. Play yours there instead?"
- With nothing playing here, this device controls that one.
- While controlling X, tapping "This phone" pulls the music here.

**Playing elsewhere:** a band under the player bar or mini player says "Playing on Living room PC" (a tap opens the picker), and the controls, progress and volume are X's. The target shows one quiet toast: "Dan's phone is playing music here."

**Waiting and errors** (no red, no exclamation marks):

- "Connecting to your devices… This can take up to a minute."
- "You're offline. Your devices will show here when you're back."
- "Living room PC didn't answer. It may be asleep or offline."
- "Couldn't start on Living room PC. Your music keeps playing here."
- "Update Dannify on Living room PC to do this."
- "Check the date and time on Living room PC." (`stale`)

**Pairing wording:**

- "Scan with the other device's camera, or type this code in Dannify there."
- "Tap the number shown on Pixel 8."
- "Pixel 8 is with your devices now."
- "This code has ended. Make a new one."
- "This code was already used."

**Settings > Your devices:**

- rename this device;
- the list, with Remove;
- Leave;
- "Start over with a new key" ("Use this if a device was lost. Your other devices will need to be added again.").

"Get Dannify on your phone" gains "Already have it? Add your phone".

## 5. Build plan

**Files:**

- **Relay** (both copies): `rooms/server.py` and `rooms/test_server.py`.
- **Backend:**
  - Create `Backend/dannify/household.py` (key storage, keys, sealing, pairing maths), `Backend/dannify/devices.py` (relay frames ↔ window, pairing sessions), `Backend/dannify/qr.py` (copied from `dannify-rooms/control/qr.py`) and `Backend/dannify/routes/devices.py`.
  - Modify `hub.py`, `api.py`, `roomlinks.py` and `shell/android/host.py`.
  - Tests: `test_household.py`, `test_devices.py` and `test_hub.py`.
- **Frontend:**
  - Model: `model/player/transport.js`, `model/room/follow.js`, `model/room/engine.js`, new `model/devices/{state,engine,view}.js`, `model/download.js`, `model/links.js` and `App.vue`.
  - Components: new `components/devices/{DevicesButton,DevicePicker,PlayingElsewhere,PairDialog}.vue` and `components/settings/SettingsDevices.vue`; modify `PlayerBar.vue`, `PhoneNowPlaying.vue`, `MiniPlayer.vue`, `GetOnPhoneDialog.vue` and `views/Settings.vue`.
  - Words: `i18n/locales/parts/devices/*.js`.
  - Tests: `devices.test.js`, `devicesEngine.test.js` and `player.test.js`.
- **Android:** new `DeviceLink.kt`; modify `Ongoing.kt` and `AndroidManifest.xml`. Tests: `DeviceLinkTest.kt` and `OngoingTest.kt`.
- **Website:** the pair page (`/pair` on the new site, plus `docs/pair/index.html` on the old one).

### Task 1: Relay routes and pairing mailboxes
**Files:**

- Modify `rooms/server.py`: constants by `FEATURES`, `Relay.__init__`, the connection handler, `on_line`'s `hi`, `handle()`'s finally, and `stats()`.
- Test: `rooms/test_server.py`.
- Copy both files to the code repo.

**Interfaces:**

- Produces the frames in §3.
- Constants: `DEV_PER_ROUTE = 12`, `DEV_BOX = 16 * 1024`, `DEV_RATE = 4.0`, `DEV_BURST = 12`, `PAIR_LIFE = 300`, `PAIR_FRAMES = 6`, `PAIR_OPENS = 10` (per address per 600 s).
- `r` must match `^[0-9a-f]{32}\Z`, and `H = sha256(bytes.fromhex(r)).hexdigest()[:32]`.
- `stats()` gains `households`, `devices` and `pairs` (counts only).

- [ ] Tests:
  - `test_devices_on_one_route_hear_each_other_and_no_one_else`: the sender's tag is forwarded, and the sender gets no echo.
  - `test_dev_sub_needs_hello_first`.
  - `test_a_device_leaving_is_told_to_the_rest`.
  - `test_a_route_holds_twelve`.
  - `test_big_or_fast_boxes_are_refused_and_the_line_stays_open`.
  - `test_hi_names_dev_and_pair`.
  - `test_a_pairing_carries_six_frames_between_door_and_first_visitor`: a second visitor gets `pair-used`, and the pairing is gone after 300 s.
  - `test_stats_count_households_and_never_name_them`.
  - `test_an_app_without_dev_sub_never_hears_dev_frames`.
- [ ] Run them and see them fail; implement; run the whole relay suite and see it pass (rooms unchanged).
- [ ] Copy to `D:\Projects\Dannify\rooms\` and check the files are byte-identical. Commit in both repos.

### Task 2: household.py — keys, sealing, pairing maths
**Interfaces:**

```python
@dataclass
class Household: key: bytes; me: str; made: float; seen: dict[str, dict]  # d -> {name, plat, last}
def load(data_dir: Path) -> Optional[Household]; def create(data_dir: Path) -> Household
def save(data_dir: Path, h: Household) -> None; def forget(data_dir: Path) -> None
def route_proof(h: Household) -> str                       # R, hex32
def seal(h: Household, payload: dict) -> str               # stamps v=1, i, f, ts
def open_box(h: Household, box: str, now_ms: int) -> Optional[dict]
def new_code() -> str; def clean_code(text: str) -> str    # '' when none
def pair_id(code: str) -> str; def pair_key(code: str) -> bytes
def seal_with(key: bytes, payload: dict) -> str; def open_with(key: bytes, box: str) -> Optional[dict]
def match_number(kp: bytes, nonce_hex: str) -> int         # 10..99
```

- [ ] Tests:
  - A box makes the round trip.
  - One changed byte opens as None.
  - The same `i` twice opens as None the second time.
  - A `cmd` 61 s old opens as None; a `state` 9 min old opens.
  - The stored file does not contain K, and it loads back.
  - `create()` gives a new `route_proof`.
  - `clean_code` takes `'abcd-efgh jklm-npqr'`, the https pair link and `dannify://pair/…`, and refuses 0/O/1/I and 15 letters.
  - `pair_key('ABCDEFGHJKLMNPQR')` equals a vector computed once and pinned.
  - `match_number` agrees on both sides.
- [ ] Fail → implement (exact labels in §2) → pass. Commit.

### Task 3: hub.py — features, the route, sending only while up
**Interfaces:**

- Consumes `household.load` and `route_proof`.
- Produces:
  - `features() -> frozenset[str]` (from the last `hi`; empty while down or with an old relay);
  - `say_now(message) -> bool` (sent only while open, never kept);
  - `on_frame(listener)` (every `dev*`, `pair*` and `error` frame);
  - `rejoin()` (sends `dev-sub` or `dev-unsub` again after the household changes).

- [ ] Tests:
  - `test_a_household_joins_its_route_after_hi`.
  - `test_an_old_relay_without_features_gets_no_dev_sub`.
  - `test_say_now_while_down_is_false_and_never_sent_later`.
  - `test_dev_frames_reach_the_listener`.

### Task 4: devices.py and its routes
**Interfaces — functions:**

- `start(data_dir)`
- `send(to, k, body) -> bool`
- `status()`
- `open_pairing() -> {code, link, svg, ends}`
- `join_pairing(code)`
- `answer(number)`
- `leave()`
- `drop(d)`
- `start_over()`
- `rename(name)`

**Window messages:**

- `{type:'device', ev:'frame'|'left'|'line'|'pair', …}`

**HTTP** (loopback, behind the session gate):

- `GET /api/devices`
- `POST /api/devices/{attach,send,pair/open,pair/join,pair/answer,pair/close,leave,drop,start-over,rename}`

**Pair links:** `roomlinks.py` turns a pair link into the window message `{type:'open_pair', code}`.

- [ ] Tests (two instances on a fake relay):
  - A full pairing works, and the door's choices include the visitor's number.
  - A wrong number fails on both sides and spends the code.
  - A second join gets `pair-used`.
  - Sending while the line is down returns `{sent:false}`.
  - `dev-left` maps the tag to the device it was.
  - `drop` makes the dropped device forget.
  - After `start_over`, the old instance's boxes no longer open.

### Task 5: The transport's remote hook and shared track helpers
**Changes:**

- `setRemoteHook(fn)` in `transport.js`: `roomTakes` asks it first, then the room's hook.
- New asks:
  - `next()` asks `'next'` (not when `auto`);
  - `prev()` asks `'prev'`;
  - `setVolume(v)` asks `'volume' {v}`.
- Move `roomTrack`, `songOf` and `findId` into `follow.js`.

- [ ] Tests:
  - A hook that answers true stops play, pause, seek, next, prev and setVolume locally.
  - `next({auto:true})` never asks.
  - The room's hook still gets what the remote hook declines.

### Task 6: The devices engine, target side
**Interfaces:**

- `devices` (reactive): `{on, paired, line, me, list, target, moving, note, pair}`.
- `engine()`, `start()`, `look(withQueue)`.
- Events are de-duplicated by `i` (the last 200).

- [ ] Tests:
  - `cmd`s run the player and get `ack done`.
  - A `move` builds the queue through `songOf`/`songToTrack`, seeks to `pos` plus the time since, plays, and answers `got`, then `done`.
  - A song without an id is found with `findId`; when none is found, the answer is `no-song`.
  - A move past `by` gets `late`.
  - As a room guest, move and list get `room`, and `pause` still reaches the player.
  - An unknown `c` gets `unknown`.
  - A device controlling another drops back to itself before it plays.
  - `state` is sent only within 120 s of a `look`.

### Task 7: The controller side and the player as shown
**Interfaces:**

- `command(d, c, args) -> Promise<{ok, why}>`
- `moveTo(d)`
- `control(d)`
- `pullHere()`
- `useShownPlayer()`: `usePlayer()` with the target's track, play state, position (`targetOf` every 250 ms), duration, volume, mute, shuffle and repeat while `devices.target` is set.

- [ ] Tests:
  - While controlling, play sends a `cmd` and leaves the local audio alone.
  - A volume drag sends ≤ 3 commands/s, and the last one wins.
  - `moveTo` pauses here only after `done`.
  - On silence (no answer in 5 s, no `done` in 20 s), the music stays here with the note `didNotStart`.
  - `pullHere` starts at X's position, then pauses X.
  - If X leaves while controlled, control comes back here with the note `gone`.
  - In a room, `moveTo` gets `leaveRoom`.

### Task 8: The picker, pairing and settings
- [ ] Tests:
  - Each row's words: playing, paused, ready, open-app, room and last seen.
  - The tap rules of §4.
  - PairDialog shows the code as 4-4-4-4, the QR, the three choices, and the done/failed wording.
  - Every key in `devices/en.js` is in the five other languages.
- [ ] Screenshot the desktop bar and the picker.

### Task 9: Android — delivery, pair links, "keep ready" (spike first)
- [ ] **Spike first.**
  - **Phones:** Android 12, 14 and 15/16, and a Samsung.
  - **Setup:** the app paused and out of sight for 10 min, keep-ready on, battery Unrestricted.
  - **Test:** send `cmd play` from the desktop.
  - **Pass:** the music starts, with no `ForegroundServiceStartNotAllowedException`.
  - **Fail:** keep-ready does not ship, and such a phone says `ready:'open-app'`.
- [ ] `host.py` `watch_devices(listener)`: each window message is evaluated as a `dannify:device` event at once, even with the page's timers slowed. This follows the `watch_owner`/`OwnerHold` pattern.
- [ ] `Ongoing.kt` gains `Kind.DEVICE` after ROOM ("Ready to play from your other devices").
- [ ] The manifest takes `dannify://pair` and the site's pair link.
- [ ] Tests:
  - The script is built from escaped JSON.
  - Nothing is evaluated without a page.
  - `DEVICE` starts the service only while on screen.
  - The order is UPDATE > SONGS > ROOM > DEVICE.

### Task 10: The website's pair page
- [ ] The page reads `location.hash` and sends it nowhere (no fetch, no analytics).
- [ ] It offers "Open in Dannify": `intent://pair/<code>#Intent;scheme=dannify;package=app.dannify;S.browser_fallback_url=…;end` on Android, `dannify://pair/<code>` elsewhere.
- [ ] It also shows the code to type, and "Get Dannify".
- [ ] The network panel shows no request carrying the code.

### Task 11: The owner's switch, stats, multi-device run, load
- [ ] The `devices` feature in `control.js` (with its words); the control site reads `households`/`devices`/`pairs`.
- [ ] `rooms/load_devices.py`: asyncio, N households of 2–3 devices at the rates in §6, reporting p50/p95 forward time, CPU and outbound bytes an hour.
- [ ] With `devices` switched off, the button is hidden and commands are refused with `off`.

## 6. Risks, tests and load

| Risk | Answer |
|---|---|
| A phone cannot start music from the background even when kept ready | The Task 9 spike; honest wording otherwise |
| Too much bandwidth | The estimate below; the owner's `devices` switch; moves cut to 15 songs if needed |
| A shared family PC can control your phone's music | Leave, or start over; Settings says so |
| A move starts late, after the controller gave up | The `by` deadline (`late`) |
| A device's clock is more than 60 s off | `stale`: "Check the date and time on X" |
| The relay's 4008 close (60 frames per 10 s) | The client sends at most 3/s; the relay refuses at 4/s without closing |
| The two relay copies drift apart | Task 1's byte comparison |
| macOS App Nap or a hidden WebView2 slows a target | Messages arrive as events, not timers; covered by the multi-device run |

**The multi-device run.** Use the emulator, a phone and the desktop:

- a local relay on 8080;
- the desktop with `DANNIFY_ROOMS_URL=ws://127.0.0.1:8080/ws`;
- debug builds on the phone and emulator, after `adb reverse tcp:8080 tcp:8080`;
- then once more against a staging relay.

Cases:

1. Pair the phone by QR and the emulator by code.
2. A wrong number, an expired code, and a code used twice.
3. Each device controls each other one: play, pause, next, previous, seek, volume, and playing a list.
4. Move from the desktop to the phone, and pull it back.
5. The phone in a pocket while playing, and paused for 10 min.
6. Kill the relay in the middle of a move: one device keeps playing.
7. Offline; then start over (the old phone can no longer control anything).
8. A 5.0 copy and a 4.18 copy on the same relay: the 4.18 copy behaves as before.

**Load estimate** for 1,000 households and 2,000 devices (relay outbound only; inbound is free):

| What | Assumption | Per day |
|---|---|---|
| `here` | each device starting 4 times a day | ~4 MB |
| Picker opens | 3 a day per household (look, here, state) | ~4 MB |
| Remote control | 200 households for 1 h | ~21 MB |
| Moves | one 31-song move per household (~9.5 KB) | ~9.5 MB |
| **Total** | | **≈ 39 MB a day, ~1.2 GB a month** |

- That is about a quarter of the 5 GB, on top of the line's existing pings.
- CPU stays under 20 frames/s, which is negligible.
- Past ~3,000 active households, choose: smaller moves, slower looks, or the paid workspace (25 GB).
