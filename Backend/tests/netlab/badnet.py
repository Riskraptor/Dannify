"""The real backend, the real servers, a bad line in between (faultproxy.py).

Not part of the test run: it needs a connection and takes minutes. Run it by
hand after changing how songs are fetched::

    Backend\\.venv\\Scripts\\python.exe Backend\\tests\\netlab\\badnet.py [names...]

Each journey says what it found and whether that is what should happen. A
stand-in for the player reads the stream as a browser does: from the first
byte, and if the stream ends early it asks again from where it stopped, up to
a few times. A song's bytes are compared with a clean copy: a repeat or a jump
anywhere shows up as a different hash.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from faultproxy import FaultProxy  # noqa: E402

BACKEND = HERE.parents[1]
PYTHON = BACKEND / '.venv' / 'Scripts' / 'python.exe'
PORT = int(os.getenv('BADNET_PORT', '8952'))
BASE = f'http://127.0.0.1:{PORT}'

SONGS = [
    'kJQP7kiw5Fk', 'fJ9rUzIMcZQ', 'JGwWNGJdvx8', 'hTWKbfoikeg', '60ItHLz5WEA', 'RgKAFK5djSk', 'CevxZvSJLk8',
    'OPf0YbXqDm0', '09R8_2nJtjg', 'YQHsXMglC9A', 'ktvTqknDobU', 'pRpeEdMmmQ0', 'lp-EO5I60KA', 'nfWlot6h_JM',
    'SlPhMPnQ58k', 'dQw4w9WgXcQ', 'uelHwf8o7_U', 'YykjpeuMNEk', '2Vv-BfVoq4g', 'papuvlVeZg8',
]
QUERIES = iter(f'{word} {n}' for n in range(1000) for word in ('sauti sol', 'nyashinski', 'burna boy', 'tems', 'bien', 'otile brown', 'adele', 'wizkid'))

results: list[tuple[str, bool, str]] = []
references: dict[str, tuple[str, int]] = {}
_song_index = 0


def next_song() -> str:
    global _song_index
    song = SONGS[_song_index % len(SONGS)]
    _song_index += 1
    return song


def check(name: str, ok: bool, detail: str = '') -> bool:
    results.append((name, ok, detail))
    print(f"   {'PASS' if ok else 'FAIL'}  {name}{': ' + detail if detail else ''}", flush=True)
    return ok


class Backend:
    def __init__(self, proxy_port: int) -> None:
        self.data = Path(tempfile.mkdtemp(prefix='dannify-badnet-'))
        self.log_path = self.data.with_suffix('.log')
        self.proxy_port = proxy_port
        self.proc: Optional[subprocess.Popen] = None
        self.health: list[float] = []
        self._stop = threading.Event()

    def start(self) -> float:
        env = dict(os.environ)
        env.update(
            DANNIFY_DATA_DIR=str(self.data),
            HTTPS_PROXY=f'http://127.0.0.1:{self.proxy_port}',
            HTTP_PROXY=f'http://127.0.0.1:{self.proxy_port}',
            NO_PROXY='127.0.0.1,localhost',
            PYTHONUNBUFFERED='1',
            PYTHONIOENCODING='utf-8',
        )
        log = open(self.log_path, 'a', encoding='utf-8')
        started = time.perf_counter()
        self.proc = subprocess.Popen(
            [str(PYTHON), 'main.py', '--port', str(PORT)], cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        while True:
            try:
                if requests.get(f'{BASE}/api/version', timeout=1, proxies={'http': '', 'https': ''}).status_code == 200:
                    break
            except requests.RequestException:
                pass
            if self.proc.poll() is not None:
                raise SystemExit(f'backend ended: {self.proc.returncode}')
            time.sleep(0.05)
        self._stop.clear()
        threading.Thread(target=self._watch_health, daemon=True).start()
        return time.perf_counter() - started

    def _watch_health(self) -> None:
        while not self._stop.is_set():
            at = time.perf_counter()
            try:
                local().get(f'{BASE}/api/health', timeout=10)
                self.health.append((time.perf_counter() - at) * 1000)
            except requests.RequestException:
                self.health.append(10000.0)
            time.sleep(0.5)

    def stop(self) -> None:
        self._stop.set()
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()


_local = threading.local()


def local() -> requests.Session:
    """Asks the backend directly: only what it does goes over the bad line."""

    made = getattr(_local, 'session', None)
    if made is None:
        made = requests.Session()
        made.trust_env = False
        _local.session = made
    return made


def ask(path: str, *, budget: float = 90.0, **params: Any) -> tuple[float, Optional[requests.Response]]:
    started = time.perf_counter()
    try:
        answer = local().get(f'{BASE}{path}', params=params, timeout=budget)
    except requests.RequestException:
        return time.perf_counter() - started, None
    return time.perf_counter() - started, answer


class Listened:
    def __init__(self) -> None:
        self.status: Optional[int] = None
        self.reason = ''
        self.first_byte: Optional[float] = None
        self.total = 0
        self.expected = 0
        self.asks = 0
        self.max_gap = 0.0
        self.digest = ''
        self.gave_up = False
        self.seconds = 0.0


def listen(
    video: str,
    *,
    start: int = 0,
    pace: Optional[float] = None,
    during: Optional[Callable[[int], None]] = None,
    patience: float = 180.0,
    asks: int = 6,
) -> Listened:
    """Reads a song as a player does: asks again from where it stopped when the
    stream ends early. *pace*: at most this many bytes a second. *during* is
    told how much has come after every piece."""

    out = Listened()
    digest = hashlib.sha256()
    began = last = time.perf_counter()
    position = start
    known_end: Optional[int] = None
    while True:
        out.asks += 1
        try:
            resp = local().get(
                f'{BASE}/api/stream', params={'video_id': video},
                headers={'Range': f'bytes={position}-'}, stream=True, timeout=(10, 60),
            )
        except requests.RequestException as exc:
            out.reason = type(exc).__name__
            resp = None
        if resp is not None:
            out.status = resp.status_code
            if resp.status_code >= 400:
                try:
                    out.reason = str(resp.json().get('detail'))
                except ValueError:
                    out.reason = str(resp.status_code)
                resp.close()
                resp = None
        if resp is not None:
            span = resp.headers.get('Content-Range', '')
            if '/' in span:
                known_end = int(span.split('/')[-1])
                out.expected = known_end - start
            try:
                for chunk in resp.iter_content(16 * 1024):
                    now = time.perf_counter()
                    if out.first_byte is None:
                        out.first_byte = now - began
                    out.max_gap = max(out.max_gap, now - last)
                    last = now
                    digest.update(chunk)
                    position += len(chunk)
                    out.total += len(chunk)
                    if during:
                        during(out.total)
                    if pace:
                        ahead = out.total / pace - (time.perf_counter() - began)
                        if ahead > 0:
                            time.sleep(min(ahead, 1.0))
                    if time.perf_counter() - began > patience:
                        break
            except requests.RequestException:
                pass
            finally:
                resp.close()
        if known_end is not None and position >= known_end:
            break
        if out.asks >= asks or time.perf_counter() - began > patience:
            out.gave_up = True
            break
        time.sleep(0.5)
    out.digest = digest.hexdigest()
    out.seconds = time.perf_counter() - began
    return out


def reference(video: str) -> tuple[str, int]:
    """The clean copy, over a line with nothing wrong with it."""

    if video not in references:
        got = listen(video)
        references[video] = (got.digest, got.total)
    return references[video]


def same_song(name: str, video: str, got: Listened) -> None:
    digest, total = reference(video)
    check(
        name,
        got.digest == digest and got.total == total and not got.gave_up,
        f'{got.total}/{total} bytes, identical={got.digest == digest}, asked {got.asks}x, longest wait {got.max_gap:.1f}s',
    )


# ---------------------------------------------------------------------------
# The journeys
# ---------------------------------------------------------------------------


def clean(proxy: FaultProxy) -> None:
    """Nothing wrong: what everything else is measured against."""

    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, only='songs')
    check('search answers', bool(a is not None and a.ok), f'{t * 1000:.0f} ms')
    t, a = ask('/api/home', limit=6)
    check('home answers', bool(a is not None and a.ok and a.json().get('sections')), f'{t * 1000:.0f} ms')
    video = next_song()
    got = listen(video)
    references[video] = (got.digest, got.total)
    check('a whole song', got.total > 100000 and not got.gave_up, f'first byte {got.first_byte * 1000:.0f} ms, {got.total} bytes in {got.seconds:.1f} s')


def slow(proxy: FaultProxy) -> None:
    """A slow, far-away line: 300 ms round trip, 512 kbit/s down, 128 up."""

    proxy.set(delay_ms=150, down_kbit=512, up_kbit=128)
    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, only='songs', budget=20)
    check('search answers', bool(a is not None and a.ok and a.json().get('songs')), f'{t * 1000:.0f} ms')
    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, budget=35)
    check('a whole search answers', bool(a is not None and a.ok), f'{t * 1000:.0f} ms')
    video = next_song()
    proxy.clear()
    reference(video)
    proxy.set(delay_ms=150, down_kbit=512, up_kbit=128)
    # At the pace a song plays, 16 KB a second.
    got = listen(video, pace=40_000)
    check('first sound in good time', (got.first_byte or 99) < 8, f'first byte {(got.first_byte or 99) * 1000:.0f} ms')
    same_song('the song arrives whole', video, got)


def very_slow(proxy: FaultProxy) -> None:
    """A line barely there: 1 s round trip, 64 kbit/s."""

    proxy.set(delay_ms=500, down_kbit=64, up_kbit=32)
    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, only='songs', budget=30)
    fine = a is not None and (a.ok or a.status_code == 503)
    check('search says something in time (the window gives it 15 s)', fine and t <= 16, f'{t:.1f} s, {a.status_code if a is not None else "no answer"}')
    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, budget=40)
    fine = a is not None and (a.ok or a.status_code == 503)
    check('a whole search says something in time (the window gives it 30 s)', fine and t <= 31, f'{t:.1f} s, {a.status_code if a is not None else "no answer"}')
    video = next_song()
    got = listen(video, patience=60, asks=2)
    check('a song starts or says why', got.first_byte is not None or bool(got.reason), f'first byte {got.first_byte}, said {got.reason!r}, {got.total} bytes in {got.seconds:.1f} s')


def dying(proxy: FaultProxy) -> None:
    """The file server's connection dies every 300 KB, all the way through."""

    video = next_song()
    reference(video)
    proxy.set(cut_after=300_000, only='googlevideo')
    got = listen(video)
    same_song('a song cut every 300 KB is heard whole, with nothing said', video, got)
    check('the player never saw a cut', got.asks == 1, f'asked {got.asks}x')


