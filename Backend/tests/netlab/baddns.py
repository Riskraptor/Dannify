"""The network's own lookups broken, everything else real: a request to the music
goes out over HTTPS to the real services resolve.py falls back on, and the song's
own host is then reached by the number they gave.

By hand, like badnet.py::

    Backend\\.venv\\Scripts\\python.exe Backend\\tests\\netlab\\baddns.py
"""

from __future__ import annotations

import ipaddress
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import requests  # noqa: E402

from dannify import resolve  # noqa: E402

URL = 'https://music.youtube.com/sw.js_data'
real = socket.getaddrinfo
resolve.install()


def fetch() -> tuple[float, str]:
    session = requests.Session()
    started = time.perf_counter()
    try:
        answer = session.get(URL, timeout=(8, 8))
        return time.perf_counter() - started, str(answer.status_code)
    except requests.RequestException as exc:
        return time.perf_counter() - started, type(exc).__name__


def scenario(name: str, stand_in, *, clear: bool = True) -> None:
    if clear:
        resolve._known.clear()
    resolve._original = stand_in
    resolve._quiet_until = 0.0
    seconds, said = fetch()
    print(f'{name:58s} {seconds * 1000:7.0f} ms  {said}', flush=True)


def numeric(args) -> bool:
    """A number needs no lookup, broken or not: the real one answers those."""

    try:
        ipaddress.ip_address(str(args[0]).strip('[]'))
        return True
    except ValueError:
        return False


def fails_at_once(*args, **kwargs):
    if numeric(args):
        return real(*args, **kwargs)
    raise socket.gaierror(socket.EAI_NONAME, 'no such name')


def for_a_moment(*args, **kwargs):
    if numeric(args):
        return real(*args, **kwargs)
    raise socket.gaierror(socket.EAI_AGAIN, 'try again')


hang = threading.Event()


def never_answers(*args, **kwargs):
    if numeric(args):
        return real(*args, **kwargs)
    hang.wait(40)
    raise socket.gaierror(socket.EAI_AGAIN, 'gave up')


scenario('lookups work', real)
scenario('lookups fail at once, nothing kept', fails_at_once)
scenario('lookups fail for a moment each time, nothing kept', for_a_moment)
scenario('lookups never answer, nothing kept', never_answers)
scenario('lookups work (the answer is kept)', real)
scenario('lookups never answer, an answer kept', never_answers, clear=False)
scenario('lookups fail at once, an answer kept', fails_at_once, clear=False)
hang.set()
