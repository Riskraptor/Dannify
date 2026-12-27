"""Dannify's live line to the hub (the rooms relay, rooms/server.py).

Every running Dannify from 5.0 keeps one connection open there. The owner's
switches arrive on it the moment they are published (``push``): the signed
file itself, checked here exactly as one fetched from the live site is
(live.take_pushed), then said applied, so the owner sees how many copies
have it. When the line is down nothing is lost: the quick looks
(live.quick_look) find the same file a little later, and what was taken is
kept on disk for the next start, offline too.

The hub runs on Render's free plan: it sleeps when nobody is connected and
the first copy to come wakes it (up to a minute), and every copy comes back
by itself after it restarts (it closes with 1012). The hub keeps the line
alive with its own pings, so this sends none.

Device control rides on the same line (devices.py). A hub that offers it
says so in its ``hi`` (features()); a copy with a household then joins its
household's route with the proof made from the household's key
(household.route_proof), and joins again whenever the household changes
(rejoin()). What device control sends goes with say_now(): on the line now,
or not at all, so a command never runs later than it was meant to. What
comes back for it (every ``dev*``, ``pair*`` and ``error`` frame) goes to the
listeners given to on_frame(), on this line's own thread, together with
``{'t': 'dev-line', 'up': ...}`` when the line comes up or goes down.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import collections
import json
import os
import random
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional, Union

from loguru import logger

# Waiting before trying again: soon after a restart (1012), otherwise
# growing from BACKOFF_FIRST to BACKOFF_MOST.
BACKOFF_FIRST = 2.0
BACKOFF_MOST = 60.0
# A phone's carrier can drop a connection's incoming half without a word, and
# the app, which can still send, would never hear a pause from the owner or a
# command from another device. So a line quiet for HEARD_WITHIN is asked (a
# ping), and closed and opened again if no answer comes in ASK_WAIT. It has to
# ask: the relay's own pings do not get this far (measured on the live relay
# through Render's network, 2026-11-04: not one in 205 s, while a ping from
# here is answered in about 300 ms), so waiting to hear from it reopened every
# healthy line every few minutes. Asking also keeps the carrier's way open.
HEARD_WITHIN = 60.0
HEARD_CHECK = 15.0
ASK_WAIT = 15.0
# And it says it is alive, to a hub that offers to hear it: a ping is answered
# on the way, so the hub cannot tell a frozen phone from a quiet one otherwise.
ALIVE_EVERY = 60.0
# Asked by check_line(): how long the hub has to answer, and how often to ask.
CHECK_WAIT = 6.0
CHECK_GAP = 8.0
ID_NAME = 'install-id'

_connected = False
_ws: Any = None
_retry_wait: Optional[asyncio.Event] = None
_checked_at = -1000.0
_skew_ms = 0
_thread: Optional[threading.Thread] = None


def connected() -> bool:
    """Whether the line is open now (pushes arrive at once)."""

    return _connected


def install_id(data_dir: Path) -> str:
    """This copy's id on the line: random, made once and kept. It names a
    copy, never a person, and is no device's own identifier."""

    path = Path(data_dir) / ID_NAME
    try:
        text = path.read_text(encoding='ascii').strip()
        if len(text) == 32 and int(text, 16) >= 0:
            return text
    except (OSError, ValueError):
        pass
    made = secrets.token_hex(16)
    try:
        path.write_text(made, encoding='ascii')
    except OSError:
        logger.opt(exception=True).debug('install id not kept')
    return made


# What this copy has to say on the line (lyrics for the owner to look
# over): kept while the line is down, the oldest let go past a few.
_outbox: collections.deque[dict[str, Any]] = collections.deque(maxlen=20)
_wake: Optional[asyncio.Event] = None
_loop: Optional[asyncio.AbstractEventLoop] = None
# What is to go on the open line now (say_now): one for each connection, and
# thrown away with it, so nothing said for one is sent on the next.
_now: Optional[collections.deque[str]] = None
NOW_KEPT = 200
# What the hub offers on this line (its hi), the data folder the household
# is kept in, and who hears the frames for device control.
_features: frozenset[str] = frozenset()
_data_dir: Optional[Path] = None
_listeners: list[Callable[[dict[str, Any]], None]] = []