def cut_midway(proxy: FaultProxy) -> None:
    """Every connection cut three times part way, on a paced listen."""

    video = next_song()
    reference(video)
    done = set()

    def during(total: int) -> None:
        for mark in (400_000, 900_000, 1_500_000):
            if total >= mark and mark not in done:
                done.add(mark)
                proxy.cut()

    got = listen(video, during=during)
    same_song('three cuts: heard whole', video, got)
    check('the player never saw a cut', got.asks == 1, f'asked {got.asks}x')


def quiet_short(proxy: FaultProxy) -> None:
    """The line goes quiet for 20 s in the middle of a song, then comes back."""

    video = next_song()
    reference(video)
    armed = {'done': False}

    def during(total: int) -> None:
        if total >= 700_000 and not armed['done']:
            armed['done'] = True
            proxy.set(silent=True)
            threading.Timer(20, lambda: proxy.set(silent=False)).start()

    got = listen(video, during=during)
    same_song('20 s of silence: heard whole', video, got)
    check('it carried on by itself soon after the line came back', got.max_gap < 35, f'longest wait {got.max_gap:.1f} s')


def quiet_long(proxy: FaultProxy) -> None:
    """The line goes quiet for 90 s: longer than anyone holds a connection for."""

    video = next_song()
    reference(video)
    armed = {'done': False}

    def during(total: int) -> None:
        if total >= 700_000 and not armed['done']:
            armed['done'] = True
            proxy.set(silent=True)
            threading.Timer(90, lambda: proxy.set(silent=False)).start()

    got = listen(video, during=during, patience=240, asks=20)
    same_song('90 s of silence: picked up from exactly where it stopped', video, got)


