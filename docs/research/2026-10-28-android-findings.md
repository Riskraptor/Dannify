# Android findings, 2026-10-28 (Galaxy S23 Ultra, Android 16, One UI)

Evidence (logcats, screenshots, install history) was kept outside the repo. The line numbers are for release-5.0 at e67e578.

## 1. Downloads fail or hang once Dannify leaves the screen (most severe)

**What happened:**
- 6 downloads were started, then Home was pressed. All 6 failed within 11–22 s.
- The errors were `Failed to resolve ... ([Errno 7])` for googlevideo.com and www.youtube.com.
- 5 s after Home the system destroyed the app's sockets. From then on every DNS lookup was `isBlocked=true`.
- With the screen off, Samsung's Freecess froze the process about 60 s later. A request in flight then hung for about 15 minutes.
- On screen, the same downloads finish in 12–20 s.

**Root cause:**
- `Downloads.kt` holds only a partial wake lock and a Wi-Fi lock. There is no foreground service.
- Android 16 and Freecess cut a background app's network either way; neither lock helps.
- `WIFI_MODE_FULL_LOW_LATENCY` works only in the foreground with the screen on.
- The update download (a 30–40 MB APK through Python) has no protection at all.

**Fix:**
- Run a `dataSync` foreground service with a progress notification while songs or the update download.
- In yt-dlp, set `retry_sleep_functions` for backoff; today its 10 retries are spent in 0.3 s.

## 2. Backend network calls fail outright or take 10–20 s

**What happened:**
- Carrier DNS often takes 2–5.5 s, and some lookups time out at 6 s. Python sees a timeout as Errno 7.
- There were RemoteDisconnected and SSLEOFError on pooled connections the carrier's NAT64 had killed.
- About 19 sockets sat in CLOSE_WAIT.

**Root cause:**
- `account.py` `_TimeoutSession` has no `HTTPAdapter` retries.
- There is one session per worker thread (up to 32): extra handshakes, and idle sockets the NAT kills.
- The fetches in `updates.py` have no retry.

**Fix:**
- Add `Retry` with backoff to the session.
- Use one shared pool, and drop connections idle for more than about 60 s.
- Retry once on a DNS NODATA/AGAIN failure, and remember the last good answer.
- Retry the update fetches.

## 3. The keyboard covers the newest messages in room chat

**What happened:**
- The WebView resizes correctly.
- But `.rc-list` keeps its `scrollTop` when its height shrinks, so the newest messages end up under the input.
- A smooth `toEnd` fires scroll events mid-animation, which set `atEnd=false`, so later messages stop following.

**Fix:**
- Keep the list pinned with a ResizeObserver.
- Ignore scroll events from programmatic scrolls.

**Blurred send button:** it is `.rc-send:disabled { opacity: .35 }`, the accent at 35% on a dark panel.

## 4. Long chats are slow, and messages are silently lost

**What happened:**
- 330 messages in 55 s produced 202 long tasks: 12.3 s of the main thread, up to 85 ms each.
- The cause is a TransitionGroup over 200 items: a FLIP measurement of every child on each insert.
- The relay drops a message said within `SAY_EVERY` (0.8 s) of the last one, without telling the sender, and the client does not pace its sends.

**Fix:**
- Remove the TransitionGroup and render efficiently.
- The relay answers `too-fast`, and the client paces its sends and keeps the draft.

## 5. Rooms in the background

**What happened:**
- A paused host's foreground service is demoted after 10 minutes, and the network is blocked from then on.
- A hidden page's timers are throttled for minutes.

**Fix:**
- Keep the foreground service while in a room.
- Keep the room's heartbeat alive natively, or wake the page from Kotlin.

## 6. Playback

**What happened:**
- 4.18.0 crashed with `ForegroundServiceDidNotStartInTimeException` in PlaybackService, after a start from the background. It could not be reproduced.
- When the process is killed after a pause, the detached notification stays.
- The system's sticky restart of PlaybackService starts the whole backend with no page, and Play then does nothing.

**Fix:**
- Implement `onPlaybackResumption` from LastPlayed.
- Always post the foreground notification on a media-button start.
- Don't be sticky when idle.

## 7. Hangs at start and after updating

**Root cause:**
- `DannifyApp.kt` runs `Python.start` and `Backend.start` on the main thread for every process start, including the widget broadcast after an update. Up to 141 frames were skipped.
- `Installer.commit` copies the APK on the main thread.
- Backend stalls under downloads: `/api/health` max 2.65 s, because the GIL is taken by yt-dlp, tagging and sealing.

**Fix:**
- Start Python on the backend thread, lazily.
- Move the installer copy off the main thread.

## 8. Updating that "needed" a reinstall

**Evidence:**
- One install failed with `INSTALL_FAILED_NO_MATCHING_ABIS`: the wrong-processor APK had been taken from the release page.
- One self-update failed with -22 (the verifier refused it); a retry worked.
- The certificate and the versionCodes are fine.

**Likely cause:** the failing downloads (1–2) drove the uninstall.

**Fix:**
- Pick the ABI for the user.
- Retry clearly after a -22.

## 9. Artist page

`.hero-float-play` (fixed, right 16px, z 31) sits on top of the title bar's download indicator.

## 10. Lyrics

Timing ignores output latency: about 61 ms on the speaker, and more over Bluetooth. Subtract `baseLatency + outputLatency`.
