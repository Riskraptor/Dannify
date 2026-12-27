# The realtime relay under load (2026-10-28)

What `rooms/server.py` (dannify-rooms 1640c26, websockets 16, Python 3.14) carries before it degrades, measured on this PC, and what that means on Render's free plan (0.1 CPU, 512 MB, 5 GB a month).

**The short answer.** On Render free, the relay runs out of **bandwidth long before CPU or memory**:

- Each guest in a room costs about **4 MB an hour**, almost all of it the host's full state (with the next 20 songs) resent every 5 s. That puts a ceiling of about **130 hours a month of one 10-person room**.
- Each always-on app line costs about **6 MB a month** at the wire, which caps it at roughly **800 always-on apps**.
- Each 300 KB picture costs **2.7 MB** in a room of 10.

The CPU limits come later:

- Under 0.1 CPU, the relay holds **about 150 rooms of 10 in steady state**: 1,500 room lines at about 10 ms, and about 200 with a one-line fix to how it fans out.
- It holds **2,000 idle app lines at 14% of its CPU budget**.

Where it breaks first under CPU pressure is a **burst**: everyone in every room sending at once takes 16 s to drain at 100 rooms.

The live relay (dannify-relay.onrender.com) was never touched. Everything ran against local relays on ports 8891–8892.

## How it was measured

- **The tool.** `rooms/load_test.py` in dannify-rooms, committed with this report.
  - `serve` runs server.py's own `Relay` unchanged, with three differences:
    - the per-address limits are raised (`MAX_PER_ADDRESS`, `NEW_PER_MINUTE`, `JOIN_LIMIT`, `CREATE_LIMIT`, `FAIL_LIMIT`, `BUSY_FAILS`), because every connection comes from 127.0.0.1;
    - the live site's files are not fetched at start;
    - a log line is written when an outbox closes a connection. Nothing else is touched, and `MAX_CONNECTIONS` (4,000) is kept.
  - `run` starts a fresh relay for each step and drives it from 4 worker processes kept off the relay's CPUs.
  - The relay's CPU and memory are read every 0.5 s. Memory is **private bytes**, because Windows trims the working set at will, which made RSS useless.
- **The clients behave like the app:**
  - **App lines** send `hello` v3 and answer pushes with `applied`.
  - **Room lines:**
    - the host sends a `state` every 5 s with a song and the next 20 (5.1 KB as relayed);
    - every line pings the clock 7 times on joining, then every 10 s;
    - each person chats about once a minute, with typing before each message;
    - once in the run, everyone sends 5 messages at the same moment (worst case).
  - **Reconnecting:**
    - the hub line follows `hub.py`: 1–5 s after a 1012, otherwise 2 s doubling to 120 s;
    - room lines follow `engine.js`: a wake GET every 2.5 s, then 1, 2, 4, 8, 15 s with no jitter.
- **Three CPU setups were planned:**
  1. **0.1 CPU:** the relay pinned to one core (CPU 12) plus a Windows job-object hard cap of 0.1 core. A busy loop under it measured 0.100 cores.
  2. **One core:** pinned, no cap.
  3. **Unpinned.**

  Only setup 1 was run in full, plus an A/B with a fan-out change. The one-core setup got as far as 1,000 app lines; the unpinned setup and a Linux run under a real CFS quota (`systemd-run --user --scope -p CPUQuota=10%` in WSL, which works here) were **not finished**; see the end.
- **Caveats that matter:**
  - **A shared, busy machine.** This PC was shared: a qemu emulator, several node processes and other sessions pushed it to 35–100% load during the runs. Latency tails, and anything under the cap, are noisy run to run. One repeat of the 10-room burst drained in 0.25 s, another in 3.8 s, with the relay idle in both. Treat p95/p99 as indicative and CPU% as the firmer number.
  - **Windows throttles coarsely.** The Windows cap throttles in coarse slices (stalls up to about 0.5 s), where Linux CFS on Render uses 10 ms out of each 100 ms. Tail latency under the cap here is therefore **worse** than Render's would be at the same load.
  - **Loopback hides network time.** Round trips are zero here. On Render every number gains the client's RTT through Cloudflare, and some steps pay it several times (see the shutdown and media findings).
  - **Core speed.** A Ryzen AI 7 350 core is probably faster than Render's. Read "0.1 CPU here" as an optimistic 0.1 CPU there.

