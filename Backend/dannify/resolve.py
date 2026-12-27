"""Looking names up when the network's own lookups stumble.

On a phone's mobile data a lookup can take seconds and time out now and
then (a carrier's DNS over NAT64), and Python is then told the name has no
address at all ("Errno 7"): one search, one song, one update check failed
for a lookup that would have answered a moment later. So, for every
connection Dannify makes (YouTube Music, the downloads, updates):

* a lookup that failed for a moment is asked once more, shortly after;
* one that still fails, for a name that answered before, gets that last
  answer: the address was right a minute ago and is almost surely right now
  (and if it is not, the connection itself fails, as it would have).

And for the music's own servers only, when the network's lookup has failed or
has gone a few seconds without answering, and nothing is remembered: the name
is asked of Cloudflare's or Google's public lookup service over HTTPS, at the
numbers built in below, because a number needs no lookup of its own. Nobody
else's traffic goes anywhere: only the names below are ever asked, and only
then. The songs still come from Google, over a connection whose certificate
proves it, so a wrong answer can only fail, never stand in for the music.

Nothing changes while lookups work.
"""

from __future__ import annotations

import concurrent.futures as cf
import ipaddress
import socket
import threading
import time
from typing import Any, Optional

# How long a remembered answer may stand in, and how many are kept.
KEEP_FOR = 6 * 3600.0
KEEP_MOST = 256
# A failure that is for a moment (asked once more): EAI_AGAIN, 7 (Android's
# EAI_NODATA, what its resolver says for a timeout) and Windows'
# WSATRY_AGAIN. Not "no such name".
_MOMENTARY = {getattr(socket, 'EAI_AGAIN', -3), 7, 11002}
AGAIN_AFTER = 0.4

# The only names ever asked of the services below: where the music is, and
# nothing else the app talks to.
MUSIC_HOSTS = ('youtube.com', 'googlevideo.com', 'ytimg.com', 'ggpht.com', 'googleusercontent.com')
# Numbers, not names: asking for the address of the lookup service would need
# the very lookups that are failing. Both families, for networks with only one.
LOOKUP_SERVICES = (
    'https://1.1.1.1/dns-query',
    'https://8.8.8.8/resolve',
    'https://[2606:4700:4700::1111]/dns-query',
    'https://[2001:4860:4860::8888]/resolve',
)
# A carrier's lookup can take over five seconds to fail, for every new server.
# Past this it counts as failed for a music host, and carries on behind us.
LOOKUP_BUDGET = 2.5
# With an answer already in hand it gets much less: the address was right
# a little while ago, and a slow private DNS should not be waited on for every
# connection a song makes. Its answer is kept for next time.
KEPT_BUDGET = 0.4
ASK_BUDGET = 4.0
# And when nothing else knew either: a lookup is outside a connection's own time
# limit, so this is what holds up whatever is waiting on it.
LAST_WAIT = 8.0
# When none of the services could be reached there is no way out at all, and
# asking again for every lookup would only add seconds to each failure.
QUIET_AFTER_FAILING = 15.0

_lock = threading.Lock()
_known: dict[tuple[Any, ...], tuple[float, list[Any]]] = {}
_original = socket.getaddrinfo
_installed = False
_quiet_until = 0.0
_unreachable = False


def _key(args: tuple[Any, ...], kwargs: dict[str, Any]) -> tuple[Any, ...]:
    return (*args, *sorted(kwargs.items()))


def _host_of(args: tuple[Any, ...], kwargs: dict[str, Any]) -> str:
    host = args[0] if args else kwargs.get('host')
    if isinstance(host, bytes):
        host = host.decode('ascii', 'ignore')
    return host.rstrip('.').lower() if isinstance(host, str) else ''


def is_music_host(host: str) -> bool:
    return any(host == name or host.endswith('.' + name) for name in MUSIC_HOSTS)


def getaddrinfo(*args: Any, **kwargs: Any) -> list[Any]:
    host = _host_of(args, kwargs)
    music = is_music_host(host)
    key = _key(args, kwargs)
    late: Optional[cf.Future] = _lookup_behind(key, args, kwargs) if music else None
    try:
        found = late.result(timeout=KEPT_BUDGET if _kept(key) else LOOKUP_BUDGET) if late else _original(*args, **kwargs)
    except cf.TimeoutError:
        # Still not answered: what can be said at once, and otherwise a last
        # wait for its answer, since nothing else knows.
        found = _kept(key) or _from_services(host, args, kwargs)
        if found:
            return found
        return late.result(timeout=LAST_WAIT)
    except socket.gaierror as first:
        if first.errno in _MOMENTARY:
            time.sleep(AGAIN_AFTER)
            try:
                found = _original(*args, **kwargs)
            except socket.gaierror:
                pass
            else:
                _remember(key, found)
                return found
        kept = _kept(key)
        if kept:
            return kept
        if music:
            answered = _from_services(host, args, kwargs)
            if answered:
                return answered
        raise
    _remember(key, found)
    return found


