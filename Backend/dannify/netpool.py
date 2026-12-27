"""One pool of connections to YouTube and its file servers.

The resolver and the stream used to keep a pool each, so the connection made
to prove a song's address was good was thrown away and the song itself paid
for a second secure handshake to the same server, a few hundred milliseconds
on a good line and seconds on a phone's. Now the song starts on the
connection that was just made for it.

A carrier forgets an idle connection without a word, and whatever is sent on
one next waits out its whole time limit. So a connection to a server not
spoken to for a while is let go first, and after any failure the next try
starts on a new one.

Every secure connection used to read the whole list of certificate authorities
again and keep its own copy: about 80 ms each on a PC and more on a phone, ahead
of every new server a song or a search reached, and a megabyte or more held per
connection. They now share one (``share_tls``), read once in the background.

And a device moves: from mobile data onto Wi-Fi, say. A song's address was given
for the network it was asked on, and its server may be one only that network can
reach, so an address from the old network was asked three times over for about
25 s before anyone gave up on it (seen on a real phone). What was kept for the old
network goes as soon as the move is noticed (``check_moved``).
"""

from __future__ import annotations

import socket
import threading
import time
from typing import Callable, Optional
from urllib.parse import urlsplit

import requests
from loguru import logger
from requests.adapters import HTTPAdapter

# Below the carriers' idle limits we have seen (a minute or so).
IDLE_FOR = 45.0

_lock = threading.Lock()
_session: Optional[requests.Session] = None


class _FreshPool(HTTPAdapter):
    """Lets go of what has been idle too long before it can be sent on."""

    def __init__(self) -> None:
        # Songs live on many servers, and each may hold a few connections.
        super().__init__(pool_connections=24, pool_maxsize=64, max_retries=0)
        self._used: dict[str, float] = {}
        self._guard = threading.Lock()

    def mind(self, url: str) -> None:
        """About to speak to *url*'s server: if that has not been done for a
        while, what is idle is let go first."""

        parts = urlsplit(url)
        host = parts.netloc
        now = time.monotonic()
        with self._guard:
            last = self._used.get(host)
            self._used[host] = now
            if len(self._used) > 256:
                self._used = {k: v for k, v in self._used.items() if now - v <= IDLE_FOR}
            stale = last is not None and now - last > IDLE_FOR
        if stale:
            self._let_go(parts.hostname or '')

    def _let_go(self, hostname: str) -> None:
        """The idle connections to one server. Idle ones only: a song being
        played keeps its own. And that server's only: it used to be every
        server's, so a song's server gone quiet threw away the connection to
        YouTube Music that the song's address had just been asked on."""

        pools = self.poolmanager.pools
        for key in list(pools.keys()):
            if getattr(key, 'key_host', None) == hostname:
                try:
                    del pools[key]  # closes what it holds
                except KeyError:
                    pass

    def send(self, request, **kwargs):  # noqa: ANN001, ANN003
        self.mind(request.url)
        return super().send(request, **kwargs)


def session() -> requests.Session:
    """The process's one session for YouTube and its file servers."""

    global _session
    with _lock:
        if _session is None:
            made = requests.Session()
            pool = _FreshPool()
            made.mount('https://', pool)
            made.mount('http://', pool)
            _session = made
        return _session


def connections():  # noqa: ANN201  (urllib3's PoolManager)
    """The connections session() sends on, for YouTube Music's own client to
    send on too (account.py), with tries of its own. It used to keep a pool of
    its own, so a song pressed after a search, or a search after a song, paid
    for a second secure handshake to the very same server after any pause: a
    few hundred milliseconds here, more on a phone."""

    return session().get_adapter('https://music.youtube.com/').poolmanager


def mind(url: str) -> None:
    """Sending on connections() to *url*: idle ones are let go first when its
    server has not been spoken to for a while, whoever spoke to it last."""

    session().get_adapter(url).mind(url)


def drop_idle() -> None:
    """A request failed: the connections kept may be dead too, so the next
    try starts on a new one."""

    with _lock:
        made = _session
    if made is None:
        return
    for adapter in made.adapters.values():
        try:
            adapter.poolmanager.clear()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# Moving to another network