## The numbers (relay held to 0.1 CPU)

### 1. App lines (idle, held 70 s, then 3 owner pushes of a 2 KB control file)

| Lines | Connect ms p50 / p95 / max | Memory MB, empty → held | MB per 1,000 lines | Relay CPU % of a core: connecting at 50/s | Relay CPU %: idle | Push to all, ms p50 / p95 / max |
|---|---|---|---|---|---|---|
| 100 | 2.3 / 13 / 44 | 30 → 36 | (62) | 4.3 | 0.1 | 3.7 / 5.3 / 6.2 |
| 500 | 2.5 / 48 / 178 | 30 → 70 | 80 | 3.8 | 0.3 | 23 / 196 / 199 |
| 1,000 | 2.3 / 22 / 100 | 29 → 112 | 83 | 4.3 | 0.9 | 37 / 80 / 86 |
| 2,000 | 2.4 / 29 / 193 | 30 → 199 | 85 | 6.6 | 1.4 | 83 / 842 / 850 |

- **No failures.** Every line connected, and every push reached every app (6,000 of 6,000 at 2,000 lines).
- **Pings.** Sampled lines heard one relay ping a minute (`PING_EVERY` 60), as expected.
- **Without the cap** (one core, unpinned), at 500 lines: connect p95 9 ms, push p95 34 ms.
- **The cost of a connection.** The TCP connect, WebSocket handshake and hello→hi cost the relay about 1 ms of CPU each. Under 0.1 CPU the relay can take **about 100 new lines a second**: a herd of 2,000 needs at least 20 s.
- **Memory per line.** Private bytes are about 84 MB per 1,000 lines on Windows, but 64 KiB of each line is the Windows Proactor loop's own read buffer, which Linux's epoll loop does not keep. **Estimate for Linux: about 20 MB per 1,000 lines.** This is not measured; the WSL run was not finished. Even at the Windows figure, `MAX_CONNECTIONS` (4,000) fits in 512 MB (about 370 MB). At the Linux estimate it uses about 110 MB.

### 2. Rooms of 10 (60 s: state every 5 s, chat, clock pings; a full burst at 30 s)

"Steady" means before the burst. The burst is 5 messages from all 10 people in every room at the same moment: 450 deliveries per room.

| Rooms (lines) | State host→members ms p50 / p95 / p99 | Chat ms p50 / p95 | Deliveries/s, steady | Relay CPU %, steady (busiest 2 s) | Burst drained in | Memory MB |
|---|---|---|---|---|---|---|
| 10 (100) | 1.8 / 50 / 137 | 1.3 / 18 | 57 | 1.2 (3.9) | 3.8 s* | 37 |
| 50 (500) | 2.9 / 887 / 1,267 | 1.9 / 931 | 270 | 4.6 (8.5) | 5.6 s | 71 |
| 100 (1,000) | 4.6 / 3,872 / 5,801 † | 6.3 / 3,176 | about 550 | 6.9 (14) | 15.8 s | 114 |
| 150 (1,500) | 2.5 / 75 / 130 | 2.1 / 90 | about 830 | 9.8 (16) | 31 s | 156 |
| **200 (2,000)** | **1,787 / 2,883 / 3,755** | **2,187 / 3,282** | about 1,100 | **10.6 (16): saturated** | 33 s | 199 |

\* That run was disturbed by the machine's load; an earlier run drained in 0.25 s. † The 10–100 rows were measured before "steady" was split from the time after the burst, so their tails include the backlog the burst left. The 150 row shows the clean steady figure. Steady deliveries come to about 0.55 a second per line: 57 at 10 rooms and 270 at 50 measured here; 552 at 100 and 1,055 at 200 measured in the fan-out run (same load, clean steady window); the 150 figure is in between.

- **Where it breaks.** At 0.1 CPU the steady load reaches the cap between **150 and 200 rooms of 10**. At 200 rooms everything waits about 2 s.
- **Bursts break first.** Every room bursting at once takes 16 s to clear at 100 rooms and 31 s at 150. Meanwhile states and clock pongs queue behind it (clock pings answered after 10 s or more), so players drift.
- **Errors.** None were refused or lost: no `too-fast`, and no unexpected closes.