def no_way_out(proxy: FaultProxy) -> None:
    """No connection at all: everything refused at once."""

    # Home first while the line is good, so there is one to keep.
    t, a = ask('/api/home', limit=6)
    proxy.cut()
    proxy.set(refuse=True)
    t, a = ask('/api/net')
    check('the backend knows it is offline', bool(a is not None and a.ok and a.json().get('online') is False), f'{t * 1000:.0f} ms')
    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, only='songs', budget=30)
    check('search says no connection, soon', bool(a is not None and a.status_code == 503) and t < 15, f'{t:.1f} s, {a.status_code if a is not None else None} {a.text[:60] if a is not None else ""}')
    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, budget=40)
    check('a whole search says no connection, soon', bool(a is not None and a.status_code == 503) and t < 25, f'{t:.1f} s, {a.status_code if a is not None else None}')
    t, a = ask('/api/home', limit=6)
    check('Home still answers, at once', bool(a is not None and a.ok and a.json().get('sections')) and t < 1, f'{t * 1000:.0f} ms')
    video = next_song()
    got = listen(video, asks=1, patience=40)
    check('a new song says why, soon', got.first_byte is None and got.reason in ('timeout', 'offline', 'dns') and got.seconds < 25, f'{got.seconds:.1f} s, said {got.reason!r}')
    t, a = ask('/api/stream/check', video_id=video)
    check('the check says the same', bool(a is not None and a.ok and a.json().get('ok') is False), f'{t:.1f} s, {a.text[:60] if a is not None else ""}')
    proxy.clear()
    started = time.perf_counter()
    while time.perf_counter() - started < 20:
        t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, only='songs', budget=15)
        if a is not None and a.ok:
            break
        time.sleep(0.5)
    check('search works again by itself', bool(a is not None and a.ok), f'after {time.perf_counter() - started:.1f} s')
    got = listen(video)
    check('the song plays again by itself', got.total > 100000, f'first byte {(got.first_byte or 0) * 1000:.0f} ms')