def say(message: dict[str, Any]) -> None:
    """Send *message* on the line: now while it is open, else once it is."""

    _outbox.append(message)
    loop, wake = _loop, _wake
    if loop is not None and wake is not None:
        try:
            loop.call_soon_threadsafe(wake.set)
        except RuntimeError:
            pass  # the line's loop has ended: sent when it is back


def features() -> frozenset[str]:
    """What the hub offers on the open line (``dev``, ``pair``): from its
    hi; none while the line is down, or from a hub before device control."""

    return _features if _connected else frozenset()


def say_now(message: dict[str, Any]) -> bool:
    """Send *message* on the line if it is open now; whether it went. Never
    kept for later: what is said while the line is down is not sent."""

    box, loop, wake = _now, _loop, _wake
    if not _connected or box is None or loop is None or wake is None:
        return False
    try:
        text = json.dumps(message)
    except (TypeError, ValueError):
        return False
    box.append(text)
    try:
        loop.call_soon_threadsafe(wake.set)
    except RuntimeError:
        return False
    return True


def on_frame(listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
    """Call *listener* with every ``dev*``, ``pair*`` and ``error`` frame the
    hub sends, and with ``dev-line`` when the line comes up or goes down; on
    the line's thread, so it must not wait. What stops it is returned."""

    _listeners.append(listener)

    def off() -> None:
        try:
            _listeners.remove(listener)
        except ValueError:
            pass

    return off


def _tell(frame: dict[str, Any]) -> None:
    for listener in list(_listeners):
        try:
            listener(frame)
        except Exception as exc:  # noqa: BLE001  (one listener never stops the line)
            logger.warning('a device control listener failed: {}', type(exc).__name__)


def _route_frame(data_dir: Path) -> dict[str, Any]:
    """Onto the household's route, or off any (no household now)."""

    from . import household  # noqa: PLC0415

    h = household.load(data_dir)
    if h is None:
        return {'t': 'dev-unsub'}
    return {'t': 'dev-sub', 'v': 1, 'r': household.route_proof(h)}


def rejoin() -> bool:
    """Onto the household's route again (or off it, when this device left):
    after the household changed. Whether it was said."""

    data_dir = _data_dir
    if data_dir is None or 'dev' not in features():
        return False
    return say_now(_route_frame(data_dir))


async def _send_what_waits(ws: Any, wake: asyncio.Event, now: collections.deque[str]) -> None:
    while True:
        while now or _outbox:
            if now:
                await ws.send(now.popleft())  # gone if this fails: never sent later
                continue
            message = _outbox.popleft()
            try:
                await ws.send(json.dumps(message))
            except BaseException:
                _outbox.appendleft(message)  # sent once the line is back
                raise
        wake.clear()
        await wake.wait()


def visit_route(proof: str, box: str) -> int:
    """A device that left says goodbye to those who were off when it did: on
    its old route for a moment on a line of its own, then gone. How many were
    there, or -1 when the hub could not be reached. Blocks."""

    from websockets.asyncio.client import connect

    from . import __version__, control, osenv

    data_dir = _data_dir
    if data_dir is None:
        return -1

    async def go() -> int:
        async with connect(control.room_servers()[0], open_timeout=30, close_timeout=2, ping_interval=None) as ws:
            app = {'id': install_id(data_dir), 'platform': osenv.PLATFORM, 'version': __version__}
            await ws.send(json.dumps({'t': 'hello', 'v': 3, 'app': app}))
            async for text in ws:
                msg = json.loads(text)
                if msg.get('t') == 'hi':
                    await ws.send(json.dumps({'t': 'dev-sub', 'v': 1, 'r': proof}))
                elif msg.get('t') == 'dev-subbed':
                    n = int(msg.get('n') or 0)
                    if n:
                        await ws.send(json.dumps({'t': 'dev', 'b': box}))
                    return n
                elif msg.get('t') == 'error':
                    return -1
        return -1

    try:
        return asyncio.run(asyncio.wait_for(go(), 45))
    except Exception:  # noqa: BLE001 - said again later
        return -1


def _have() -> dict[str, int]:
    from . import live, support

    return {**live.versions(), 'support': support.version()}


def _take(kind: str, raw: bytes, signature: str) -> Optional[int]:
    from . import live, support

    if kind == 'support':
        return support.take_pushed(raw, signature)
    return live.take_pushed(kind, raw, signature)


async def _apply(ws: Any, item: dict[str, Any]) -> None:
    kind = item.get('kind')
    try:
        raw = base64.b64decode(str(item.get('raw') or ''), validate=True)
        signature = base64.b64decode(str(item.get('sig') or ''), validate=True).decode('ascii').strip()
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return
    version = await asyncio.to_thread(_take, str(kind), raw, signature)
    if version is not None:
        await ws.send(json.dumps({'t': 'applied', 'kind': kind, 'version': version}))


def _line_class() -> Any:
    from websockets.asyncio.client import ClientConnection

    class Line(ClientConnection):
        """The connection, noting when it last heard anything (a ping too)."""

        heard = 0.0

        def process_event(self, event: Any) -> None:
            self.heard = time.monotonic()
            super().process_event(event)

    return Line


def now_ms() -> int:
    """The time as the hub keeps it (ms), once it has said, else this
    device's: what devices compare, so a clock that is wrong on one of them
    does not make their messages look old."""

    return int(time.time() * 1000) + _skew_ms


def check_line() -> None:
    """The app came back into sight, or the network changed. A line that
    looks open may have died meanwhile (a phone frozen, a computer asleep, the
    carrier's way in dropped): it is asked at once and opened again if it does
    not answer, and a wait before trying again ends now. From any thread."""

    loop = _loop
    if loop is None:
        return
    try:
        loop.call_soon_threadsafe(_check_on_loop)
    except RuntimeError:
        pass  # closing


def _check_on_loop() -> None:
    global _checked_at
    if _retry_wait is not None:
        _retry_wait.set()
    ws = _ws
    stamp = time.monotonic()
    if ws is None or stamp - _checked_at < CHECK_GAP:
        return
    _checked_at = stamp
    asyncio.ensure_future(_ask(ws))


async def _ask(ws: Any) -> None:
    try:
        await asyncio.wait_for(await ws.ping(), CHECK_WAIT)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - no answer, whatever the reason
        logger.info('hub line: no answer when asked, opening it again')
        transport = getattr(ws, 'transport', None)
        if transport is not None:
            transport.abort()


async def _deaf(ws: Any) -> None:
    """Ask *ws* when it has been quiet for HEARD_WITHIN; let it go if no answer
    comes."""

    alive_at = time.monotonic()
    while True:
        await asyncio.sleep(HEARD_CHECK)
        stamp = time.monotonic()
        if 'alive' in _features and stamp - alive_at >= ALIVE_EVERY:
            alive_at = stamp
            await ws.send('{"t":"alive"}')
        if stamp - ws.heard < HEARD_WITHIN:
            continue
        try:
            await asyncio.wait_for(await ws.ping(), ASK_WAIT)
            ws.heard = time.monotonic()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - no answer, whatever the reason
            logger.info('hub line: no answer in {:.0f} s, opening it again', ASK_WAIT)
            transport = getattr(ws, 'transport', None)
            if transport is not None:
                transport.abort()
            return


async def run(url: Union[str, Callable[[], str]], data_dir: Path, version: str, platform: str, device: str = '') -> None:
    """Keep the line open to the hub at *url* (or what it returns, asked
    again before each try) until cancelled."""

    global _connected, _loop, _wake, _now, _features, _data_dir, _ws, _retry_wait
    from websockets.asyncio.client import connect

    _loop = asyncio.get_running_loop()
    _data_dir = Path(data_dir)

    hello = {'t': 'hello', 'v': 3, 'app': {
        'id': install_id(data_dir), 'platform': platform, 'version': version, 'device': device[:40],
    }}
    backoff = BACKOFF_FIRST
    while True:
        restart = False
        was_up = False
        try:
            target = url() if callable(url) else url
            async with connect(target, open_timeout=30, close_timeout=3, ping_interval=None, max_size=512 * 1024,
                               user_agent_header=f'Dannify/{version}', create_connection=_line_class()) as ws:
                ws.heard = time.monotonic()
                await ws.send(json.dumps({**hello, 'have': await asyncio.to_thread(_have)}))
                wake, now = asyncio.Event(), collections.deque(maxlen=NOW_KEPT)
                _wake, _now, _features = wake, now, frozenset()
                _connected = was_up = True
                _ws = ws
                backoff = BACKOFF_FIRST
                sender = asyncio.create_task(_send_what_waits(ws, wake, now))
                # Its failure is the line's end, seen by _listen too: read here,
                # or asyncio reports it as an error of its own at every lost line.
                sender.add_done_callback(lambda task: task.cancelled() or task.exception())
                deaf = asyncio.create_task(_deaf(ws))
                deaf.add_done_callback(lambda task: task.cancelled() or task.exception())
                try:
                    await _listen(ws)
                finally:
                    sender.cancel()
                    deaf.cancel()
                restart = ws.close_code == 1012
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            restart = getattr(getattr(exc, 'rcvd', None), 'code', None) == 1012
            logger.debug('hub line closed: {}', exc)
        finally:
            _connected = False
            _ws = None
            _now, _features = None, frozenset()
            if was_up:
                _tell({'t': 'dev-line', 'up': False})
        wait = random.uniform(1.0, 5.0) if restart else random.uniform(backoff / 2, backoff)
        backoff = min(backoff * 2, BACKOFF_MOST)
        # Cut short by check_line(): someone is looking, or the network is back.
        _retry_wait = asyncio.Event()
        try:
            await asyncio.wait_for(_retry_wait.wait(), wait)
            backoff = BACKOFF_FIRST
        except asyncio.TimeoutError:
            pass
        finally:
            _retry_wait = None


async def _listen(ws: Any) -> None:
    """What the hub says, until the line closes."""

    global _features, _skew_ms
    async for text in ws:
        try:
            msg = json.loads(text)
        except (ValueError, TypeError, RecursionError):
            continue
        if not isinstance(msg, dict):
            continue
        kind = msg.get('t')
        if kind == 'hi':
            said = msg.get('now')
            if isinstance(said, int) and not isinstance(said, bool) and said > 1_000_000_000_000:
                _skew_ms = said - int(time.time() * 1000)
            offered = msg.get('features')
            _features = frozenset(f for f in offered if isinstance(f, str)) if isinstance(offered, list) else frozenset()
            # Onto the household's route first: the switches can take a while.
            if 'dev' in _features and _data_dir is not None:
                joining = await asyncio.to_thread(_route_frame, _data_dir)
                if joining['t'] == 'dev-sub':
                    await ws.send(json.dumps(joining))
            _tell({'t': 'dev-line', 'up': True, 'features': sorted(_features)})
            for item in msg.get('push') or []:
                if isinstance(item, dict):
                    await _apply(ws, item)
        elif kind == 'push':
            await _apply(ws, msg)
        elif kind == 'lyrics-taken':
            logger.info('lyrics for {} are with the owner for a look', str(msg.get('video_id'))[:11])
        elif isinstance(kind, str) and (kind.startswith('dev') or kind.startswith('pair') or kind == 'error'):
            _tell(msg)


def start(data_dir: Path, version: str, platform: str, device: str = '') -> None:
    """Keep the line open in the background, to the hub the signed file names
    (control.room_servers), for as long as Dannify runs."""

    global _thread
    # DANNIFY_HUB=off keeps it closed (the tests, which never reach the real hub).
    if _thread is not None or os.environ.get('DANNIFY_HUB', '').strip().lower() == 'off':
        return
    from . import control

    def main() -> None:
        try:
            asyncio.run(run(lambda: control.room_servers()[0], Path(data_dir), version, platform, device))
        except Exception:
            logger.opt(exception=True).warning('the hub line stopped')

    _thread = threading.Thread(target=main, name='hub-line', daemon=True)
    _thread.start()