**A/B, the same rooms with each broadcast made into JSON once and put in each outbox directly** (`--patch fanout`, an experiment in the tool, not in server.py):

| Rooms | Steady CPU % | State ms p50 / p95 | Burst drained in |
|---|---|---|---|
| 100, as is | 6.9 | (see above) | 15.8 s |
| 100, fan-out once | **4.2** | 1.6 / 9 | **4.0 s** |
| 200, as is | 10.6 (saturated) | 1,787 / 2,883 | 33 s |
| 200, fan-out once | 9.6 | **6.8 / 639** | **14.5 s** |

Today `broadcast` calls `json.dumps` once per member and wraps each member's send in its own task (`asyncio.gather` over coroutines that never wait). Doing that once per message takes about 40% off the steady CPU, clears bursts 2–4 times faster, and moves the limit at 0.1 CPU from about 150 to about 200 rooms of 10. The owner's push has the same pattern: `json.dumps` once per app.

### 3. Members who never read (10 rooms of 10; 2 stuck members in 5 of them; a busy 40 s with states 4/s and everyone chatting)

| | State ms p50 / p95 / p99 (busy) | Chat ms p50 / p95 |
|---|---|---|
| Rooms without stuck members | 3.1 / 24.8 / 87.7 | 1.3 / 29 |
| Rooms with 2 stuck members | 4.0 / 25.3 / 94.9 | 1.3 / 22 |

- **The room is not held up.** The outbox does its job: members beside a stuck one see the same latency.
- **The stuck ones are closed, and memory is bounded.** All 10 stuck members were closed **35 s** into the busy time: about 25 s to fill the 256-message outbox and the buffers in front of it, then websockets' 10 s close timeout. Memory went from 37.5 to 49.8 MB while they filled, about 1.2 MB per stuck member.
- **The 1013 is never seen.** The client saw no close frame (1006), because the 1013 frame cannot get through a full pipe. The room sees them go away, which is what matters.
- **Repeated closes.** The relay logged its "outbox full" close **1,227 times for those 10 connections**. While a close waits out its 10 s timeout, every further message to that member calls `_close_now` again: one more cancelled writer and one more `ws.close()` task each time.
- **Outbox memory.** The outbox is counted in messages, not bytes. A host may send states of up to about 40 KB (30 songs with long fields), so a stuck member can hold up to about 10 MB before it is closed. On 512 MB, 50 such members would be enough to run out of memory.

### 4. Pictures (300 KB JPEG, rooms of 10, every other member fetches the full picture)

| | Upload (7 parts of 45 KB) | `said` reaches the room | Fetch, each | Bytes out per picture | Memory MB |
|---|---|---|---|---|---|
| 1 picture, 1 room | 7.7 ms | 1.6 ms p50 | 5.7 ms p50 | 2,703,150 (9 × 300 KB) | 29 → 34 |
| 30 at once (3 senders in each of 10 rooms) | 145 ms | 19 ms p50 / 51 max | 1,168 p50 / 1,700 max ms; all 270 done in 2.0 s | 2,703,150 | 32 → **149** |

- **The cost is bytes, not CPU.** One picture is 2.7 MB out from the relay in a room of 10, plus 0.4 MB in (base64).
- **Uploads wait for every part.** Each part waits for its `media-ok`, so on a real network the upload takes **7 round trips** plus transfer time: about 1–2 s on a phone.
- **Fetches copy the picture.** The memory jump with 30 pictures is mostly `serve_media` copying each picture (`bytes(media.data)`) for each of its 270 fetches: 81 MB of copies in flight.

### 5. Recovery (1,000 app lines and 20 rooms of 10, under 0.1 CPU)

Seconds after the new relay answered until the lines were back:

| What happened | Stopping took | Apps back, p50 / p95 / last | Room lines back, p50 / p95 / last |
|---|---|---|---|
| Graceful restart (1012 to all) | **25.1 s** | 2.4 / 11.8 / 14.1 | 7.7 / 9.5 / 10.1 |
| Killed, down 3 s | – | 4.2 / 11.8 / 12.2 | 5.3 / 6.5 / 7.1 |
| Killed, down 45 s | – | 15.5 / **65.7** / 74.6 | 13.1 / 18.5 / 19.0 |

