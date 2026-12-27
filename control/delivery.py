"""Getting a signed control file to every copy, fast.

1. **The feed.** This site serves the newest control file it signed, the
   exact bytes and signature, at ``/feed/control/live.json`` (and
   ``.dsig``), to anyone: it is public by nature (copies read it), and
   signed, so serving it changes nothing about who can say what.
2. **The live host** (LIVE_SITE, a Render static site that copies from 4.18
   read first). Its build takes the newest of three control files: the one
   committed with it, the one it serves now, and this site's feed. After a
   publish this site calls the host's deploy hook (LIVE_DEPLOY_HOOK, a
   secret), then watches the host's ``v.json`` until it serves the new
   version (at most about three minutes). Copies from 4.18 look at
   ``v.json`` every 30 seconds while on screen.
3. **The public mirror** (PUBLIC_MIRROR=1): the same file committed to the
   public repository's ``control`` branch, which copies before 4.18 read,
   through GitHub's cache, within about twenty minutes.

A cold start never goes backwards: the site learns the newest file it
signed from the live host, the public branch and the state repository's
history before it serves the feed or publishes anything.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from . import livefile
from .config import Settings
from .publisher import Build, Changed, PublishError
from .sources import FetchError, Sources

log = logging.getLogger('control')

POLL_EVERY = 5
POLL_FOR = 180
# The live host is asked to build for new approved lyrics at most this often.
REBUILD_EVERY = 60


@dataclass
class Feed:
    raw: bytes = b''
    sig: str = ''
    version: int = 0
    since: float = 0.0

    def put(self, raw: bytes, sig: str, version: int, now: float) -> bool:
        """Serve this one from now on, if it is newer. Whether it is."""

        if version <= self.version:
            return False
        self.raw, self.sig, self.version, self.since = raw, sig, version, now
        return True


@dataclass
class Track:
    """One publish, on its way to every copy."""

    version: int
    message: str
    started: float
    commit: str = ''
    mirror: str = 'off'  # off | done | failed
    mirror_why: str = ''
    hook: str = 'off'  # off | sent | failed
    hook_why: str = ''
    hub: str = 'off'  # off | sent | asleep | failed
    hub_to: int = 0
    hub_why: str = ''
    host: str = 'off'  # off | waiting | live | late
    host_at: float = 0.0
    host_version: int = 0
    steps: list[str] = field(default_factory=list)

    def as_json(self, now: float) -> dict[str, Any]:
        return {
            'version': self.version, 'started': int(self.started), 'now': int(now), 'mirror': self.mirror,
            'mirror_why': self.mirror_why, 'hook': self.hook, 'hook_why': self.hook_why, 'host': self.host,
            'host_at': int(self.host_at) if self.host_at else 0, 'host_version': self.host_version,
            'commit': self.commit, 'hub': self.hub, 'hub_to': self.hub_to,
        }


class Delivery:
    def __init__(self, settings: Settings, sources: Sources, publisher: Any, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, inline: bool = False) -> None:
        self.settings = settings
        self.sources = sources
        self.publisher = publisher
        self.clock = clock
        self.sleep = sleep
        # Tests watch the live host in the same thread, with a clock that moves.
        self.inline = inline
        self.feed = Feed()
        self.tracks: dict[int, Track] = {}
        self.learned = False
        self.learn_missed: list[str] = []
        self._lock = threading.Lock()
        # Builds asked for: when last, and whether one is owed at the end of
        # the minute.
        self.rebuilt_at = -1e9
        self.rebuild_owed = False

    # --- What the site knows at start ------------------------------------------

    def learn(self, extra: Optional[list[tuple[bytes, str]]] = None) -> bool:
        """Find the newest control file this site signed (in a thread).
        Whether a place that would know was reached."""

        raw, sig, version, missed = self.sources.site_control_now(extra)
        if version:
            self.take(raw, sig, version)
        self.learn_missed = missed
        reached = len(missed) < 2 or bool(extra)
        self.learned = self.learned or reached
        if version:
            log.info('the newest control file this site signed is version %d', version)
        return reached

    def take(self, raw: bytes, sig: str, version: int) -> None:
        with self._lock:
            if self.feed.put(raw, sig, version, self.clock()):
                self.sources.remember('control', raw, sig)

    # --- Publishing ---------------------------------------------------------------

    def why_not(self) -> str:
        """'' when a publish can reach copies; else why not, plainly."""

        if self.settings.can_publish:
            return ''
        return ('Publishing is off: the public mirror is off (PUBLIC_MIRROR=0) and there is no LIVE_DEPLOY_HOOK, so a '
                'change would reach no app. Set LIVE_DEPLOY_HOOK (the live host’s deploy hook on Render), or '
                'PUBLIC_MIRROR=1.')

    def _check_live(self, basis_main: int, basis_control: int) -> None:
        """Nothing newer on the live host than what the owner looked at."""

        served = self.sources.live_versions_now()
        if served is None:
            if not self.settings.public_mirror:
                raise PublishError('the live host did not answer, so nothing could be checked; nothing was published. '
                                   'Try again in a minute (it may be waking up)')
            return
        if served.get('control', 0) > basis_control or served.get('base', 0) > basis_main:
            raise Changed()

    def publish(self, raw: bytes, sig: str, version: int, message: str, basis_main: int, basis_control: int,
                build: Build) -> Track:
        """Send one signed file on its way (in a thread). Changed when the
        files moved on meanwhile; PublishError when it reached nobody."""

        why = self.why_not()
        if why:
            raise PublishError(why)
        if not self.learned:
            raise PublishError('this site does not yet know the newest control file (the live host and GitHub did '
                               'not answer at start); nothing was published. Try again in a minute')
        self._check_live(basis_main, basis_control)
        track = Track(version=version, message=message, started=self.clock())
        if self.settings.public_mirror:
            if self.publisher is None:
                track.mirror, track.mirror_why = 'failed', 'no DEPLOY_KEY for the public repository'
            else:
                try:
                    track.commit = self.publisher.publish(build)
                    track.mirror = 'done'
                except PublishError as exc:
                    if 'changed at the same moment' in str(exc) or not self.settings.live_hook:
                        raise
                    track.mirror, track.mirror_why = 'failed', str(exc)
            if track.mirror == 'failed' and not self.settings.live_hook:
                raise PublishError(track.mirror_why)
        # The feed first: the live host's build reads it.
        self.take(raw, sig, version)
        # Then every app on the line, at once.
        self.send_to_hub(track, raw, sig, version)
        if self.settings.live_hook:
            self.send_hook(track)
        with self._lock:
            self.tracks[version] = track
            for old in sorted(self.tracks)[:-10]:
                del self.tracks[old]
        return track

    def send_to_hub(self, track: Track, raw: bytes, sig: str, version: int) -> None:
        """The signed file to every app on the line to the hub (5.0 on): in
        force within a second. The hub runs on the free plan; asleep, it
        has nobody to tell, and takes the file from the live host as it
        wakes."""

        url = self.settings.rooms_url.replace('https://', 'wss://', 1).rstrip('/') + '/ws'
        track.hub, track.hub_to, track.hub_why = self.sources.push(
            url, self.settings.rooms_stats_token, 'control', version, raw, sig)
        log.info('pushed to the hub: %s (%d apps) %s', track.hub, track.hub_to, track.hub_why)

    def send_hook(self, track: Track) -> None:
        """Ask the live host to build again. Its address is a secret: it is
        never said, only whether it answered."""

        self.rebuilt_at = self.clock()
        try:
            status = self.sources.send(self.settings.live_hook)
        except FetchError as exc:
            track.hook, track.hook_why = 'failed', f'no answer ({exc})'
        else:
            if 200 <= status < 300:
                track.hook, track.hook_why = 'sent', ''
            else:
                track.hook, track.hook_why = 'failed', f'it answered HTTP {status}'
        if track.hook == 'failed':
            log.warning('the live host deploy hook did not take it: %s', track.hook_why)
            track.host = 'off'
        else:
            track.host = 'waiting'
            track.host_at = 0.0

    def watch(self, track: Track) -> None:
        """Follow the live host until it serves *track*'s version."""

        if track.host != 'waiting':
            return
        if self.inline:
            self._watch(track)
        else:
            threading.Thread(target=self._watch, args=(track,), name='live-host-watch', daemon=True).start()

    def _watch(self, track: Track) -> None:
        deadline = self.clock() + POLL_FOR
        while True:
            served = self.sources.live_versions_now()
            if served is not None:
                track.host_version = served.get('control', 0)
                if track.host_version >= track.version:
                    track.host, track.host_at = 'live', self.clock()
                    self.sources.forget('files', 'live')
                    log.info('the live host serves version %d', track.version)
                    return
            if self.clock() >= deadline:
                track.host = 'late'
                log.warning('the live host did not serve version %d within %d s', track.version, POLL_FOR)
                return
            self.sleep(POLL_EVERY)

    def resend(self, version: int) -> Optional[Track]:
        """The deploy hook again, for a publish whose build did not come."""

        track = self.tracks.get(version)
        if track is None or not self.settings.live_hook:
            return None
        self.send_hook(track)
        self.watch(track)
        return track

    def rebuild_soon(self) -> str:
        """Ask the live host to build again, for new approved lyrics (its
        build takes the newest lyrics file from this site's feed): at once,
        or at the end of the minute when a build was asked for less than a
        minute ago. 'sent', 'later', 'failed', or 'off' with no deploy hook.
        The hook's address is a secret: never said, only whether it answered."""

        if not self.settings.live_hook:
            return 'off'
        with self._lock:
            wait = self.rebuilt_at + REBUILD_EVERY - self.clock()
            if wait > 0:
                if not self.rebuild_owed:
                    self.rebuild_owed = True
                    if not self.inline:
                        timer = threading.Timer(wait, self.rebuild_owed_now)
                        timer.daemon = True
                        timer.start()
                return 'later'
            self.rebuilt_at = self.clock()
            self.rebuild_owed = False
        try:
            status = self.sources.send(self.settings.live_hook)
        except FetchError as exc:
            log.warning('the live host was not asked to build for the lyrics: no answer (%s)', exc)
            return 'failed'
        if not 200 <= status < 300:
            log.warning('the live host was not asked to build for the lyrics: HTTP %d', status)
            return 'failed'
        log.info('the live host was asked to build for the lyrics')
        return 'sent'

    def rebuild_owed_now(self) -> str:
        """The build owed from within the last minute, if one is."""

        with self._lock:
            if not self.rebuild_owed:
                return 'off'
            self.rebuild_owed = False
        return self.rebuild_soon()

    def latest(self) -> Optional[Track]:
        return self.tracks[max(self.tracks)] if self.tracks else None

    def feed_file(self, signature: bool) -> Optional[tuple[bytes, str]]:
        """(body, media type) of the feed, or None when there is none."""

        if not self.feed.version:
            return None
        if signature:
            return self.feed.sig.encode('ascii', 'replace'), 'text/plain; charset=utf-8'
        return self.feed.raw, 'application/json'


def verify_feed(public: str, raw: bytes, sig: str) -> int:
    return livefile.signed_by(public, raw, sig)