def quiet_all(proxy: FaultProxy) -> None:
    """Connected and silent: the worst there is, nothing says no and nothing answers."""

    # Home first while the line is good, so there is one to keep.
    ask('/api/home', limit=6)
    proxy.cut()
    proxy.set(silent=True)
    t, a = ask('/api/net')
    check('the backend knows, in its time limit', bool(a is not None and a.ok and a.json().get('online') is False) and t < 9, f'{t:.1f} s')
    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, only='songs', budget=40)
    check('search says no connection in time (the window gives it 15 s)', bool(a is not None and a.status_code == 503) and t <= 15.5, f'{t:.1f} s, {a.status_code if a is not None else "none"}')
    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, budget=60)
    check('a whole search says no connection in time (the window gives it 30 s)', bool(a is not None and a.status_code == 503) and t <= 30.5, f'{t:.1f} s, {a.status_code if a is not None else "none"}')
    t, a = ask('/api/explore/suggest', q='sau' + str(int(time.time()) % 1000), budget=20)
    check('suggestions never hold anything up', bool(a is not None and a.ok) and t <= 5, f'{t:.1f} s')
    t, a = ask('/api/home', limit=6)
    check('Home still answers, at once', bool(a is not None and a.ok) and t < 1, f'{t * 1000:.0f} ms')
    video = next_song()
    got = listen(video, asks=1, patience=60)
    check('a new song says why in good time', got.first_byte is None and got.reason in ('timeout', 'offline', 'dns') and got.seconds < 30, f'{got.seconds:.1f} s, said {got.reason!r}')
    proxy.clear()
    proxy.cut()
    started = time.perf_counter()
    while time.perf_counter() - started < 30:
        t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, only='songs', budget=15)
        if a is not None and a.ok:
            break
        time.sleep(0.5)
    check('everything comes back by itself', bool(a is not None and a.ok), f'after {time.perf_counter() - started:.1f} s')
    got = listen(video)
    check('the song plays', got.total > 100000, f'first byte {(got.first_byte or 0) * 1000:.0f} ms')