- **All lines came back** in every case, and no room line gave up.
- **The graceful stop is slow.** `Relay.shutdown()` awaits each `ws.close(1012)` handshake one after another, which took 25 s for 1,200 lines here with no network in between. On Render, each close waits a client round trip through Cloudflare (100–300 ms), and Render kills the process 30 s after SIGTERM by default. So with a few hundred lines or more, most apps never receive the 1012: they see 1006 and take the slow backoff instead of coming back in 1–5 s.
- **A long outage leaves a long tail.** After a 45 s outage, the hub line's backoff (doubling to 120 s) means the last apps return over a minute after the relay is back. An earlier run of the same case had p95 18 s; the result depends on where the backoff lands. Room lines poll with their wake GET every 2.5 s, so they return within seconds of the relay. Under 0.1 CPU the reconnect herd itself keeps the relay at the cap for 10–20 s.
- **Windows slows the retries.** Windows takes about 2 s to refuse a connection to a closed port, which slows each failed retry here. On Linux the refusal is immediate.

## What it means on Render free

| Limit | What it allows | Binding? |
|---|---|---|
| Bandwidth, rooms: about 1.17 KB/s to each guest (state 1.03 KB/s, chat 0.13, typing and pongs the rest), about **4.2 MB per guest-hour** at the wire | 5 GB ≈ 1,200 guest-hours ≈ **130 hours a month of one 10-person room** (about 4 h a day) | **Yes, first** |
| Bandwidth, pictures: 2.7 MB each in a room of 10 (an 8 MB file: 72 MB) | 5 GB ≈ 1,850 pictures (or about 70 files of 8 MB) a month, before any music | Yes |
| Bandwidth, idle app lines: about 6 MB per always-on app a month (below) | 5 GB ≈ **830 always-on apps**, or about 2,500 apps on 8 h a day | Yes, if Render counts the wire |
| CPU 0.1, rooms | about 150 rooms of 10 at once in steady state (about 200 with the fan-out fix); a room-wide burst at 100 rooms lags 16 s | No (bandwidth runs out first) |
| CPU 0.1, app lines | 2,000 idle = 14% of the budget; about 100 (re)connects a second | No |
| Memory 512 MB | 4,000 lines (`MAX_CONNECTIONS`) ≈ 110 MB on Linux (estimate; 370 MB measured on Windows), plus up to 96 MB of pictures, plus stuck outboxes | Not at today's limits |
| `MAX_CONNECTIONS` 4,000 | counts app lines and room lines together: an app in a room uses 2 | At about 2,000 apps all in rooms |

So it carries **a few hundred concurrent apps and a handful of busy rooms at any time**, and the month's 5 GB, not the CPU, is what runs out.

### Bandwidth per app per month (always on, 30 days)