def _lookup_behind(key: tuple[Any, ...], args: tuple[Any, ...], kwargs: dict[str, Any]) -> cf.Future:
    """The network's own lookup, on a thread of its own: it cannot be called
    off, and the answer is worth keeping however late it comes."""

    future: cf.Future = cf.Future()

    def run() -> None:
        try:
            found = _original(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001
            future.set_exception(exc)
        else:
            _remember(key, found)
            future.set_result(found)

    threading.Thread(target=run, daemon=True, name='lookup').start()
    return future


def forget() -> None:
    """The device moved to another network: what the old one answered, and that it
    had no way out, say nothing of this one."""

    global _quiet_until, _unreachable
    with _lock:
        _known.clear()
        _quiet_until = 0.0
        _unreachable = False


def _kept(key: tuple[Any, ...]) -> Optional[list[Any]]:
    with _lock:
        kept = _known.get(key)
    if kept and time.monotonic() - kept[0] < KEEP_FOR:
        return list(kept[1])
    return None


def _remember(key: tuple[Any, ...], found: list[Any]) -> None:
    if not found:
        return
    with _lock:
        _known.pop(key, None)
        _known[key] = (time.monotonic(), list(found))
        while len(_known) > KEEP_MOST:
            _known.pop(next(iter(_known)))


# ---------------------------------------------------------------------------
# Asking over HTTPS
# ---------------------------------------------------------------------------


def _ask_service(service: str, name: str, kind: str) -> list[str]:
    """The addresses one service gives for *name*, in JSON over HTTPS."""

    import requests  # noqa: PLC0415

    answer = requests.get(
        service,
        params={'name': name, 'type': kind},
        headers={'accept': 'application/dns-json'},
        timeout=(ASK_BUDGET / 2, ASK_BUDGET),
    )
    answer.raise_for_status()
    wanted = 1 if kind == 'A' else 28
    out = []
    for row in answer.json().get('Answer') or []:
        if row.get('type') != wanted:
            continue
        try:
            out.append(str(ipaddress.ip_address(row.get('data'))))
        except ValueError:
            continue
    return out


def _as_addrinfo(addresses: list[str], args: tuple[Any, ...], kwargs: dict[str, Any]) -> list[Any]:
    """In the shape ``socket.getaddrinfo`` answers in."""

    port = args[1] if len(args) > 1 else kwargs.get('port')
    if isinstance(port, bytes):
        port = port.decode()
    if isinstance(port, str):
        port = int(port) if port.isdigit() else socket.getservbyname(port)
    port = int(port or 0)
    kind = (args[3] if len(args) > 3 else kwargs.get('type')) or socket.SOCK_STREAM
    out = []
    for address in addresses:
        if ':' in address:
            out.append((socket.AF_INET6, kind, socket.IPPROTO_TCP, '', (address, port, 0, 0)))
        else:
            out.append((socket.AF_INET, kind, socket.IPPROTO_TCP, '', (address, port)))
    return out


def _from_services(host: str, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Optional[list[Any]]:
    """Ask the public services, all at once: the first that answers will do."""

    global _quiet_until, _unreachable
    kind = args[3] if len(args) > 3 else kwargs.get('type')
    if kind == socket.SOCK_DGRAM or time.monotonic() < _quiet_until:
        return None
    family = (args[2] if len(args) > 2 else kwargs.get('family')) or socket.AF_UNSPEC
    kinds = {socket.AF_INET: ['A'], socket.AF_INET6: ['AAAA']}.get(family, ['A', 'AAAA'])
    addresses: dict[str, list[str]] = {}
    reached = False

    def ask(service: str, record: str) -> tuple[str, list[str]]:
        return record, _ask_service(service, host, record)

    pool = cf.ThreadPoolExecutor(max_workers=8, thread_name_prefix='lookup-https')
    try:
        jobs = [pool.submit(ask, s, r) for s in LOOKUP_SERVICES for r in kinds]
        try:
            for job in cf.as_completed(jobs, timeout=ASK_BUDGET):
                try:
                    record, found = job.result()
                except Exception:  # noqa: BLE001
                    continue
                reached = True
                if found:
                    addresses.setdefault(record, found)
                    break  # one answer is enough to go on
        except cf.TimeoutError:
            pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    _unreachable = not reached
    if not reached:
        _quiet_until = time.monotonic() + QUIET_AFTER_FAILING
    if not addresses:
        return None
    found = _as_addrinfo(addresses.get('A', []) + addresses.get('AAAA', []), args, kwargs)
    _remember(_key(args, kwargs), found)
    return found


def no_way_out() -> bool:
    """Whether the last look found no lookup service reachable either: no
    connection at all, rather than only the network's lookups failing."""

    return _unreachable


def install() -> None:
    """Every lookup in this process goes through getaddrinfo above (once)."""

    global _installed
    if _installed:
        return
    _installed = True
    socket.getaddrinfo = getaddrinfo