# ---------------------------------------------------------------------------

# Asked at most this often, and this often while a song is being fetched.
_MOVED_GAP = 1.0
_WATCH_EVERY = 2.0

_way_lock = threading.Lock()
_way = ''
_way_asked = -_MOVED_GAP
_moves = 0
_on_moved: list[Callable[[], None]] = []
_watching = 0
_watcher: Optional[threading.Thread] = None


def way_out() -> str:
    """This device's own address on its way to the internet, which changes when
    it moves to another network; '' with none. Nothing is sent: choosing a route
    for a datagram socket only asks the system."""

    found = []
    for family, there in ((socket.AF_INET, '8.8.8.8'), (socket.AF_INET6, '2001:4860:4860::8888')):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as probe:
                probe.connect((there, 53))
                found.append(probe.getsockname()[0])
        except OSError:
            pass
    return '|'.join(found)


def on_moved(then: Callable[[], None]) -> None:
    """*then* is run whenever the device has moved to another network."""

    _on_moved.append(then)


def moves() -> int:
    """How many moves have been noticed: a change means what was asked before is
    from another network."""

    return _moves


def check_moved() -> bool:
    """Whether the device is on another network than when last asked. Having no
    way out for a while is not a move: back on the same network, all still holds."""

    global _way, _way_asked, _moves
    with _way_lock:
        now = time.monotonic()
        if now - _way_asked < _MOVED_GAP:
            return False
        _way_asked = now
        here = way_out()
        moved = bool(_way and here and here != _way)
        if here:
            _way = here
        if moved:
            _moves += 1
    if not moved:
        return False
    logger.info('this device moved to another network: starting afresh')
    drop_idle()
    for then in list(_on_moved):
        try:
            then()
        except Exception:  # noqa: BLE001
            logger.opt(exception=True).debug('after a move to another network')
    return True


def _watch() -> None:
    global _watcher
    while True:
        time.sleep(_WATCH_EVERY)
        with _way_lock:
            if _watching <= 0:
                _watcher = None
                return
        check_moved()


def start_watching() -> None:
    """Until stop_watching, a move is looked for by itself (a song being fetched
    has nothing else to notice it by: its connection just goes silent)."""

    global _watching, _watcher
    with _way_lock:
        _watching += 1
        if _watcher is None:
            _watcher = threading.Thread(target=_watch, name='way-out', daemon=True)
            _watcher.start()


def stop_watching() -> None:
    global _watching
    with _way_lock:
        _watching -= 1


# ---------------------------------------------------------------------------
# One secure context
# ---------------------------------------------------------------------------

_tls_ready = threading.Event()
_tls_shared = False


def share_tls() -> None:
    """Every requests session from now on shares one secure context. The
    certificate authorities are read behind the start, and nothing is sent until
    they are there. Called once, before any session is made."""

    global _tls_shared
    if _tls_shared:
        return
    _tls_shared = True
    import certifi
    from urllib3.util.ssl_ import create_urllib3_context

    context = create_urllib3_context()

    def read() -> None:
        try:
            context.load_verify_locations(cafile=certifi.where())
        finally:
            _tls_ready.set()

    threading.Thread(target=read, name='tls-read', daemon=True).start()

    make_pools = HTTPAdapter.init_poolmanager
    check_certs = HTTPAdapter.cert_verify
    send = HTTPAdapter.send

    def init_poolmanager(self, connections, maxsize, block=False, **kwargs):  # noqa: ANN001, ANN003
        kwargs.setdefault('ssl_context', context)
        return make_pools(self, connections, maxsize, block=block, **kwargs)

    def cert_verify(self, conn, url, verify, cert):  # noqa: ANN001
        check_certs(self, conn, url, verify, cert)
        # The shared context has them already: named here, they would be read again.
        if verify is True:
            conn.ca_certs = None
            conn.ca_cert_dir = None

    def send_when_ready(self, request, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        _tls_ready.wait(10)
        return send(self, request, *args, **kwargs)

    HTTPAdapter.init_poolmanager = init_poolmanager
    HTTPAdapter.cert_verify = cert_verify
    HTTPAdapter.send = send_when_ready


share_tls()

