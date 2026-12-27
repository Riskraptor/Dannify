# Dannify research brief (October 2026)

For the coordinator. One recommendation per topic, with the why, the numbers, the pitfalls and the links. Facts marked "(third-party)" come from trackers or blogs, not the vendor; check them before you spend money.

**Decisions at a glance**
1. Flags: the signed static file stays the truth. A WebSocket "nudge" (Firebase style) is the fast path, with ETag polling and a last-known-good file on disk as backup. Targeting is evaluated on the client with a hash bucket. HyperLogLog counts the receipts. No FCM for now.
2. Render: relay on a paid Starter or Standard instance (never Free), graceful SIGTERM, `maxShutdownDelaySeconds`. Scale vertically first. To go horizontal: Valkey pub/sub plus Streams plus a per-room Lua writer. Watch the **5 GB/25 GB bandwidth** caps since 1 Aug 2026, which outbound WebSocket messages count against.
3. Rooms: server-authoritative events with `seq`, NTP-style offsets, playback-rate drift correction, Discord-style heartbeat, resume and rate limits, and a host grace period of 60 to 120 s followed by automatic handoff.
4. Android: native Media3 1.11 ExoPlayer in a `MediaSessionService`; native inset handling plus CSS variables; WorkManager plus Range for downloads; PackageInstaller self-update; **register for developer verification before the 2027 global enforcement**; App Links on the website.
5. Chat: `MessagingStyle` plus `RemoteInput`; `desktop-notifier` for desktop; `@tanstack/vue-virtual` (chat mode); animated WebP stickers; client-side WebP/JPEG compression; files on R2 via presigned PUT; PhotoSwipe; motion-v.
6. Device control: cloud registry plus a device-channel WebSocket with acked commands. Accounts by **QR device pairing with per-device keys** (passkeys are blocked by the 127.0.0.1 origin and by WebKitGTK).
7. Updates: one signed, expiring, no-downgrade manifest on 3 or more hosts. Binaries on GitHub Releases plus R2. Two pinned public keys.
8. Website: Astro 7 with Vue islands on Vercel; SSR only for `/r/[code]` link previews; disclosure-pattern mega-menu.
9. Errors: Sentry SDKs everywhere, sent to Sentry's free plan now, with the DSN in the signed switch file so you can move to GlitchTip later. Strict scrubbing.

---

## 1. Instant feature control

**Recommendation: keep the signed switch file as the only source of truth, and add a push "nudge" on top of it. Do not push the switches themselves over the live connection.**

This is how Firebase Remote Config realtime works: the live connection carries only "version N is out". The client then fetches the full config and decides when to activate it. LaunchDarkly streams the payload over SSE, but its SDKs still keep the last-known flags in memory and fall back to defaults. Copy the Firebase shape, because it keeps one signing path and one verification path.

Design:
- **Signed file (already in place)**: add `version` (only goes up), `issued_at`, `expires_at` and `not_before`. Clients refuse a version lower than the last one they applied (rollback protection) and refuse an expired file (freeze protection). Keep Ed25519 signatures.
- **Nudge channel**: one long-lived connection per running app. The server sends `{"t":"flags","v":N,"sha256":...}`. The client then fetches the static file with `If-None-Match`, checks the signature and applies it. Put the nudge on the same per-device WebSocket that device control will need (topic 6), so there is one connection, not two. If the relay is down, polling still delivers.
- **Polling backup**: poll on start, when the app comes back to the foreground, after every reconnect, and every 10 to 15 minutes with ±20% jitter. Use `ETag`/`If-None-Match`, so most polls are a cheap 304 from the static site's CDN.
- **Last-known-good**: write each verified file to disk atomically (temp file, then rename). On start, apply the cached file at once, then refresh. Never apply anything unsigned. If verification fails, keep the old file and report the failure.
- **Targeting** is evaluated on the client, from rules inside the signed file: platform, app version range (semver), OS version, and a percentage bucket. Compute the bucket as `hash(flag_key + ":" + install_id) mod 10000`. Unleash and LaunchDarkly both hash a stable ID with the flag key, so each flag gets its own independent rollout. The install ID is random, made on first run, and is not personal data.
- **Kill switch**: a rule with the top priority that always wins, so one edit turns a feature off for everyone. Pair it with a `min_supported_version` gate.
- **Confirmation receipts**: after applying version N, the client sends `POST /ack {v, install_id_hash, platform, app_version, result: applied|rejected|error}` (or the same message over the socket). On the server, `PFADD acks:{v}:{platform} <id>` in Key Value counts distinct devices with HyperLogLog in about 12 KB per key (about 0.81% error), and the dashboard shows "N devices applied v42". Give the keys a 30-day TTL. Also count `rejected` separately: it is the alarm for a bad signature or a bad key rotation.

**SSE or WebSocket for many idle clients**
- SSE is plain HTTP and one-way. The browser's `EventSource` reconnects by itself and resumes with `Last-Event-ID`, and the server can set a `retry:` interval. Over HTTP/2, a browser can multiplex many streams on one TCP connection. That is why LaunchDarkly uses it (they claim about 200 ms to reach all SDKs).
- Here the client is the app's own backend (Python), not a browser tab, so multiplexing gains nothing: it is one TCP+TLS connection per device either way, and an idle SSE stream costs about the same as an idle WebSocket. The deciding factor is that device control (topic 6) and receipts need two-way traffic. **Use one WebSocket per device.** Use SSE only if a browser page (the website dashboards) needs a read-only live feed.
- Pitfalls: some proxies buffer SSE (send `X-Accel-Buffering: no` and `Cache-Control: no-cache`). Proxies drop idle connections, so send a ping every 25 to 30 seconds (on Render, outbound pings count toward bandwidth; see topic 2). Reconnect with exponential backoff plus full jitter, so a deploy does not cause a thundering herd.

**Reaching an Android app in the background without FCM**
- While music plays, the `mediaPlayback` foreground service keeps the process alive, and the socket can stay open. That covers the common case of being in a room.
- When nothing plays, the process gets cached and then frozen (the cached-app freezer). Its socket is dead in practice. Keeping a foreground service running only to hold a socket is not an allowed use. `dataSync` is capped at **6 hours per 24 hours** for apps targeting Android 15+, and `shortService` gets about 3 minutes. So: use WorkManager periodic work (at least 15 minutes) to poll the signed file, and refresh on every app start. For feature switches that is enough.
- **FCM is truly needed only** to wake an idle app at once: chat notifications while the app is closed, or "play on my phone" commands to an idle phone. High-priority FCM messages are the only reliable wake-up through Doze. Apps in the "restricted" bucket get no FCM at all. FCM works in a sideloaded APK on any device with Google Play services; it does not need Play Store distribution. Without Play services, UnifiedPush is the alternative. Recommendation: no FCM for now. Add it later only for chat notifications while the app is closed.

How the vendors do it, for reference:
- LaunchDarkly: SSE streaming through a CDN-fronted Flag Delivery Network, local evaluation, Relay Proxy, polling mode as a fallback. https://launchdarkly.com/docs/tutorials/ld-arch-deep-dive , https://launchdarkly.com/features/platform-architecture
- Firebase Remote Config realtime: a held-open HTTP connection carries an invalidation signal, the SDK fetches on its own, the app calls `activate()`. It pauses in the background and has a limit of 20M connections per project. https://firebase.google.com/docs/remote-config/real-time
- Statsig client SDKs: cache-first, refresh at `initialize`/`updateUser`, no mid-session push. Server SDKs poll every 10 s. https://docs.statsig.com/client/concepts/initialize , https://doc.statsig.com/sdks/client-vs-server
- Unleash: Edge caches and evaluates flags for frontend SDKs. Streaming to Edge is an Enterprise feature. https://docs.getunleash.io/unleash-edge
- Android foreground service types and limits: https://developer.android.com/develop/background-work/services/fgs/service-types , https://developer.android.com/about/versions/15/behavior-changes-15
- FCM priority and Doze: https://android-developers.googleblog.com/2018/09/notifying-your-users-with-fcm.html