| Item | Relay → app | App → relay |
|---|---|---|
| Keepalive pings (43,200 a month): WebSocket payload only | 6 B ping → 0.26 MB | 10 B pong → 0.43 MB |
| …the same at the wire: TLS 1.3 record (22 B) + TCP/IPv4 with timestamps (52 B) + a bare ACK each way | about 132 B each → **5.7 MB** | about 136 B each → 5.9 MB |
| Owner pushes: 2,972 B each for a 2 KB control file (536 B for today's 222 B one); 30 a month | 0.09 MB (0.02 MB today) | `applied` about 60 B each |
| Reconnects: 101 response about 200 B + `hi` about 45 B + a Cloudflare↔Render TLS handshake up to about 4 KB; 30 a month | about 0.13 MB | hello 169 B |
| **Total** | **about 6 MB at the wire; about 0.4 MB payload only** | about 6 MB |

Which figure applies depends on how Render meters (at the wire or at the HTTP layer). The pings are the bulk either way. Room lines add their own clock pong of 42 B every 10 s, about 15 KB an hour, which is small next to the state.

## Recommendations, most important first

1. **Stop resending the queue every 5 s** (bandwidth, about 10× on rooms).
   - The heartbeat state carries the song plus the next 20, 5.1 KB as relayed: 88% of what a guest receives.
   - Send a small beat every 5 s instead: `pos`, `at`, `playing`, `rate`, `rev`, track id, about 110 B. Send the full state only when the song or queue changes.
   - Have the relay keep the last full state (it already does, as `room.state`) for welcomes.
   - Together with compact JSON separators in `Outbox.put` (−5%), a 10-person room goes from about 38 MB an hour to about 4 MB, and Render free from about 130 to over 1,000 room-hours a month.
2. **Make pictures cheaper to fan out** (bandwidth). Each 300 KB picture costs 2.7 MB in a room of 10, and an 8 MB file 72 MB. Options:
   - fetch the full picture only when it is opened (the blurred preview is already in the message);
   - lower `image_max`/`file_max` on the free plan;
   - serve from storage with free egress (e.g. Cloudflare R2) instead of the relay.
   - Also keep a finished picture as immutable `bytes` and serve that object, rather than copying it per fetch (81 MB of copies for 30 pictures).
3. **Fan out once per message** (CPU, measured).
   - In `broadcast`/`broadcast_split`, `json.dumps` the message once and `box.put(text)` for each member in a plain loop, with no `gather` of per-member coroutines. Do the same for the owner's push.
   - Measured under 0.1 CPU: −40% steady CPU, bursts cleared 2–4× faster, and room capacity from about 150 to about 200 rooms of 10.
4. **Say 1012 to everyone at once on shutdown** (recovery).
   - Send the close frames concurrently: `asyncio.gather` of the closes, or `protocol.send_close` with no wait for each handshake. Then close the server, so nothing new connects to the instance that is going down.
   - Today it took 25 s for 1,200 lines on loopback. On Render it will outlast the 30 s SIGTERM window, so apps miss the 1012 and take the 2→120 s path.
5. **Bound the outbox in bytes and close once.**
   - Count queued bytes (e.g. 1 MB) as well as messages.
   - Mark an outbox closed on its first overflow and drop further puts; today there were 1,227 close attempts for 10 stuck connections.
   - This removes the 10 MB-per-stuck-member worst case on 512 MB.
6. **Shorten the hub line's longest wait.**
   - After a 45 s outage, the last apps came back 75 s after the relay did, because of the backoff cap of 120 s. A cap of 30–60 s, with the current jitter, costs little: a connect is about 1 ms of relay CPU, so 100 a second under 0.1 CPU.
   - Separately, room lines retry with no jitter (1, 2, 4, 8, 15 s), so a whole room retries in step; add jitter.
7. **Keep watching `MAX_CONNECTIONS`.** App lines and room lines share the 4,000. If apps grow, give app lines a share of their own, so that rooms still open when many apps are online.

## Not finished, and how to run it

- **Not run:**
  - the one-core configuration beyond 1,000 app lines. Its app lines without the cap: at 100 lines, connect p95 12 ms and push p95 8.5 ms; at 500, push p95 34 ms; at 1,000, connect p95 4.2 ms, push p95 54 ms, 82 MB per 1,000 lines, 6.9% CPU connecting, 0.7% idle. Its rooms, slow, media and recovery steps were not run;
  - the unpinned configuration (including 3,900 lines);
  - the Linux run under a real CFS quota in WSL, which would give the Linux memory per line and Render-like tail latency.
- **To reproduce,** from `rooms/` with `ROOMS_STATS_TOKEN` set and websockets importable:

```
python load_test.py run apps rooms slow media recovery --port 8891 --affinity 0x1000 --cpu-cap 0.1 --rooms 10,50,100,150,200 --label cap0.1
python load_test.py run rooms --port 8891 --affinity 0x1000 --cpu-cap 0.1 --rooms 100,200 --patch fanout --label cap0.1-fanout
# Linux, Render-like CPU:
python3 load_test.py run apps rooms --relay-prefix "systemd-run --user --scope -p CPUQuota=10%" --label linux-cap0.1
# Against a relay already running here (it refuses any other address):
python load_test.py run apps --url ws://127.0.0.1:8891/ws --pid <relay pid>
```

The raw results (`results.json`) and relay logs stayed in this session's scratchpad; every number above is copied from them.