def cdn_only(proxy: FaultProxy) -> None:
    """The file servers silent, the rest fine: asking works, the music does not come."""

    video = next_song()
    proxy.cut()
    proxy.set(silent=True, only='googlevideo')
    got = listen(video, asks=1, patience=60)
    check('says why in good time', got.first_byte is None and bool(got.reason) and got.seconds < 30, f'{got.seconds:.1f} s, said {got.reason!r}')
    t, a = ask('/api/stream/check', video_id=video, budget=30)
    check('the check says why in time (the window gives it 25 s)', bool(a is not None and a.ok and a.json().get('ok') is False) and t < 25, f'{t:.1f} s, {a.text[:50] if a is not None else ""}')
    proxy.clear()
    proxy.cut()
    got = listen(video)
    check('plays once they answer', got.total > 100000, f'first byte {(got.first_byte or 0) * 1000:.0f} ms')


def trickle(proxy: FaultProxy) -> None:
    """A line that never stops and never gets anywhere: 8 kbit/s."""

    proxy.cut()
    proxy.set(down_kbit=8, up_kbit=8)
    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, only='songs', budget=40)
    fine = a is not None and (a.ok or a.status_code == 503)
    check('search says something in time (the window gives it 15 s)', fine and t <= 15.5, f'{t:.1f} s, {a.status_code if a is not None else "none"}')
    proxy.clear()
    proxy.cut()
    t, a = ask('/api/explore/search', q=next(QUERIES), limit=20, only='songs', budget=20)
    check('search is back straight after', bool(a is not None and a.ok), f'{t * 1000:.0f} ms')


JOURNEYS = {
    'clean': clean, 'slow': slow, 'very_slow': very_slow, 'dying': dying, 'cut_midway': cut_midway,
    'quiet_short': quiet_short, 'quiet_long': quiet_long, 'no_way_out': no_way_out, 'quiet_all': quiet_all,
    'cdn_only': cdn_only, 'trickle': trickle,
}


def main() -> int:
    chosen = sys.argv[1:] or list(JOURNEYS)
    proxy = FaultProxy()
    backend = Backend(proxy.port)
    up = backend.start()
    print(f'backend up in {up:.1f} s, through 127.0.0.1:{proxy.port}, data in {backend.data}', flush=True)
    time.sleep(3)
    try:
        for name in chosen:
            journey = JOURNEYS[name]
            print(f'\n== {name}: {journey.__doc__}', flush=True)
            started = time.perf_counter()
            try:
                journey(proxy)
            except Exception as exc:  # noqa: BLE001
                check(f'{name} ran to the end', False, repr(exc))
            finally:
                proxy.clear()
                proxy.cut()
            print(f'   ({time.perf_counter() - started:.0f} s)', flush=True)
            time.sleep(1)
    finally:
        backend.stop()
        proxy.close()
    health = backend.health or [0]
    print(f'\n/api/health while all that went on: median {statistics.median(health):.0f} ms, worst {max(health):.0f} ms, {len(health)} asked')
    bad = [r for r in results if not r[1]]
    print(f'{len(results) - len(bad)} of {len(results)} as they should be')
    for name, _, detail in bad:
        print(f'  FAILED {name}: {detail}')
    (Path(tempfile.gettempdir()) / 'dannify-badnet-last.json').write_text(json.dumps(results, indent=1), encoding='utf-8')
    shutil.rmtree(backend.data, ignore_errors=True)
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