---

## 2. Render at scale

**Recommendation: one Starter ($7/month) instance for the relay now, on a Pro workspace only when autoscaling is truly needed. Scale vertically first (Standard, 1 CPU / 2 GB). Go horizontal only past a few thousand concurrent sockets, with Key Value (Valkey 8) pub/sub plus room state in Key Value. Keep release binaries off Render (see bandwidth).**

Plans and prices (workspace plan plus compute per service; new plans since **1 Aug 2026**):

| Workspace | Price | Included outbound bandwidth | Notes |
|---|---|---|---|
| Hobby | $0 | **5 GB** (was 100 GB) | 1 member, up to 25 services, 500 build min |
| Pro | $25/month flat | **25 GB** (was 500 GB) | unlimited members; **autoscaling needs Pro or higher** |
| Scale | $499/month | 1 TB | SSO/SCIM/audit |

Overage is **$0.15/GB**. **Outbound WebSocket messages count toward bandwidth**; inbound and private-network traffic do not.

Instances (third-party trackers; verify on render.com/pricing): Free $0 (512 MB, 0.1 CPU) · Starter $7 (512 MB, 0.5 CPU) · Standard $25 (2 GB, 1 CPU) · Pro $85 (4 GB, 2 CPU) · Pro Plus $175 · Pro Max $225 · Pro Ultra $450 (32 GB, 8 CPU). Billing is prorated by the second.

Free tier: sleeps after **15 minutes** with no inbound traffic and takes about **1 minute** to wake. A workspace gets **750 free hours a month**, then everything is suspended. Messages on an open WebSocket keep it awake, and a new WebSocket connection wakes it. Render may restart it at any time. **Never put the relay or the owner control site on Free:** the first person to open a room waits a minute.

Facts that matter for a realtime service:
- **WebSockets**: Render sets no maximum duration. Use `wss://` (`ws://` gets a 301). All public traffic, upgrades included, arrives on one port (default 10000). **The load balancer sends each new connection to a random instance, with no sticky sessions.** Clients must expect to land somewhere else after a reconnect.
- **Deploys**: zero-downtime for web services, **unless a persistent disk is attached**. A disk also blocks running more than one instance. The new instance must pass health checks. Then traffic switches over, the old instance gets SIGTERM **60 s after cutover**, and SIGKILL after the shutdown delay: 30 s by default, at most **300 s** with `maxShutdownDelaySeconds`. **WebSockets do not survive a deploy.** On SIGTERM, send a `server_restarting` message with a resume token, then close with code 1012 ("service restart"), so clients reconnect at once with jitter and resume (topic 3).
- **Health checks**: an HTTP `GET healthCheckPath` must answer 2xx/3xx within **5 s**. After **15 s** of failing, the instance is taken out of routing; after **60 s**, it is restarted. A deploy is cancelled if new instances are not healthy within **15 min**. Use a cheap `/healthz` that does not touch Key Value. A separate `/readyz` can check dependencies.
- **Scaling**: manual scaling works on every workspace; autoscaling needs Pro. Autoscaling targets CPU% and/or memory%. It scales up at once and scales down after a few minutes. The limit is 100 instances per service (5 on the 8c-64g plans and larger).
- **Key Value**: new instances run Valkey 8 (Redis 7.2-compatible: pub/sub, Streams, Lua, HyperLogLog). Free instances keep no data on disk. Paid instances default to journal + snapshot persistence. The internal URL works only in the same region and is unauthenticated unless you turn auth on. On **1 Oct 2026**, plans of 1 GB and up got 20 to 45% cheaper, and 3 GB and 50 GB plans were added (3 GB allows 3,000 connections). A tracker reports the 256 MB tier capped at about 200 connections (third-party). Each relay instance needs only 2 to 3 connections (one SUBSCRIBE, one command pool).
- **Regions**: a service, its Key Value and private networking must be in the same region. Pick one region near most users. Render has no multi-region active-active for a single service.

**One always-on realtime service** (what it takes): Starter or Standard instance, `healthCheckPath`, graceful SIGTERM handling, `maxShutdownDelaySeconds: 60` to 120 in `render.yaml`, no disk, all state in memory plus a snapshot to Key Value, server pings every 25 to 30 s, and clients that reconnect with backoff plus jitter.

**Bandwidth budget** (watch this): 1,000 idle devices pinged every 30 s, at about 60 to 80 bytes per ping on the wire with TLS framing, is about **5 to 7 GB a month**. That alone uses up Hobby's 5 GB. Options:
- ping every 45 to 60 s when nothing is happening (Render documents no idle timeout, but test it);
- let clients send the pings, since inbound traffic is free and the server's pong is tiny;
- or go to Pro (25 GB).

Also send compact JSON, enable `permessage-deflate` only for chat history pages, and **never serve installers from Render** (one 100 MB download times 50 users is 5 GB).

**Scaling the rooms relay horizontally**
1. On each instance: a `room_id -> set(local sockets)` map, plus one Valkey connection subscribed to `room:{id}` channels for the rooms it has local members in (SUBSCRIBE when the first local member joins, UNSUBSCRIBE when the last one leaves).
2. To handle an event: run a Lua script, or `WATCH`/`MULTI`, against `room:{id}:state` (a hash with `seq`). It checks the role and permission, applies the change, `INCR`s `seq`, `XADD room:{id}:log MAXLEN ~ 500`, and `PUBLISH room:{id}`. One atomic writer per room gives a total order on every instance.
3. Every instance fans out received messages to its local sockets. Pub/sub is fire-and-forget: a subscriber that briefly drops misses messages. Resume therefore reads from the Stream (`XRANGE` after the client's last `seq`), not from pub/sub.
4. Presence: `SET presence:{room}:{member} <instance> EX 60`, refreshed by heartbeats. When a key expires, the member is gone (this drives host handoff, topic 3).
5. Valkey 8 also has sharded pub/sub (`SSUBSCRIBE`). It only matters on a cluster; Render Key Value is a single node, so plain pub/sub is fine.

Python stack: `websockets` 17.3 (asyncio API), `redis` 8.1.0 or `valkey` 6.2.0 (`redis.asyncio` / `valkey.asyncio`), and `uvloop` 0.23 on Linux. A single asyncio process typically holds 10k+ mostly-idle sockets in about 0.5 to 1 GB. Measure; do not assume.

**Load testing**: use **k6** v2.3 (`k6/websockets` module, scripted in JS) for many connections and ramp profiles, from a machine outside Render. Artillery's WebSocket engine is a simpler YAML option. For realistic protocol tests (join, chat, reactions, resume after a forced deploy), write a **custom asyncio script** with the `websockets` client that opens N connections across several processes. Measure p50/p95/p99 fan-out latency (embed send timestamps), memory per 1,000 sockets, CPU at a given message rate, reconnect storms (kill the instance during the test), and Render bandwidth per hour. Raise `ulimit -n` on the load generator, and use several source IPs or machines past about 30k connections (ephemeral port limit per destination).

Links:
- Render pricing: https://render.com/pricing (third-party breakdowns: https://temps.sh/blog/render-pricing-2026 , https://jwatte.com/blog/render-com-platform-review)
- Free instances: https://render.com/docs/free
- WebSockets on Render: https://render.com/docs/websocket
- Deploys and shutdown: https://render.com/docs/deploys
- Health checks: https://render.com/docs/health-checks
- Scaling: https://render.com/docs/scaling
- Key Value: https://render.com/docs/key-value , Valkey FAQ https://render.com/docs/valkey-faq , price cut https://render.com/blog/lower-prices-for-key-value-services
- k6 WebSockets: https://grafana.com/docs/k6/latest/javascript-api/k6-websockets/ ; Artillery WebSocket engine: https://www.artillery.io/docs/reference/engines/websocket

---

## 3. Realtime room sync (Spotify Jam, Discord Listen Along, SharePlay)

**Recommendation: the server holds the room state, and every change is an ordered, versioned event. Clients follow a shared clock with NTP-style offsets and correct drift with small playback-rate nudges, not seeks. Copy Discord's gateway rules for heartbeats, resume and rate limits. Use a host grace period followed by automatic handoff to a co-admin. Spotify Jam simply ends when the host leaves, which is the weak spot to beat.**

What the best do:
- **SharePlay (AVPlaybackCoordinator)** intercepts local rate and time changes and spreads them to the group. A participant that cannot keep up (buffering, an ad, an audio interruption) does not pause everyone. It starts a **suspension** with a reason that others can see, and drops out of the group until it catches up. `suspensionReasonsThatTriggerWaiting` decides which reasons make the group wait. Local interruptions are never sent as group pauses. Copy this exact rule: "my phone call paused me" is not "pause the room".
- **Spotify Jam**: up to 32 people. The host's timeline is the clock. **When the host leaves, the Jam ends for everyone.** Users report Jams closing about 15 to 30 minutes after being left paused.
- **Discord gateway**: each connection gets a `heartbeat_interval`, and the first heartbeat waits `interval × random(0..1)` (jitter spreads the reconnect storm). No ACK between two heartbeats means the connection is a zombie: close it with a code other than 1000/1001 and resume. Resume uses `session_id` plus the last `seq`, and the server **replays missed events in order**, ending with a `RESUMED` event. Limits: **120 events per connection per 60 s** (going over means a disconnect), 4096-byte payloads. Closing with 1000/1001 ends the session; other closes keep it open for a few minutes so it can be resumed.

Design:
- **Clock sync**: the client sends `t0`, the server replies with `t1` (received) and `t2` (sent), and the client records `t3`. Then `offset = ((t1−t0)+(t2−t3))/2` and `rtt = (t3−t0)−(t2−t1)`. Take 5 to 8 samples at join and **keep the one with the lowest RTT**. Re-sample every 30 to 60 s and after each reconnect. Use `performance.now()` (monotonic), never `Date.now()`, for local time. Expect ±5 to 20 ms on a good network.
- **Playback state** is one authoritative object: `{seq, track_id, queue_version, state: playing|paused, position_ms, at_server_ms, rate}`. Every client computes `expected = position_ms + (server_now − at_server_ms) × rate`. Commands (`play`, `pause`, `seek`, `next`, `queue.add`) are *requests*. Only the server's echoed event with a new `seq` changes state. Clients drop any event whose `seq` is not newer than the last one they saw.
- **Start in the future**: for play, seek and next, the server sets `at_server_ms = now + 300 to 500 ms` ("start at") so every client has time to buffer and start together.
- **Drift correction**: if |drift| < 40 ms, do nothing. From 40 to 400 ms, set `audio.playbackRate` to 0.97 to 1.03 (keep `preservesPitch = true`) until it falls under 20 ms. Above about 400 ms to 1 s, do a hard seek. Check every 1 to 2 s. With buffering or rebuffering, show "catching up" (a SharePlay-style suspension) and do not stall the room. With native ExoPlayer (topic 4a), use `setPlaybackParameters(PlaybackParameters(speed))` the same way.
- **Roles and permissions**: owner → co-admin → DJ (may control playback and queue) → listener. Store them as a permission bitmask per role, Discord style: `PLAYBACK`, `QUEUE_ADD`, `QUEUE_REORDER`, `CHAT`, `KICK`, `MANAGE_ROLES`. The server checks every command against it. The client only hides buttons.
- **Host handoff**: when the owner's presence key expires (heartbeat lost), start a **60 to 120 s grace period**. Playback continues from the server state, and members see "Host reconnecting…". If the owner resumes with their token in time, nothing changes. Otherwise promote, in order: the longest-present co-admin, then the longest-present DJ, then the earliest joiner. Announce it as a system message. The owner can also hand off on purpose before leaving. Never end the room only because the host left.
- **Inactivity policy**: room with nobody connected → delete after 10 minutes. Room paused with no commands → after 30 minutes warn ("Room will close in 5 min"), then close. Member with no heartbeat for 60 to 90 s → shown as away; removed after 5 minutes. Cap rooms at about 32 members, like Jam, until load tests show more is safe.
- **Backpressure**: give each socket a bounded send queue (the `websockets` library has `write_limit`/`max_queue`). When it fills, first drop or merge events that do not matter (typing, presence, reactions: keep only the latest per user), never playback or chat. If it stays full for more than 5 to 10 s, close with **1013 (try again later)** and let the client resume. Rate-limit incoming events per connection with a token bucket: about 120 per 60 s overall, as Discord does, chat about 5 per 5 s, reactions about 10 per s, typing 1 per 3 s. Cap frame size at 4 to 16 KB, and never send media through the socket.
- **Reconnect and resume**: on join, the server returns a `resume_token` (random, 128-bit, kept server-side with `{room, member, role}` and a TTL of about 10 minutes). After a drop, the client reconnects (backoff 0.5 s → 30 s with full jitter) and sends `{resume_token, last_seq}`. The server replays from the room Stream (`XRANGE room:{id}:log (last_seq +`). If the gap is too old (trimmed), it sends a full snapshot. A deploy (close 1012) and a network drop both follow this path.
- **Consistent across instances**: one atomic write per room in Key Value (a Lua script: check permission, apply, `INCR seq`, `XADD`, `PUBLISH`), and the snapshot in `room:{id}:state` (topic 2). With one instance, the same code runs on an in-memory store behind the same interface.

Links:
- AVPlaybackCoordinator: https://developer.apple.com/documentation/avfoundation/avplaybackcoordinator ; coordinated playback guide: https://developer.apple.com/documentation/avfoundation/supporting-coordinated-media-playback ; WWDC22 session on interstitials and suspensions: https://developer.apple.com/videos/play/wwdc2022/110380/
- Discord Gateway (heartbeat, resume, limits): https://docs.discord.com/developers/events/gateway
- Spotify Jam launch (32 people): https://techcrunch.com/2023/09/26/spotify-launches-jam-a-real-time-collaborative-playlist-controlled-by-up-to-32-people ; Jam FAQ (host leaving ends it): https://community.spotify.com/t5/FAQs/What-is-a-Spotify-Jam-session/ta-p/5453408
- HTMLMediaElement.playbackRate / preservesPitch: https://developer.mozilla.org/en-US/docs/Web/API/HTMLMediaElement/playbackRate
- WebSocket close codes (1012, 1013): https://www.iana.org/assignments/websocket/websocket.xml#close-code-number

---

## 4. Android

### 4a. Background playback

**Recommendation: move audio out of the WebView into native Media3 ExoPlayer, running inside a `MediaSessionService` (Media3 1.11.1 stable, 10 Sep 2026; 1.12.0-alpha02 on 26 Oct). The Vue UI drives it through a small JS bridge (`play`, `pause`, `seek`, `setQueue`, plus state events back to JS).**

Why: a WebView's `<audio>` has no media session or notification, and does not follow audio focus or "becoming noisy" (headphones unplugged). Its JS timers slow down and its process can be killed once the activity is in the background. Media3 gives you the notification, lock screen, Bluetooth and Android Auto controls, audio focus and the foreground service in one place.

Rules and numbers:
- Manifest: `FOREGROUND_SERVICE` plus `FOREGROUND_SERVICE_MEDIA_PLAYBACK`, the service with `android:foregroundServiceType="mediaPlayback"`, and an intent filter for `androidx.media3.session.MediaSessionService`. Request `POST_NOTIFICATIONS` (Android 13+), or the notification is hidden while the service still runs.
- Media3 starts the foreground service by itself when playback starts and stops it on pause or end. You do not call `startForeground` yourself.
- **Android 12+**: a foreground service cannot be started from the background. Media3 1.10.1 and 1.11.0 fixed several `ForegroundServiceStartNotAllowedException` paths, so stay on 1.11.x or newer. Start playback only from a user action or a media button. 1.11.0 also made `MediaSession` methods strict about which thread calls them, and gives untrusted controllers read-only access by default.
- **Android 15 (target 35+)**: you cannot start `mediaPlayback` from `BOOT_COMPLETED`. **To request audio focus, the app must be the top app or running a foreground service** (otherwise `AUDIOFOCUS_REQUEST_FAILED`). Request focus when starting from the UI, which Media3 does when you pass `setAudioAttributes(attrs, /* handleAudioFocus= */ true)`.
- **Android 16 (target 36)**: predictive back is on, and `onBackPressed` and `KEYCODE_BACK` are no longer delivered. Use `OnBackPressedDispatcher` and forward to the Vue router. On screens 600 dp and wider, orientation and resizability locks are ignored. The Local Network Permission is coming: WebView traffic inherits the app's permission. Loopback `127.0.0.1` is not "local network", but LAN device discovery later would be.
- ExoPlayer settings: `setHandleAudioBecomingNoisy(true)`, `setWakeMode(C.WAKE_MODE_NETWORK)` for streaming, and `setAudioAttributes(USAGE_MEDIA, CONTENT_TYPE_MUSIC)`. It can play `http://127.0.0.1:<port>/...` from the Chaquopy backend: allow cleartext for `127.0.0.1` only in `network_security_config.xml`. While playing, the foreground service also keeps the Python backend and the room socket alive.
- Implement `MediaSession.Callback.onPlaybackResumption` so "resume" from Bluetooth or the system media controls works after the process has died.
- If you must keep WebView audio for now: subclass `SimpleBasePlayer` so it mirrors the WebView player's state into a `MediaSession`, and do not call `WebView.pauseTimers()` in `onPause`. This is a stop-gap only.

### 4b. Edge-to-edge and the chat input above the keyboard

**Recommendation: handle insets in native code. Apply `systemBars | displayCutout | ime` as padding on the WebView's parent, and also push the values into CSS variables. Do not rely on `env(safe-area-inset-*)` alone.**

- With target 36 you **cannot opt out** of edge-to-edge (`windowOptOutEdgeToEdgeEnforcement` is ignored on Android 16). Since Android 15, `setStatusBarColor`/`setNavigationBarColor` do nothing. Paint the bar color in HTML instead.
- `windowSoftInputMode="adjustResize"` is still needed so IME insets get dispatched. In edge-to-edge the window does not shrink by itself, so apply them yourself with `ViewCompat.setOnApplyWindowInsetsListener(container) { insets -> bottom = max(ime.bottom, navBars.bottom) }`.
- When the WebView itself gets shorter, `window.innerHeight`, `visualViewport` and `100dvh` all follow, and a `position: sticky; bottom: 0` composer stays above the keyboard with no JS.
- Also call `evaluateJavascript("document.documentElement.style.setProperty('--sat','${top}px')…")` with the top, bottom, left and right values, and use `padding-top: var(--sat, env(safe-area-inset-top, 0px))`. **Android WebView below version 140 returns wrong `env(safe-area-inset-*)` values** (often 0), which is why Capacitor 8.3+ injects variables too. Add `viewport-fit=cover` to the viewport meta.
- For a smooth keyboard animation, use `WindowInsetsAnimationCompat.Callback`: translate the container during the animation and set the final padding in `onEnd`. Resizing a WebView on every frame stutters.
- VirtualKeyboard API (`navigator.virtualKeyboard.overlaysContent = true` plus `env(keyboard-inset-height)`) is Chromium-only and **not Baseline**. It is not dependable in Android WebView, and WebKitGTK and WKWebView do not have it. Do not build on it. `interactive-widget=resizes-content` in the viewport meta is harmless and helps on Chrome.

### 4c. Downloads that survive process death and network changes

**Recommendation: WorkManager `CoroutineWorker`, one unique work item per track (`enqueueUniqueWork(trackId, KEEP)`), with the `NetworkType.CONNECTED` constraint (or `UNMETERED` when the user chooses Wi-Fi only), exponential backoff, and `setForeground(ForegroundInfo(..., FOREGROUND_SERVICE_TYPE_DATA_SYNC))` for long batches. Resume with HTTP `Range`. Use the system DownloadManager only for the update APK.**

- Downloads that go through the Python backend (resolving the stream, tagging, converting) die with the process, and system DownloadManager cannot run that code. Signed stream URLs also expire. WorkManager re-runs the worker after a kill or reboot. The worker starts the backend (Chaquopy) in-process if needed.
- **Range resume**: write to `track.part`, store `{url, etag/last-modified, bytes}`, and resume with `Range: bytes=N-` plus `If-Range: <etag>`. A `206` means append; a `200` means start over. Re-resolve the URL on a 403 or 410 (expired). Check the size and hash, then rename atomically.
- **Limits**: `dataSync` foreground services get **6 hours per 24 hours** in total when targeting Android 15+. Then `onTimeout()` is called and you must `stopSelf()` within seconds, or the app crashes. The timer resets when the user opens the app. That is plenty for music. Declare `FOREGROUND_SERVICE_DATA_SYNC` and override WorkManager's `SystemForegroundService` in the manifest with `foregroundServiceType="dataSync"`.
- On Android 14+, a **user-initiated data transfer job** (`JobInfo.Builder.setUserInitiated(true)`, `RUN_USER_INITIATED_JOBS`, `setEstimatedNetworkBytes`) is the platform's API for large downloads the user started. It is not under the 6-hour dataSync cap, but WorkManager does not wrap it and the user can stop it from Task Manager. Consider it only for very large "download whole library" jobs on API 34+.
- **DownloadManager** runs in the system process, survives everything and handles network changes. It suits the plain HTTPS **APK update** download (verify the signature and hash afterwards).

### 4d. Self-updating sideloaded app

**Recommendation: keep the `PackageInstaller` session flow with `setRequireUserAction(USER_ACTION_NOT_REQUIRED)` (API 31+). Hold `REQUEST_INSTALL_PACKAGES` and `UPDATE_PACKAGES_WITHOUT_USER_ACTION`, and verify your own signature and hash before committing. Register in the Android Developer Console now, before the 2027 global enforcement.**

- **Silent update conditions** (API 31+): the session asks for no user action; the app being installed targets a recent API level (the threshold rises with each release; target 36 is fine); the installer **is updating itself** or is the installer of record; and it declares `UPDATE_PACKAGES_WITHOUT_USER_ACTION`. Otherwise the user sees one confirmation. Handle `STATUS_PENDING_USER_ACTION` by launching the given intent.
- **Update ownership (Android 14+)**: if a store installed the app with `setRequestUpdateOwnership(true)`, updates from anyone else need the user's confirmation. Do not request ownership yourself unless you want to block other stores.
- **Developer verification**: enforcement started **30 Sep 2026** in Brazil, Indonesia, Singapore and Thailand, and goes **global in 2027** on certified devices.
  - "Unregistered apps can only be installed **or updated** when the advanced flow is enabled or by using ADB." Without registration, Dannify's self-updates will **fail** in those countries.
  - The advanced flow means developer mode, a restart and a **24-hour wait**, then permission for 7 days or for good.
  - A full ADC account costs **$25**: verify your identity, then register the package name and signing key or keys.
  - A free "limited distribution" account covers only up to 20 devices.
  - Register before 2027. Also keep the signing key stable, since a key rotation must be registered as well.
- **Play Protect** scans sideloaded APKs. Do not ask for sensitive permissions (SMS, Accessibility, notification listener) that the "enhanced fraud protection" pilots block. Keep `targetSdk` current.

### 4e. Room links as verified App Links

**Recommendation: `https://<site>/r/<code>` with `android:autoVerify="true"`, and `assetlinks.json` served by the Vercel site.**

- File: `https://<host>/.well-known/assetlinks.json`, with `delegate_permission/common.handle_all_urls`, the package name and **the SHA-256 of your own release signing cert** (add the Play App Signing cert too if you ever ship on Play). It must be HTTPS, return 200, be **served with no redirect** (an apex→www redirect breaks it), use `Content-Type: application/json`, and not be blocked by robots.txt. Every host in the intent filter needs its own file.
- Since Android 12, a failed check is silent: the link just opens the browser. Test with `adb shell pm verify-app-links --re-verify <pkg>` and `adb shell pm get-app-links <pkg>`.
- Android 15+ **Dynamic App Links** let you add path, query and exclude rules inside `assetlinks.json` (`dynamic_app_link_components`), for example to keep `/r/*/preview` in the browser. This is optional.
- Fall back to the web landing page (topic 8), which offers "Open in app" or the download.

Links:
- Media3 background playback: https://developer.android.com/media/media3/session/background-playback ; releases: https://developer.android.com/jetpack/androidx/releases/media3
- Android 15 behavior changes (dataSync 6 h, audio focus, BOOT_COMPLETED, edge-to-edge): https://developer.android.com/about/versions/15/behavior-changes-15
- Android 16 behavior changes (no edge-to-edge opt-out, predictive back, large screens): https://developer.android.com/about/versions/16/behavior-changes-16
- Foreground service types: https://developer.android.com/develop/background-work/services/fgs/service-types
- Chrome/WebView edge-to-edge: https://developer.chrome.com/docs/css-ui/edge-to-edge ; WebView <140 inset bug and the variable-injection fix: https://capawesome.io/blog/capacitor-edge-to-edge-and-safe-areas-guide/
- VirtualKeyboard API: https://developer.chrome.com/docs/web-platform/virtual-keyboard , https://developer.mozilla.org/en-US/docs/Web/API/VirtualKeyboard_API
- User-initiated data transfer: https://developer.android.com/develop/background-work/background-tasks/uidt
- PackageInstaller.SessionParams: https://developer.android.com/reference/android/content/pm/PackageInstaller.SessionParams
- Developer verification: https://support.google.com/android-developer-console/answer/16561738 , FAQ https://developer.android.com/developer-verification/guides/faq , timeline https://www.androidauthority.com/android-sideloading-changes-timeline-3679204/ , 24-hour advanced flow https://thehackernews.com/2026/03/google-adds-24-hour-wait-for-unverified.html
- App Links troubleshooting: https://developer.android.com/training/app-links/troubleshoot

---

## 5. Chat like WhatsApp and Telegram

### 5a. Notifications with inline reply

**Recommendation: on Android, a native `MessagingStyle` notification with a `RemoteInput` reply action. On desktop, `desktop-notifier` 6.2.0 (PyPI) from the Python backend: reply field on Windows and macOS, and on Linux a "Reply" button that opens the chat.**

- **Android**:
  - `NotificationCompat.MessagingStyle(Person me)` with `addMessage(text, time, Person sender)` and `setConversationTitle(roomName)`.
  - Action: `NotificationCompat.Action.Builder(icon, "Reply", pi).addRemoteInput(RemoteInput.Builder("reply").setLabel("Message").build()).setSemanticAction(SEMANTIC_ACTION_REPLY).setShowsUserInterface(false)`.
  - The reply `PendingIntent` must be **`FLAG_MUTABLE`** (Android 12+ requires choosing mutable or immutable explicitly, and RemoteInput needs mutable). Use an explicit intent to a `BroadcastReceiver`.
  - After sending, **post the notification again with your message added**, or the reply spinner never stops.
  - Publish a long-lived conversation shortcut (`ShortcutInfoCompat.setLongLived(true)`, `setShortcutId`) so the room shows in the "Conversations" section and gets priority. `POST_NOTIFICATIONS` is a runtime permission on Android 13+.
  - Notifications arrive only while the process is alive (in a room, or music playing). Use FCM for closed-app delivery, later (topic 1).
- **Windows**: `desktop-notifier` supports `reply_field` (WinRT bridge) and up to 5 buttons. Clicks and replies reach the app only while it runs, which is fine for a running room. For activation after the app is closed, Windows App SDK `AppNotificationManager.Register()` sets up COM activation for unpackaged apps (`AppNotificationBuilder().AddTextBox("reply")`). That is a .NET/C++ route; keep it for later. `windows-toasts` 1.3.1 is a pure-Python alternative with `ToastInputTextBox`.
- **macOS**: `reply_field` is supported (`UNTextInputNotificationAction`). It **needs a signed app bundle** (ad-hoc signing is enough for development).
- **Linux**: `reply_field` is **not supported** through `org.freedesktop.Notifications`. Use buttons (GNOME shows about 3) and a click that focuses the chat.

### 5b. Swipe-to-reply, edit, reactions, stickers, media

- **Swipe-to-reply**: Pointer Events on the bubble with `touch-action: pan-y`, so vertical scroll stays native. Start only after more than 10 px of horizontal movement with |dx| > |dy|. Follow the finger with `transform: translateX`, with rubber-banding past the threshold. **Trigger at about 64 px**, give a haptic tick (Android: JS bridge → `performHapticFeedback(HapticFeedbackConstants.CONFIRM)`) and spring back. On desktop, show a hover "Reply" button, double-click, and keyboard shortcuts (`↑` edits your last message, as Telegram does). The reply quotes `{reply_to_id, snippet}`; tapping the quote scrolls to the original and flashes it.
- **Edit window**: WhatsApp allows **15 minutes** (text only, shown as "Edited", no new notification), then only "delete for everyone" (about 2 days). Telegram allows 48 hours. **Use 15 minutes**, enforced on the server by server timestamps. Admins may delete any message. Send the edit as an event `{id, text, edited_at}`.
- **Reactions**: WhatsApp allows one reaction per person per message, with a quick bar of 6 plus a full picker. Store `{emoji: set(user_id)}` and send changes as small events (merge them under backpressure, topic 3). Animate the pop with a spring.
- **Stickers**: **use animated WebP** as the format: one `<img>`, and it plays in WebView2, Android WebView, WKWebView (macOS 11+) and WebKitGTK.
  - WhatsApp's spec is a good cap: 512×512, static ≤ 100 KB, animated ≤ 500 KB, ≤ 10 s, tray icon 96×96.
  - Telegram's own formats: TGS (gzipped Lottie, 512×512, ≤ 64 KB, ≤ 3 s, 30 to 60 fps) and WebM VP9 with alpha (≤ 256 KB, ≤ 3 s, ≤ 30 fps, no audio).
  - Skip TGS and Lottie for now: they need a renderer (`@lottiefiles/dotlottie-web` 0.81, a WASM/ThorVG renderer of a few hundred KB). VP9 alpha in WKWebView is unreliable.
- **Images**:
  - Compress on the client before upload: `createImageBitmap(file)`, scale to a **long edge of 2048 px** (WhatsApp's normal quality is about 1600 px), then `canvas.convertToBlob({type:'image/webp', quality:0.8})`. **Check the blob's `type`**: Safari/WKWebView may not encode WebP; fall back to `image/jpeg` at 0.82. Re-encoding **strips EXIF and GPS** (privacy).
  - Typical result: 150 to 400 KB. Library option: `browser-image-compression` 2.0.2.
  - Limits: refuse sources above 25 MB; after compression cap at 5 MB; GIFs pass through up to 8 MB.
  - Save `width`, `height` and a ThumbHash (about 25 bytes) in the message, so the list reserves space and shows a blurred preview without layout jumps.
- **Documents**: an allowlist (pdf, txt, zip, audio), **≤ 25 MB** in rooms. Serve with `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`, and never render them inline on the site origin.
- **Where files live**: **not on the relay or Render**, because outbound bandwidth there is 5 to 25 GB a month. The relay hands out a **presigned PUT URL** for Cloudflare R2 (zero egress fees, 10 GB free), checks size and type via the presign conditions, and stores the object key in the message. Set an R2 lifecycle rule to delete room media after 30 days.
- **Viewer**: **PhotoSwipe 5.4.4** gives pinch-zoom, swipe-to-close, keyboard support and lazy full-size loading. It is about 15 KB and has no framework dependency. Send PDFs to the system viewer.

### 5c. Virtualized message list in Vue 3

**Recommendation: `@tanstack/vue-virtual` 3.13.49, which pulls `@tanstack/virtual-core` 3.19.8. Core 3.19.x has the chat options added in May 2026 (I checked that they are in the 3.19.8 build): `anchorTo: 'end'`, `followOnAppend`, `scrollEndThreshold`. Do not hand-make one.**

- Setup:
  - `useVirtualizer({ count, getScrollElement, estimateSize: () => 72, overscan: 10, getItemKey: i => msgs[i].id, anchorTo: 'end', followOnAppend: 'smooth', scrollEndThreshold: 80 })`.
  - Put `:ref="virtualizer.measureElement"` and `:data-index` on each row. Rows are absolutely positioned with `translateY`.
  - Call `scrollToEnd()` on mount, and use `isAtEnd()`/`getDistanceFromEnd()` for a "Jump to latest (3 new)" pill.
- Paging: a cursor API `GET history?before=<msg_id>&limit=50`, triggered when the first visible index is under 10. With end anchoring the view stays put when older messages are prepended. Keep about 1,000 messages in memory and drop the far end.
- Pitfalls:
  - **Keys must be message IDs**, never indexes, or prepends jump.
  - **Do not use `flex-direction: column-reverse`** or flipped transforms.
  - Reserve image space from the stored width and height, or measured heights change after load and the list jumps.
  - Day separators and "new messages" markers are items in the list too.
  - Optimistic messages use a client ID and swap to the server ID when it comes back.
- Alternatives:
  - `virtua` 0.54 (has Vue; reverse infinite scroll is supported, but its README marks the two-way case as "partial").
  - `vue-virtual-scroller` 3.0.5 (`DynamicScroller`; works, but scroll anchoring for prepends is manual).

### 5d. Micro-interactions

- **Motion for Vue (`motion-v` 2.8.0)** gives spring physics, `AnimatePresence` for enter and exit, layout animations (bubbles making room for a reply quote) and gestures (drag for swipe-to-reply). CSS `@starting-style` plus transitions covers simple entrances with no JS. Use the View Transitions API (`document.startViewTransition`, feature-detected) for screen changes.
- Patterns from WhatsApp and Telegram:
  - Send: an optimistic bubble at once, with a clock, then ✓ sent, then ✓✓ delivered/seen.
  - New bubble: slides in from 8 px below with opacity, about 180 ms.
  - Reaction: a scale 1 → 1.25 → 1 spring.
  - Typing: three dots with a 150 ms stagger.
  - Swipe-reply arrow: fades and scales in as the swipe nears the threshold.
  - Long-press: the bubble lifts (scale 1.02 plus a shadow) and the emoji bar springs out.
  - Haptics at commit points.
- Rules: animate only `transform` and `opacity`; keep durations at 150 to 250 ms; honor `prefers-reduced-motion` (replace motion with fades); never animate rows that are off-screen; and have no animation block input.

Links:
- Android conversations and replies: https://developer.android.com/develop/ui/views/notifications/conversations , https://developer.android.com/develop/ui/views/notifications/build-notification#reply-action
- desktop-notifier platform matrix: https://desktop-notifier.readthedocs.io/en/latest/background/platform_support.html ; PyPI: https://pypi.org/project/desktop-notifier/
- Windows App SDK app notifications (unpackaged, text box): https://learn.microsoft.com/en-us/windows/apps/develop/notifications/app-notifications/app-notifications-console
- WhatsApp edit window (15 min): https://techcrunch.com/?p=2546830 , https://getkanal.com/blog/edit-whatsapp-message
- Telegram sticker specs: https://core.telegram.org/stickers , https://core.telegram.org/import-stickers ; WhatsApp sticker spec: https://github.com/WhatsApp/stickers
- TanStack Virtual chat guide: https://tanstack.com/virtual/latest/docs/chat , announcement (25 May 2026): https://tanstack.com/blog/tanstack-virtual-chat
- virtua: https://github.com/inokawa/virtua ; vue-virtual-scroller: https://github.com/Akryum/vue-virtual-scroller
- PhotoSwipe: https://photoswipe.com/ ; ThumbHash: https://evanw.github.io/thumbhash/
- Cloudflare R2 pricing and presigned URLs: https://developers.cloudflare.com/r2/pricing/ , https://developers.cloudflare.com/r2/api/s3/presigned-urls/
- Motion for Vue: https://motion.dev/docs/vue ; View Transitions: https://developer.mozilla.org/en-US/docs/Web/API/View_Transition_API

---

## 6. Device control like Spotify Connect, and accounts

**Recommendation: a cloud device registry plus one persistent "device channel" WebSocket per running app (the same one that carries flag nudges, topic 1). Commands go through the relay with acks. For accounts, use QR-code device pairing with per-device keys: no email, no password, no Google. Add passkeys or email only later, as recovery factors.**

How Spotify Connect works (public docs plus librespot's reverse engineering):
- Every logged-in device keeps a persistent connection to Spotify's cloud and publishes its state, so the account's device list and "now playing" live in the cloud.
- Any client sends commands to the cloud, which routes them to the target device. The public Web API shows the shape: `GET /me/player/devices`, then `PUT /me/player {device_ids:[id], play:true}` to transfer playback.
- Devices on the LAN that are not logged in are found by mDNS/ZeroConf and handed credentials (`addUser`). Only active devices appear in the cloud list.

Design for Dannify:
- **Registry**: Key Value hash `acct:{id}:devices` holds `{device_id: {name, platform, app_version, caps, last_seen}}`. Presence is `SET dev:{id}:online <instance> EX 90`, refreshed by the device channel heartbeat. Now-playing state is pushed on change (merged to at most 1 per second).
- **Commands**: `{cmd_id (UUID), from_device, to_device, action, args, issued_at}`. The relay checks that both devices belong to the same account, forwards the command, and waits up to **5 s** for `{cmd_id, ok|error}`. Targets ignore duplicate `cmd_id`s (idempotent). Use the same per-connection rate limits as rooms.
- **Playback transfer**:
  1. The controller asks the source for a snapshot `{track, position_ms, queue, shuffle, repeat}`.
  2. It sends `transfer` to the target with the snapshot plus `start_at` (server time + 500 ms, using the topic 3 clock).
  3. The target preloads, starts and acks.
  4. Only then is the source told to pause. If the target fails, nothing stops.
- **What each platform allows**:
  - *Android*: reachable only while the process lives, that is with the app open or the `mediaPlayback` service running. An idle phone **cannot be woken without FCM** (topic 1). The device list must show it as "Open Dannify on this phone to control it". LAN discovery (`NsdManager`/mDNS) will fall under the Android 16 Local Network Permission, so stay cloud-only.
  - *Windows/Linux desktop*: free to stay running. Offer "keep running in the tray" (`pystray`) and "start with Windows" so the PC stays a target.
  - *macOS*: stop App Nap from throttling the socket while in the background (`NSProcessInfo.beginActivity`).
- **Security**: commands are allowed only between devices with keys in the same account. The relay authenticates each device channel with a challenge signed by the device key (below), never with a bearer secret stored in the WebView.

**Accounts: the simplest secure design for an app with none**

| Option | Fit for Dannify | Main problem |
|---|---|---|
| **QR device pairing** (WhatsApp/Signal linked devices) | Works on all 4 shells, no PII, no third party, and the app already has QR | Lose every device and the account is gone; needs a recovery code |
| Passkeys | Strong, phishing-proof | **The UI is served from `http://127.0.0.1`, and WebAuthn's RP ID must match the page origin**, so `dannify.app` passkeys cannot be used from the local UI. You would need native bridges: Credential Manager plus `androidx.webkit` ≥ 1.12 WebView support plus Digital Asset Links on Android, `webauthn.dll` on Windows, and Associated Domains on macOS. **WebKitGTK has no WebAuthn**, so no Linux. |
| Email magic links | Familiar, recoverable | Stores emails (PII and a privacy policy), needs an email provider (e.g. Resend's free tier is about 3,000 a month), has deliverability problems, and the link opens a browser, not the app |
| Google sign-in | One tap on Android | Needs Play services (Credential Manager), and desktop needs a loopback OAuth plus PKCE flow (RFC 8252). It ties users to Google, excludes Linux and GMS-free phones, and requires OAuth consent setup |

Pairing design:
- Each install makes a key pair on first run: **ECDSA P-256** in Android Keystore (works on minSdk 24; Ed25519 in Keystore needs API 33+), and Ed25519 on desktop, stored with DPAPI (Windows), Keychain (macOS) or libsecret (Linux).
- The first device creates the account (a random 128-bit ID) on the relay by registering its public key.
- To add a device:
  1. The **new device shows a QR code** `dannify://pair#v1.<pairing_id>.<pubkey_hash>`. The pairing ID is single-use and valid for 2 minutes.
  2. An existing device scans it, and **both screens show the same 6-digit code or 4 emoji**, computed from both public keys. This stops someone relaying a QR code to a victim.
  3. The existing device signs `approve(pairing_id, new_pubkey)`, and the server adds the key.
- Sessions: the device answers a server challenge by signing it and gets a short-lived token (15 minutes). Removing a device deletes its key, and the change takes effect at once.
- Recovery: offer a printable recovery key (128-bit, base32), and later passkeys or email as optional extra factors.
- This is the same mental model as WhatsApp linked devices and Spotify's TV QR login, so users already know it.

Links:
- Spotify Web API devices and transfer: https://developer.spotify.com/documentation/web-api/reference/get-a-users-available-devices , https://developer.spotify.com/documentation/web-api/reference/transfer-a-users-playback ; ZeroConf: https://developer.spotify.com/documentation/commercial-hardware/implementation/guides/zeroconf
- Passkeys in Android WebView (androidx.webkit 1.12+, asset links): https://developer.android.com/identity/sign-in/credential-manager-webview
- WebAuthn RP ID rules: https://www.w3.org/TR/webauthn-3/#rp-id , https://developer.mozilla.org/en-US/docs/Web/API/Web_Authentication_API
- OAuth for native apps (RFC 8252): https://www.rfc-editor.org/rfc/rfc8252 ; device authorization grant (RFC 8628): https://www.rfc-editor.org/rfc/rfc8628
- Android Keystore algorithms: https://developer.android.com/privacy-and-security/keystore#SupportedAlgorithms

---

## 7. Distribution without a single point of failure

**Recommendation: one signed update manifest, published to at least 3 independent origins on different companies and hostnames. Binaries go on GitHub Releases plus Cloudflare R2 (custom domain). Clients check all sources in parallel and accept only a manifest whose signature verifies, that has not expired and that is not a downgrade.**

- **Manifest** (`latest.json`, signed with the offline Ed25519 key, minisign-style detached signature or a signature field over canonical JSON):
  - `version`, `released_at`, `expires_at` (for example +30 days, re-signed by CI or by hand), `min_supported`, `rollout_percent`;
  - and per platform: `{files:[{name, size, sha256}], mirrors:[url1,url2,url3]}`.
  - These are the TUF ideas that matter: **signatures** (no tampering), **an expiry** (freeze attack), **version only goes up** (rollback attack) and **hashes plus sizes** (endless-data attack).
- **Key safety**: ship **two public keys** in the app (current and backup, both kept offline). The manifest may carry a "new key" statement signed by the current key, so a leaked or lost key can be rotated without an emergency release.
- **Client algorithm**:
  1. Fetch the manifest from all sources at once, with a 5 to 8 s timeout each.
  2. Drop any that fail signature, expiry or downgrade checks, and take the highest valid version.
  3. Download from its mirrors in order, using `Range` resume.
  4. Check `size` and `sha256`, then the platform's own signature: Authenticode on Windows, the APK signing cert matching the installed app on Android (`GET_SIGNING_CERTIFICATES`, which the installer also enforces), and minisign for Linux AppImage or tarballs.
  5. Remember the last applied version.
  6. Stage rollouts with the same hash bucket as flags (topic 1), and keep a signed "pause updates" switch.
- **Origins**:
  - **GitHub Releases**: free; up to 2 GiB per asset.
  - **Cloudflare R2 behind your own domain**: 10 GB-month, 1M Class A and 10M Class B operations free each month, then $0.015/GB-month, and **egress is always $0**. Do not use `r2.dev` URLs in production: they are rate-limited.
  - **Render static site**: manifest and switch files only. Bandwidth counts toward the 5 GB (Hobby) or 25 GB (Pro) workspace allowance, and a single installer would use it up.
  - **Vercel**: manifest only (Hobby includes 100 GB Fast Data Transfer, but it is for non-commercial use).
  - Optional fourth: Backblaze B2 (10 GB free, and egress free up to 3× stored data per month; third-party figure).
- **No single DNS point**: hardcode at least 3 hostnames on different providers (e.g. `github.com`, `<you>.onrender.com`, `<custom-domain>`, `<you>.vercel.app`). Losing the custom domain or one account must not stop updates.

Links:
- TUF spec (attacks and roles): https://theupdateframework.github.io/specification/latest/ ; python-tuf: https://github.com/theupdateframework/python-tuf
- minisign: https://jedisct1.github.io/minisign/
- Cloudflare R2 pricing (updated 1 Oct 2026): https://developers.cloudflare.com/r2/pricing/ ; public buckets and custom domains: https://developers.cloudflare.com/r2/buckets/public-buckets/
- GitHub release limits: https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases
- Backblaze B2 pricing: https://www.backblaze.com/cloud-storage/pricing

---

## 8. The website on Vercel

**Recommendation: Astro 7 (7.4.2) with `@astrojs/vue` 7.1.2 for the few interactive parts and `@astrojs/vercel` 11.0.16. Pages are static by default. Only `/r/[code]` renders on demand, so link previews show the room.**

Why Astro over the alternatives:
- **Plain static**: fastest, but you hand-build the layouts, i18n and room pages, and you cannot render link previews server-side.
- **Next.js 16.4**: React (a second UI stack next to Vue), heavier JS, and Vercel-first features you will not need.
- **Nuxt 4.6**: Vue, but SSR by default and more JS shipped for a marketing site.
- **Astro**: ships **zero JS by default**, reuses your Vue components and design tokens as islands (`client:visible`), and has built-in view transitions (`<ClientRouter />`) for app-like navigation. **Astro 7** brings Vite 8 and a Rust compiler, and the Vercel adapter supports per-route `export const prerender = false`.

Pieces:
- **Mega-menu**: follow the WAI-ARIA APG **disclosure navigation** pattern. Use `<button aria-expanded aria-controls>` toggles and do **not** use `role="menu"`, which is for app menus.
  - Open on click. On `(hover: hover)` devices also open on hover, with about 120 ms open delay and 300 ms close delay (hover intent).
  - `Esc` closes the panel and returns focus. The panel closes when focus leaves it.
  - On mobile it becomes accordions in a full-height sheet.
  - Animate with CSS `@starting-style` plus `transition-behavior: allow-discrete`. The Popover API (`popover`, Baseline 2024) gives top-layer and light dismiss for free.
  - It needs about 40 lines of script and no framework.
- **Smooth navigation**: `<ClientRouter />` with `transition:name` on shared elements (logo, artwork). Prefetch on hover/viewport (`prefetch: { defaultStrategy: 'viewport' }`). Honor `prefers-reduced-motion`.
- **Downloads page**:
  - Use `navigator.userAgentData.getHighEntropyValues(['platform','platformVersion','architecture','bitness'])` where it exists (Chromium). That is the only reliable way to tell **Windows on ARM** (`architecture: 'arm'`) and Windows 11 (`platformVersion` major ≥ 13).
  - Fall back to UA parsing on Safari and Firefox.
  - Always show the full list of platforms under the suggested one, with each file's size, version, SHA-256 and signature link, read from the same signed manifest as topic 7, at build time or via a tiny fetch.
- **Room landing pages `/r/[code]`**:
  - Server-render the OG/Twitter tags (room name, now playing, artwork), because WhatsApp, Discord and Telegram link previews do not run JS. Cache with `Cache-Control: s-maxage=30, stale-while-revalidate=300`. Return `404` with `noindex` for unknown codes.
  - **Android**: if the app is installed and the link is verified, App Links open the app before this page loads (topic 4e). So when the page does load, either the app is missing or an in-app browser ignored App Links (Instagram, some Telegram views). Show **"Open in Dannify"** as an `intent://r/CODE#Intent;scheme=https;package=<pkg>;S.browser_fallback_url=<encoded download URL>;end` link, plus the APK download.
  - **Desktop**: try the custom scheme `dannify://room/CODE`, registered by the installers: Windows `HKCU\Software\Classes\dannify`, Linux `.desktop` with `MimeType=x-scheme-handler/dannify`, macOS `CFBundleURLTypes`. If the page is still visible after about 1.5 s (no `blur`/`visibilitychange`), show the download.
  - Never auto-redirect in a loop. Always keep a "Continue in browser" or "copy code" option.
- **`assetlinks.json`**: put it in `public/.well-known/`. Pick **one canonical host** and do not redirect `/.well-known/*`: Vercel's apex↔www domain redirect will break App Links verification for the host that redirects.
- **Small dashboards**: Vue islands (`client:visible`) with uPlot (about 45 KB) or Chart.js 4. Keep owner-only data on the owner control site, and show only public numbers here (live rooms, downloads). Vercel Web Analytics gives 50k events a month on Hobby, with no cookies.
- **Vercel Hobby limits**: 100 GB Fast Data Transfer, 1M CDN requests, 1M function invocations, 4 active CPU-hours, 5,000 image transformations and 100 deployments a day. **Non-commercial use only.** Going over pauses the feature for up to 30 days. Pro costs $20 per seat a month. Keep downloads off Vercel (R2 and GitHub, topic 7) to stay far below the limits.

Links:
- Astro 7 overview: https://astro.build/blog/whats-new-june-2026/ ; view transitions: https://docs.astro.build/en/guides/view-transitions/ ; on-demand rendering: https://docs.astro.build/en/guides/on-demand-rendering/ ; Vercel adapter: https://docs.astro.build/en/guides/integrations-guide/vercel/
- Disclosure navigation pattern: https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/examples/disclosure-navigation/ ; Popover API: https://developer.mozilla.org/en-US/docs/Web/API/Popover_API ; `@starting-style`: https://developer.mozilla.org/en-US/docs/Web/CSS/@starting-style
- User-Agent Client Hints: https://developer.mozilla.org/en-US/docs/Web/API/NavigatorUAData/getHighEntropyValues
- Chrome intents with fallback URL: https://developer.chrome.com/docs/android/intents
- Vercel Hobby plan (updated 14 Sep 2026): https://vercel.com/docs/plans/hobby-plan ; limits: https://vercel.com/docs/limits

---

## 9. Error reporting

**Recommendation: use the official Sentry SDKs on every platform. Send to Sentry's free Developer plan (5,000 errors a month, 1 user) now. Put the DSN, the sample rate and an on/off switch in the signed switch file, so you can move to self-hosted GlitchTip on Render later, or turn reporting off, with no app update.**

- **SDKs**:
  - **Python** (FastAPI backend and the pywebview host, desktop and Chaquopy): `sentry-sdk` 2.73.0 with the FastAPI, asyncio, threading and logging integrations.
  - **Frontend**: `@sentry/vue` 11.9.0, which hooks Vue's `errorHandler`, `window.onerror` and `unhandledrejection`. Upload source maps with `@sentry/vite-plugin`.
  - **Android shell**: `io.sentry:sentry-android`, which catches JVM crashes, **ANRs** and native (NDK) crashes, including ones from the Python runtime.
  - Tag every event with `release=dannify@4.18.0`, `dist=<platform>`, `environment` and the WebView engine and version.
- **"Anything new"**: set alert rules "a new issue is created" and "an issue regresses" (email or a Discord/Slack webhook). Group by fingerprint. Use `release` health to see which version brought a new issue. Add a `/client-errors` breadcrumb when switch-file verification fails (topic 1).
- **Self-host options** (same SDKs, just change the DSN):
  - **GlitchTip**: needs PostgreSQL 14+. Valkey/Redis is optional, and Postgres can be the queue. All-in-one mode (`GLITCHTIP_EMBED_WORKER`) runs in **256 MB minimum, 512 MB recommended**. It includes uptime monitoring and supports Sentry SDK ingest and source maps. On Render: a Starter web service ($7) plus a paid Postgres (Render's free Postgres expires after 30 days).
  - **Bugsink**: a single container that can run on SQLite (MySQL or Postgres optional), the lightest option. With SQLite on a Render disk, though, you lose zero-downtime deploys (topic 2).
  - Pick GlitchTip if you self-host.
- **Volume control** (stays inside 5k a month): `sample_rate` for repeated errors; deduplicate on the client (the same fingerprint at most once per session); `ignore_errors` for known noise (network offline, `ResizeObserver loop`); no performance tracing (`traces_sample_rate=0`) and no session replay.
- **Privacy**:
  - `send_default_pii=False` / `sendDefaultPii: false`, and `include_local_variables=False` in Python.
  - A `before_send` that rewrites user paths (`C:\Users\<name>` → `~`, `/home/<name>` → `~`), removes room codes, resume tokens, pairing IDs and query strings from URLs and breadcrumbs, and drops message text.
  - Turn on "Prevent storing of IP addresses" in the project.
  - Show a first-run notice with an off switch in Settings, list Sentry as a processor in the privacy policy, and keep the data 30 days.
  - Never attach chat contents, file names from the library, or any account data.

Links:
- Sentry pricing (Developer free: 5k errors, 1 user): https://sentry.io/pricing/ (breakdown: https://www.bugsink.com/blog/sentry-pricing-explained/)
- Sentry Python: https://docs.sentry.io/platforms/python/ , FastAPI: https://docs.sentry.io/platforms/python/integrations/fastapi/ ; Vue: https://docs.sentry.io/platforms/javascript/guides/vue/ ; Android: https://docs.sentry.io/platforms/android/ ; data scrubbing: https://docs.sentry.io/platforms/python/data-management/sensitive-data/
- GlitchTip install (Postgres 14+, optional Valkey, 256 to 512 MB): https://glitchtip.com/documentation/install
- Bugsink install: https://www.bugsink.com/docs/installation/
- Render free Postgres expiry: https://render.com/docs/free

---

## Package versions checked (npm/PyPI, 28 Oct 2026)

npm: `@tanstack/vue-virtual` 3.13.49 (core 3.19.8), `virtua` 0.54.0, `vue-virtual-scroller` 3.0.5, `photoswipe` 5.4.4, `motion-v` 2.8.0, `browser-image-compression` 2.0.2, `@lottiefiles/dotlottie-web` 0.81.0, `astro` 7.4.2, `@astrojs/vue` 7.1.2, `@astrojs/vercel` 11.0.16, `next` 16.4.3, `nuxt` 4.6.3, `@sentry/vue` 11.9.0, `artillery` 2.0.34.
PyPI: `websockets` 17.3, `redis` 8.1.0, `valkey` 6.2.0, `uvloop` 0.23.0, `sentry-sdk` 2.73.0, `desktop-notifier` 6.2.0, `windows-toasts` 1.3.1.
Other: k6 v2.3.0 (21 Sep 2026); Media3 1.11.1 stable (10 Sep 2026), 1.12.0-alpha02 (26 Oct 2026).

