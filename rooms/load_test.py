"""A load test for the rooms relay (server.py), run on this machine only.

    python load_test.py serve --port 8891 [--affinity 0x1000] [--cpu-cap 0.1]
    python load_test.py run apps rooms slow media recovery --port 8891 [--affinity 0x1000] [--cpu-cap 0.1]

`serve` runs server.py's relay the way it runs on Render, with two changes
for a test that comes from one address. The per-address limits are raised,
because every connection here comes from 127.0.0.1. The live site's files
are not fetched at start. server.py itself is not changed. --affinity pins
the relay to the CPUs in a mask. --cpu-cap holds it to that many cores' worth
of CPU: a hard cap from a Windows job object, and 0.1 is Render's free plan.
On Linux, `run --relay-prefix "systemd-run --user --scope -p CPUQuota=10%"`
gives the same cap as a cgroup quota, the way Render applies it. A
connection closed because its outbox was full is said in the relay's log.

`run` starts a fresh relay that way for each step, or uses one already
running (--url and --pid). It measures:

  apps      N idle app lines (hello v3) held for T seconds: connect time, the
            relay's memory per 1,000 lines and its CPU. Then the owner's
            push, and how long until every app has it.
  rooms     R rooms of M people. The host sends its state every 5 s (a song
            and the next 20), every line pings the clock every 10 s, people
            chat now and then, and once everyone sends a burst at the same
            moment. Measures latency host -> members, messages a second, CPU
            and memory.
  slow      rooms where some members never read, through a busy minute: the
            rest of the room is not held up, and the slow ones are closed
            (1013) instead of their queues growing.
  media     300 KB pictures sent to rooms of 10: upload time, and the bytes
            the room fetches.
  recovery  the relay killed, or restarted (1012), under load: how long
            until 95% of lines are back. Lines come back as the app does. The
            hub line waits 1-5 s after a 1012, otherwise 2 s doubling to
            120 s. A room line makes a wake GET every 2.5 s, then retries
            after 1, 2, 4, 8, 15 s.

The clients run in worker processes (--workers), kept off the relay's CPUs.
Results are printed and written as JSON (--out). Needs only websockets; uses
psutil if it is there, else the system's own calls.

It refuses any address but this machine's: never aim it at the live relay.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import collections
import ctypes
import json
import logging
import math
import multiprocessing as mp
import os
import random
import signal
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

HERE = Path(__file__).resolve().parent
TOKEN_ENV = 'ROOMS_STATS_TOKEN'
LOCAL_HOSTS = {'127.0.0.1', 'localhost', '::1'}
# Every connection in a test comes from this machine's one address: these
# per-address limits would stop it long before the relay itself is busy.
RAISED = {
    'MAX_PER_ADDRESS': 1_000_000, 'NEW_PER_MINUTE': 1_000_000, 'JOIN_LIMIT': 1_000_000,
    'CREATE_LIMIT': 1_000_000, 'FAIL_LIMIT': 1_000_000, 'BUSY_FAILS': 1_000_000,
}
ID_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-'
WORDS = ('love night city fire summer heart dance river gold blue time light road dream wild home rain '
         'stars ocean money young forever crazy sweet midnight sunday paradise').split()
BURST_WINDOW = 15.0
LINES = ('haha this one', 'turn it up!!', 'who sings this?', 'next one is mine', 'wait what',
         'ok this is a vibe', 'skip pls', 'love this song so much', 'brb', 'this takes me back',
         'the bass on this', 'add the remix after', 'lol', 'yesss', 'play it again later')


# --- Numbers -------------------------------------------------------------------------

def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo = math.floor(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summary(values: list[float], digits: int = 1) -> dict[str, Any]:
    """n, p50, p95, p99 and max of *values*."""

    if not values:
        return {'n': 0}
    return {'n': len(values), **{f'p{p}': round(pct(values, p), digits) for p in (50, 95, 99)},
            'max': round(max(values), digits)}


def short(s: dict[str, Any]) -> str:
    if not s.get('n'):
        return '-'
    return f"p50 {s['p50']} / p95 {s['p95']} / p99 {s['p99']} / max {s['max']} (n={s['n']})"


# --- This machine: CPUs, a CPU cap, another process's CPU and memory ------------------------

_kept: list[Any] = []


class _Pmc(ctypes.Structure):
    _fields_ = [('cb', ctypes.c_uint32), ('PageFaultCount', ctypes.c_uint32)] + [
        (name, ctypes.c_size_t) for name in (
            'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage', 'QuotaPagedPoolUsage',
            'QuotaPeakNonPagedPoolUsage', 'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage',
            'PrivateUsage')]


def _kernel32() -> Any:
    from ctypes import wintypes

    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.c_void_p] * 4
    k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    return k


def cpus_of(mask: int) -> list[int]:
    return [i for i in range(mask.bit_length()) if mask >> i & 1]


def pin(mask: int) -> None:
    """Run this process only on the CPUs in *mask*."""

    if not mask:
        return
    if hasattr(os, 'sched_setaffinity'):
        os.sched_setaffinity(0, set(cpus_of(mask)))
    elif os.name == 'nt':
        k = _kernel32()
        if not k.SetProcessAffinityMask(k.GetCurrentProcess(), mask):
            raise OSError(ctypes.get_last_error(), 'SetProcessAffinityMask')


def clients_mask(relay_mask: int) -> int:
    """Every CPU but the relay's and their hyperthread siblings."""

    if not relay_mask:
        return 0
    every = (1 << (os.cpu_count() or 1)) - 1
    taken = 0
    for cpu in cpus_of(relay_mask):
        taken |= 1 << cpu | 1 << (cpu ^ 1)
    return every & ~taken or every


def cap_cpu(cores: float) -> None:
    """Hold this process to *cores* of CPU, the way a container's quota
    does: a Windows job object's hard cap on its share of all CPUs."""

    if os.name != 'nt':
        raise SystemExit('--cpu-cap is for Windows; on Linux give run --relay-prefix '
                         '"systemd-run --user --scope -p CPUQuota=10%" instead')
    from ctypes import wintypes

    class Rate(ctypes.Structure):
        _fields_ = [('flags', wintypes.DWORD), ('rate', wintypes.DWORD)]

    k = _kernel32()
    job = k.CreateJobObjectW(None, None)
    rate = Rate(0x1 | 0x4, max(1, round(cores / (os.cpu_count() or 1) * 10000)))  # enable, hard cap
    if not (job and k.SetInformationJobObject(job, 15, ctypes.byref(rate), ctypes.sizeof(rate))
            and k.AssignProcessToJobObject(job, k.GetCurrentProcess())):
        raise OSError(ctypes.get_last_error(), 'CPU cap')
    _kept.append(job)


class ProcStats:
    """CPU seconds and memory of another process. On Windows the memory is
    its private bytes: the working set is trimmed by the system whenever it
    likes, which makes it useless here. Elsewhere it is the RSS."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self._ps = None
        try:
            import psutil  # type: ignore

            self._ps = psutil.Process(pid)
        except Exception:
            pass
        if self._ps is None and os.name == 'nt':
            self._k = _kernel32()
            self._h = self._k.OpenProcess(0x1000 | 0x0010, False, pid)  # query (limited), read memory
            if not self._h:
                raise OSError(ctypes.get_last_error(), f'cannot open process {pid}')

    def sample(self) -> tuple[float, int]:
        if self._ps is not None:
            times, memory = self._ps.cpu_times(), self._ps.memory_info()
            return times.user + times.system, getattr(memory, 'private', memory.rss)
        if os.name == 'nt':
            ft = [ctypes.c_ulonglong() for _ in range(4)]
            if not self._k.GetProcessTimes(self._h, *(ctypes.byref(f) for f in ft)):
                raise OSError(ctypes.get_last_error(), 'GetProcessTimes')
            pmc = _Pmc()
            pmc.cb = ctypes.sizeof(pmc)
            self._k.K32GetProcessMemoryInfo(self._h, ctypes.byref(pmc), pmc.cb)
            return (ft[2].value + ft[3].value) / 1e7, int(pmc.PrivateUsage)
        with open(f'/proc/{self.pid}/stat') as f:
            fields = f.read().rsplit(')', 1)[1].split()
        return ((int(fields[11]) + int(fields[12])) / os.sysconf('SC_CLK_TCK'),
                int(fields[21]) * os.sysconf('SC_PAGE_SIZE'))


class Sampler:
    """The relay's CPU and memory every half second, read by time window."""

    def __init__(self, pid: int) -> None:
        self.stats = ProcStats(pid)
        self.rows: list[tuple[float, float, int]] = []
        self.task: Optional[asyncio.Task] = None

    def start(self) -> 'Sampler':
        self.task = asyncio.get_running_loop().create_task(self._run())
        return self

    async def _run(self) -> None:
        while True:
            try:
                cpu, rss = self.stats.sample()
            except Exception:
                return
            self.rows.append((time.time(), cpu, rss))
            await asyncio.sleep(0.5)

    def stop(self) -> None:
        if self.task:
            self.task.cancel()

    def now(self) -> tuple[float, float, int]:
        cpu, rss = self.stats.sample()
        row = (time.time(), cpu, rss)
        self.rows.append(row)
        return row

    def window(self, t1: float, t2: float) -> dict[str, Any]:
        """CPU (% of one core: average, and the busiest 2 s) and memory (MB:
        most, and at the end) between *t1* and *t2*."""

        rows = sorted(r for r in self.rows if t1 - 0.6 <= r[0] <= t2 + 0.6)
        if len(rows) < 2:
            return {}
        first, last = rows[0], rows[-1]
        peak = 0.0
        j = 0
        for i, row in enumerate(rows):
            j = max(j, i + 1)
            while j < len(rows) and rows[j][0] - row[0] < 2.0:
                j += 1
            if j < len(rows):
                peak = max(peak, (rows[j][1] - row[1]) / (rows[j][0] - row[0]))
        return {
            'cpu_avg': round((last[1] - first[1]) / (last[0] - first[0]) * 100, 1),
            'cpu_peak_2s': round(peak * 100, 1),
            'cpu_seconds': round(last[1] - first[1], 2),
            'rss_max_mb': round(max(r[2] for r in rows) / 2**20, 1),
            'rss_end_mb': round(last[2] / 2**20, 1),
        }


# --- The relay, run for a test (`serve`) ----------------------------------------------

def serve_command(args: argparse.Namespace) -> None:
    pin(args.affinity)
    if args.cpu_cap:
        cap_cpu(args.cpu_cap)
    sys.path.insert(0, str(HERE))
    import server

    for name, value in RAISED.items():
        setattr(server, name, value)
    if args.max_connections:
        server.MAX_CONNECTIONS = args.max_connections
    for name in args.patch or ():
        PATCHES[name](server)
    # Said in the log (and nothing else changed): a connection closed
    # because its outbox was full, so a test can count them.
    close_now = server.Outbox._close_now

    def logged_close_now(self: Any, code: int, reason: str) -> None:
        server.log.info('outbox closing a connection: %d %s', code, reason)
        close_now(self, code, reason)

    server.Outbox._close_now = logged_close_now
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    logging.getLogger('websockets.server').addFilter(server._QuietProbes())
    asyncio.run(relay_main(server, args))


async def relay_main(server: Any, args: argparse.Namespace) -> None:
    """server.main, without the live site's files, and stopped gracefully
    (1012 to everyone) by a stop file or Ctrl+Break as by SIGTERM on Render."""

    relay = server.Relay()
    sweeper = asyncio.create_task(relay.sweep())
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in ('SIGINT', 'SIGBREAK', 'SIGTERM'):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
            except (ValueError, OSError):
                pass

    async def watch() -> None:
        while not stop.is_set():
            if args.stop_file and os.path.exists(args.stop_file):
                stop.set()
            await asyncio.sleep(0.2)

    watcher = asyncio.create_task(watch())
    async with server.serve(relay.handle, args.host, args.port, process_request=relay.process_request,
                            max_size=server.MAX_MESSAGE, ping_interval=server.PING_EVERY,
                            ping_timeout=server.PING_WAIT, compression=None) as srv:
        server.log.info('load-test relay on port %d, pid %d, limits per address raised', args.port, os.getpid())
        if args.pid_file:
            Path(args.pid_file).write_text(str(os.getpid()))
        await stop.wait()
        server.log.info('going down: telling everyone to come back')
        await relay.shutdown()
        srv.close()
    sweeper.cancel()
    watcher.cancel()


def _patch_fanout(server: Any) -> None:
    """An experiment, not server.py: a message going to a room is made into
    JSON once, and put in each member's outbox without a task for each."""

    def text_of(message: dict[str, Any]) -> str:
        return json.dumps(message, ensure_ascii=False)

    async def broadcast(self: Any, room: Any, message: dict[str, Any], skip: Any = None, v: int = 1) -> None:
        text, droppable = text_of(message), message.get('t') in server.DROPPABLE
        for m in room.members.values():
            if m.id != skip and m.v >= v and m.ws is not None:
                box = self.outboxes.get(m.ws)
                if box is not None:
                    box.put(text, droppable=droppable)

    async def broadcast_split(self: Any, room: Any, new: dict[str, Any], old: dict[str, Any]) -> None:
        texts = {True: text_of(new), False: text_of(old)}
        for m in room.members.values():
            box = self.outboxes.get(m.ws) if m.ws is not None else None
            if box is not None:
                box.put(texts[m.v >= 3])

    server.Relay.broadcast = broadcast
    server.Relay.broadcast_split = broadcast_split


PATCHES = {'fanout': _patch_fanout}


class Relay:
    """A relay of our own: `serve` in a process of its own, started, stopped
    (1012 to everyone) or killed from here."""

    def __init__(self, args: argparse.Namespace, label: str) -> None:
        self.args, self.label = args, label
        self.port = args.port
        self.proc: Optional[subprocess.Popen] = None
        self.pid = 0
        logs = Path(args.log_dir)
        logs.mkdir(parents=True, exist_ok=True)
        self.stop_file = logs / f'stop-{self.port}'
        self.pid_file = logs / f'pid-{self.port}'
        self.log_path = logs / f'relay-{label}.log'

    @property
    def url(self) -> str:
        return f'ws://127.0.0.1:{self.port}/ws'

    def start(self) -> float:
        """Start it; the time it answered its first health check."""

        for path in (self.stop_file, self.pid_file):
            path.unlink(missing_ok=True)
        cmd = [sys.executable, str(Path(__file__).resolve()), 'serve', '--port', str(self.port),
               '--stop-file', str(self.stop_file), '--pid-file', str(self.pid_file)]
        if self.args.affinity:
            cmd += ['--affinity', hex(self.args.affinity)]
        if self.args.cpu_cap:
            cmd += ['--cpu-cap', str(self.args.cpu_cap)]
        for name in self.args.patch or ():
            cmd += ['--patch', name]
        if self.args.relay_prefix:
            import shlex

            cmd = shlex.split(self.args.relay_prefix) + cmd
        env = {**os.environ, TOKEN_ENV: self.args.token}
        log = open(self.log_path, 'ab')
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
        self.proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        log.close()
        until = time.time() + 60
        while time.time() < until:
            if self.proc.poll() is not None:
                raise RuntimeError(f'the relay stopped at once: see {self.log_path}')
            if self.pid_file.exists() and healthy(self.port):
                self.pid = int(self.pid_file.read_text())
                return time.time()
            time.sleep(0.05)
        raise RuntimeError('the relay did not start')

    def stop(self) -> None:
        """Gracefully: every line is told to come back (1012)."""

        if self.proc is None:
            return
        self.stop_file.write_text('stop')
        try:
            self.proc.wait(30)
        except subprocess.TimeoutExpired:
            self.kill()
        self.proc = None

    def kill(self) -> None:
        """At once, as a crash: no line is told anything."""

        if self.proc is None:
            return
        try:
            os.kill(self.pid, signal.SIGTERM if os.name == 'nt' else signal.SIGKILL)  # TerminateProcess
        except OSError:
            pass
        try:
            self.proc.wait(30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.proc = None


def healthy(port: int) -> bool:
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=1) as answer:
            return answer.status == 200
    except Exception:
        return False


# --- Lines to the relay -------------------------------------------------------------------

def dumps(msg: dict[str, Any]) -> str:
    return json.dumps(msg, separators=(',', ':'))  # as the app's JSON.stringify sends it


def open_line(url: str, **extra: Any) -> Any:
    from websockets.asyncio.client import connect

    return connect(url, ping_interval=None, open_timeout=90, close_timeout=2, max_size=8 * 2**20,
                   compression=None, user_agent_header='Dannify/5.0.0 (load test)', **extra)


def host_port(url: str) -> tuple[str, int]:
    parts = urllib.parse.urlsplit(url)
    return parts.hostname or '127.0.0.1', parts.port or 80


async def http_get(host: str, port: int, path: str, timeout: float = 30.0) -> tuple[int, int, int, float]:
    """A plain GET (a room's wake call, a picture): status, bytes in all,
    bytes of body, and milliseconds to the last byte."""

    started = time.perf_counter()
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    try:
        writer.write(f'GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUser-Agent: Dannify/5.0.0 (load test)\r\n'
                     f'Connection: close\r\n\r\n'.encode())
        await writer.drain()
        data = await asyncio.wait_for(reader.read(), timeout)
    finally:
        writer.close()
    head, _, body = data.partition(b'\r\n\r\n')
    status = int(head.split(b' ', 2)[1]) if head.startswith(b'HTTP/') else 0
    return status, len(data), len(body), (time.perf_counter() - started) * 1000


def hello(n: int) -> dict[str, Any]:
    return {'t': 'hello', 'v': 3, 'have': {'control': 0, 'base': 0, 'support': 0}, 'app': {
        'id': f'{n:032x}', 'platform': ('windows', 'android', 'linux', 'macos')[n % 4],
        'version': '5.0.0', 'device': 'Load test'}}


def a_track(rng: random.Random) -> dict[str, Any]:
    vid = ''.join(rng.choice(ID_CHARS) for _ in range(11))
    if rng.random() < 0.5:
        cover = 'https://lh3.googleusercontent.com/' + ''.join(
            rng.choice(ID_CHARS) for _ in range(rng.randint(80, 110))) + '=w544-h544-l90-rj'
    else:
        cover = f'https://i.ytimg.com/vi/{vid}/hqdefault.jpg'
    words = lambda lo, hi: ' '.join(rng.choice(WORDS).title() for _ in range(rng.randint(lo, hi)))  # noqa: E731
    return {'id': vid, 'title': words(2, 5), 'artist': words(1, 3), 'album': words(1, 4), 'cover': cover,
            'duration': rng.randint(150, 330)}


def state_message(tracks: list[dict[str, Any]], rev: int) -> dict[str, Any]:
    """The host's state as the app sends it: the song and up to 20 next.
    Its place in the song carries the time it was sent (seconds of the
    day), for the latency on arrival."""

    now = time.time()
    return {'t': 'state', 'state': {'track': tracks[0], 'playing': True, 'pos': now % 86400,
                                    'at': int(now * 1000), 'rate': 1, 'queue': tracks[1:], 'rev': rev}}


def chat_text(tag: str, rng: random.Random) -> str:
    return f'{tag}{time.time():.6f} {rng.choice(LINES)}'


async def sleep_until(at: float) -> None:
    wait = at - time.time()
    if wait > 0:
        await asyncio.sleep(wait)


# --- Worker processes ----------------------------------------------------------------------

class Link:
    """A worker's end of its pipe to the parent."""

    def __init__(self, conn: Any) -> None:
        self.conn = conn

    def put(self, kind: str, data: Any = None) -> None:
        self.conn.send((kind, data))

    async def get(self) -> tuple[str, Any]:
        return await asyncio.to_thread(self.conn.recv)


def _recv(conn: Any, timeout: float) -> Any:
    if not conn.poll(timeout):
        raise TimeoutError('a worker said nothing')
    return conn.recv()


class Workers:
    """Client processes, each with a part of the lines."""

    def __init__(self, kind: str, specs: list[dict[str, Any]]) -> None:
        ctx = mp.get_context('spawn')
        self.links: list[Any] = []
        self.procs: list[Any] = []
        for spec in specs:
            mine, theirs = ctx.Pipe()
            proc = ctx.Process(target=_worker_entry, args=(kind, spec, theirs), daemon=True)
            proc.start()
            self.links.append(mine)
            self.procs.append(proc)

    async def expect(self, kind: str, timeout: float = 900) -> list[Any]:
        async def one(conn: Any) -> Any:
            while True:
                got, data = await asyncio.to_thread(_recv, conn, timeout)
                if got == 'error':
                    raise RuntimeError(f'a worker failed:\n{data}')
                if got == kind:
                    return data

        return list(await asyncio.gather(*(one(c) for c in self.links)))

    def tell(self, kind: str, data: Any = None) -> None:
        for conn in self.links:
            conn.send((kind, data))

    def end(self) -> None:
        for proc in self.procs:
            proc.join(20)
            if proc.is_alive():
                proc.kill()


def _worker_entry(kind: str, spec: dict[str, Any], conn: Any) -> None:
    try:
        pin(spec.get('affinity') or 0)
        asyncio.run(WORKERS[kind](spec, Link(conn)))
    except Exception:
        import traceback

        conn.send(('error', traceback.format_exc()))


def split(n: int, parts: int) -> list[int]:
    return [n // parts + (1 if i < n % parts else 0) for i in range(parts)]


# --- Apps: idle lines and the owner's push -------------------------------------------------

class _FrameCount(logging.Handler):
    """Counts the keepalive pings a sample of lines hears (websockets' frame log)."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.pings: list[float] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage().startswith('< PING'):
            self.pings.append(time.time())


async def apps_worker(spec: dict[str, Any], link: Link) -> None:
    from websockets.exceptions import ConnectionClosed

    lines: list[Any] = []
    readers: list[asyncio.Task] = []
    connect_ms: list[float] = []
    failed: collections.Counter = collections.Counter()
    pushes: dict[int, list[float]] = collections.defaultdict(list)
    push_bytes: list[int] = []
    closed: collections.Counter = collections.Counter()
    sizes: dict[str, int] = {}
    frames = _FrameCount()
    closing = False

    async def read(ws: Any) -> None:
        try:
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get('t') == 'push':
                    pushes[msg['version']].append(time.time())
                    push_bytes.append(len(raw))
                    await ws.send(dumps({'t': 'applied', 'kind': msg['kind'], 'version': msg['version']}))
        except ConnectionClosed as exc:
            if not closing:
                closed[str(exc.rcvd.code if exc.rcvd else 1006)] += 1

    async def one(i: int, at: float) -> None:
        await sleep_until(at)
        started = time.perf_counter()
        extra: dict[str, Any] = {}
        if spec['index'] == 0 and i < 3:
            logger = logging.getLogger(f'loadtest.frames.{i}')
            logger.setLevel(logging.DEBUG)
            logger.propagate = False
            logger.addHandler(frames)
            extra['logger'] = logger
        try:
            ws = await open_line(spec['url'], **extra)
            message = dumps(hello(spec['first'] + i))
            sizes['hello'] = len(message)
            await ws.send(message)
            while True:
                raw = await asyncio.wait_for(ws.recv(), 90)
                if json.loads(raw).get('t') == 'hi':
                    sizes['hi'] = len(raw)
                    break
        except Exception as exc:
            failed[type(exc).__name__] += 1
            return
        connect_ms.append((time.perf_counter() - started) * 1000)
        lines.append(ws)
        readers.append(asyncio.create_task(read(ws)))

    link.put('up')
    while True:
        kind, data = await link.get()
        if kind == 'connect':
            n, rate, step, offset = spec['n'], data['rate'], spec['workers'], spec['index']
            await asyncio.gather(*(one(i, data['at'] + (i * step + offset) / rate) for i in range(n)))
            link.put('connected', {'connect_ms': connect_ms, 'failed': dict(failed), 'open': len(lines)})
        elif kind == 'report':
            link.put('report', {'pushes': dict(pushes), 'push_bytes': push_bytes[:3], 'closed': dict(closed),
                                'open': sum(1 for ws in lines if ws.close_code is None), 'sizes': sizes,
                                'pings': frames.pings})
        elif kind == 'close':
            closing = True
            await asyncio.gather(*(ws.close() for ws in lines), return_exceptions=True)
            link.put('closed')
            return


def control_file(version: int, size: int = 2048) -> bytes:
    """A control file about the size of a full one (switches, limits, a notice)."""

    body: dict[str, Any] = {
        'version': version,
        'switches': {name: True for name in ('rooms', 'lyrics', 'downloads', 'radio', 'recap', 'chat', 'media')},
        'notice': {'id': f'n{version}', 'text': 'A short note from the owner for every copy. ' * 3,
                   'link': 'https://dannify-live.onrender.com/notes'},
        'room_servers': ['wss://dannify-relay.onrender.com/ws'],
    }
    raw = json.dumps(body).encode()
    pad = max(0, size - len(raw) - 12)
    body['pad'] = 'x' * pad
    return json.dumps(body).encode()


class Owner:
    """The owner's site on the line: says who it is, then pushes."""

    def __init__(self, url: str, token: str) -> None:
        self.url, self.token = url, token
        self.ws: Any = None

    async def open(self) -> None:
        self.ws = await open_line(self.url)
        await self.ws.send(dumps({'t': 'owner', 'token': self.token}))
        while True:
            msg = json.loads(await asyncio.wait_for(self.ws.recv(), 30))
            if msg.get('t') == 'owner':
                if not msg.get('ok'):
                    raise RuntimeError('the relay did not take the owner token')
                return

    async def push(self, version: int, size: int) -> tuple[float, float, int, int]:
        """Push a control file: (sent at, answered at, apps it went to, bytes)."""

        raw = base64.b64encode(control_file(version, size)).decode()
        sig = base64.b64encode(b'S' * 128 + b'\n').decode()
        message = dumps({'t': 'push', 'kind': 'control', 'version': version, 'raw': raw, 'sig': sig})
        sent = time.time()
        await self.ws.send(message)
        while True:
            msg = json.loads(await asyncio.wait_for(self.ws.recv(), 120))
            if msg.get('t') == 'pushed':
                return sent, time.time(), msg['to'], len(message)
            if msg.get('t') == 'error':
                raise RuntimeError(f'push refused: {msg}')

    async def close(self) -> None:
        if self.ws is not None:
            await self.ws.close()


async def scenario_apps(args: argparse.Namespace, n: int) -> dict[str, Any]:
    relay, url, pid = await relay_for(args, f'apps-{n}')
    sampler = Sampler(pid).start()
    await asyncio.sleep(2)
    base = sampler.now()
    workers = Workers('apps', [{'url': url, 'n': k, 'first': 1_000_000 * i, 'index': i, 'workers': args.workers,
                                'affinity': args.client_affinity} for i, k in enumerate(split(n, args.workers))])
    try:
        await workers.expect('up')
        start = time.time() + 0.5
        workers.tell('connect', {'at': start, 'rate': args.rate})
        got = await workers.expect('connected')
        connected = time.time()
        connect_ms = [ms for g in got for ms in g['connect_ms']]
        failed: collections.Counter = collections.Counter()
        for g in got:
            failed.update(g['failed'])
        await sleep_until(connected + args.hold)
        held = sampler.now()
        owner = Owner(url, args.token)
        await owner.open()
        rounds = []
        for version in range(1, args.pushes + 1):
            sent, answered, to, size = await owner.push(version, args.push_size)
            rounds.append({'version': version, 'sent': sent, 'answered': answered, 'to': to, 'bytes': size})
            await asyncio.sleep(3)
        pushed_until = time.time()
        workers.tell('report')
        reports = await workers.expect('report')
        await owner.close()
        fan = []
        for r in rounds:
            times = [t for rep in reports for t in rep['pushes'].get(r['version'], [])]
            lat = [(t - r['sent']) * 1000 for t in times]
            fan.append({**summary(lat), 'reached': len(times), 'to': r['to'],
                        'relay_said_sent_ms': round((r['answered'] - r['sent']) * 1000, 1)})
        all_fan = [(t - r['sent']) * 1000 for r in rounds for rep in reports for t in rep['pushes'].get(r['version'], [])]
        pings = sorted(t for rep in reports for t in rep['pings'])
        closed: collections.Counter = collections.Counter()
        for rep in reports:
            closed.update(rep['closed'])
        connect_window = sampler.window(start, connected)
        hold_window = sampler.window(connected + 2, held[0])
        push_window = sampler.window(rounds[0]['sent'] - 0.5, pushed_until)
        rss_per_1000 = (held[2] - base[2]) / max(1, n) * 1000 / 2**20
        result = {
            'n': n, 'connected': sum(g['open'] for g in got), 'failed': dict(failed),
            'connect_ms': summary(connect_ms), 'connect_seconds': round(connected - start, 1),
            'rss_base_mb': round(base[2] / 2**20, 1), 'rss_held_mb': round(held[2] / 2**20, 1),
            'rss_mb_per_1000': round(rss_per_1000, 1),
            'cpu_connect': connect_window, 'cpu_hold': hold_window, 'cpu_push': push_window,
            'push_fanout_ms': summary(all_fan), 'push_rounds': fan,
            'push_bytes_each': rounds[0]['bytes'], 'closed_while_held': dict(closed),
            'still_open': sum(rep['open'] for rep in reports),
            'sample_pings_heard': len(pings), 'sizes': reports[0]['sizes'],
        }
        workers.tell('close')
        await workers.expect('closed')
        return result
    finally:
        workers.end()
        sampler.stop()
        if relay:
            relay.stop()


# --- Rooms ------------------------------------------------------------------------------------

class Recorder:
    """What one worker's lines heard, and when."""

    def __init__(self) -> None:
        self.lat: dict[str, list[float]] = collections.defaultdict(list)
        self.burst_recv: list[float] = []
        self.per_sec: collections.Counter = collections.Counter()
        self.got = 0
        self.sent = 0
        self.bytes = 0
        self.guest_bytes: collections.Counter = collections.Counter()
        self.errors: collections.Counter = collections.Counter()
        self.closes: collections.Counter = collections.Counter()
        self.setup: dict[str, list[float]] = collections.defaultdict(list)
        self.sched: dict[str, Any] = {}

    def phase(self, t: float) -> str:
        """When something was sent: in the busy minute, in the 15 s from
        the burst (which it may have waited behind), after that, or
        steady (before any of them)."""

        if not self.sched or t < self.sched['start']:
            return 'setup'
        busy, burst = self.sched.get('busy'), self.sched.get('burst')
        if busy and busy[0] <= t < busy[1]:
            return 'busy'
        if burst and t >= burst:
            return 'burst' if t < burst + BURST_WINDOW else 'after'
        return 'steady'

    def export(self) -> dict[str, Any]:
        return {'lat': dict(self.lat), 'burst_recv': self.burst_recv, 'per_sec': dict(self.per_sec),
                'got': self.got, 'sent': self.sent, 'bytes': self.bytes, 'guest_bytes': dict(self.guest_bytes),
                'errors': dict(self.errors), 'closes': dict(self.closes), 'setup': dict(self.setup)}


class Room:
    def __init__(self, index: int) -> None:
        self.index = index
        self.code = ''
        self.lines: list['Line'] = []
        self.slow_ids: set[str] = set()
        self.away_at: dict[str, float] = {}

    @property
    def kind(self) -> str:
        return 'with-slow' if self.slow_ids else 'plain'


class Line:
    """One device in a room. A slow one reads its welcome and nothing
    after: a small receive buffer, and the client library's flow control
    holding it at one frame."""

    def __init__(self, rec: Recorder, room: Room, name: str, role: str, url: str) -> None:
        self.rec, self.room, self.name, self.role, self.url = rec, room, name, role, url
        self.ws: Any = None
        self.id = ''
        self.pings: dict[int, float] = {}
        self.ping_n = 0
        self.closing = False
        self.reader: Optional[asyncio.Task] = None

    async def open(self) -> None:
        if self.role == 'slow':
            host, port = host_port(self.url)
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            sock.setblocking(False)
            await asyncio.get_running_loop().sock_connect(sock, (host, port))
            self.ws = await open_line(self.url, sock=sock, max_queue=1)
        else:
            self.ws = await open_line(self.url)

    async def send(self, msg: dict[str, Any]) -> None:
        await self.ws.send(dumps(msg))
        self.rec.sent += 1

    async def come_in(self, msg: dict[str, Any], read: bool = True) -> dict[str, Any]:
        started = time.perf_counter()
        await self.open()
        await self.send(msg)
        while True:
            got = json.loads(await asyncio.wait_for(self.ws.recv(), 120))
            if got.get('t') == 'room':
                self.id = got['you']['id']
                self.rec.setup[msg['t']].append((time.perf_counter() - started) * 1000)
                if read and self.role != 'slow':
                    self.reader = asyncio.create_task(self.read())
                return got
            if got.get('t') == 'error':
                raise RuntimeError(f'{msg["t"]} refused: {got}')

    async def ping(self) -> None:
        self.ping_n += 1
        self.pings[self.ping_n] = time.perf_counter()
        await self.send({'t': 'ping', 'c': self.ping_n})

    async def say(self, tag: str, rng: random.Random) -> None:
        await self.send({'t': 'say', 'text': chat_text(tag, rng)})

    async def read(self) -> None:
        from websockets.exceptions import ConnectionClosed

        rec, room = self.rec, self.room
        try:
            async for raw in self.ws:
                now = time.time()
                rec.got += 1
                rec.per_sec[int(now)] += 1
                rec.bytes += len(raw)
                msg = json.loads(raw)
                t = msg.get('t')
                if self.role == 'guest' and rec.sched and now >= rec.sched['start']:
                    rec.guest_bytes[t] += len(raw)
                if t == 'state':
                    ms = ((now % 86400) - msg['state']['pos']) % 86400 * 1000
                    rec.lat[f'state|{rec.phase(now - ms / 1000)}|{room.kind}'].append(ms)
                elif t == 'said':
                    text = msg.get('text') or ''
                    if msg.get('from') == self.id or ' ' not in text:
                        continue
                    try:
                        sent = float(text[1:text.index(' ')])
                    except ValueError:
                        continue
                    what = 'burst' if text[0] == 'b' else 'chat'
                    rec.lat[f'{what}|{rec.phase(sent)}|{room.kind}'].append((now - sent) * 1000)
                    if what == 'burst':
                        rec.burst_recv.append(now)
                elif t == 'pong':
                    at = self.pings.pop(msg.get('c'), None)
                    if at is not None:
                        rtt = time.perf_counter() - at
                        rec.lat[f'pong|{rec.phase(now - rtt)}|{room.kind}'].append(rtt * 1000)
                elif t == 'members' and self.role == 'host' and room.slow_ids:
                    for m in msg.get('members') or []:
                        if m.get('away') and m.get('id') in room.slow_ids and m['id'] not in room.away_at:
                            room.away_at[m['id']] = now
                elif t == 'error':
                    rec.errors[str(msg.get('code'))] += 1
        except ConnectionClosed as exc:
            if not self.closing:
                rec.closes[str(exc.rcvd.code if exc.rcvd else 1006)] += 1


async def rooms_worker(spec: dict[str, Any], link: Link) -> None:
    from websockets.exceptions import ConnectionClosed

    rec = Recorder()
    rng = random.Random(spec['seed'])
    url, members = spec['url'], spec['members']
    rooms: list[Room] = []
    queues: dict[int, list[dict[str, Any]]] = {}
    sem = asyncio.Semaphore(25)

    async def make(i: int) -> None:
        async with sem:
            room = Room(i)
            slow = spec['slow'] if i in spec['slow_rooms'] else 0
            host = Line(rec, room, f'Host {i}', 'host', url)
            welcome = await host.come_in({'t': 'create', 'v': 3, 'name': host.name})
            room.code = welcome['code']
            room.lines.append(host)
            for g in range(members - 1):
                role = 'slow' if g >= members - 1 - slow else 'guest'
                line = Line(rec, room, f'Guest {i}.{g}', role, url)
                await line.come_in({'t': 'join', 'v': 3, 'code': room.code, 'name': line.name})
                room.lines.append(line)
                if role == 'slow':
                    room.slow_ids.add(line.id)
            queues[i] = [a_track(rng) for _ in range(spec['queue'] + 1)]
            rooms.append(room)
            for line in room.lines:
                if line.role != 'slow':
                    asyncio.create_task(ping_burst(line))

    async def ping_burst(line: Line) -> None:
        # As the app does on connecting: one, then six more 400 ms apart.
        for _ in range(7):
            await line.ping()
            await asyncio.sleep(0.4)

    await asyncio.gather(*(make(spec['first'] + i) for i in range(spec['rooms'])))
    link.put('ready', {'rooms': len(rooms)})
    kind, sched = await link.get()
    rec.sched = sched
    end = sched['end']
    busy = sched.get('busy')
    tasks: list[asyncio.Task] = []

    async def host_states(room: Room) -> None:
        host, tracks, rev = room.lines[0], queues[room.index], 0
        await asyncio.sleep(rng.uniform(0, spec['state_every']))
        while time.time() < end:
            rev += 1
            await host.send(state_message(tracks, rev))
            now = time.time()
            in_busy = busy and busy[0] <= now < busy[1]
            nxt = now + (spec['busy_state_every'] if in_busy else spec['state_every'])
            if busy and now < busy[0]:
                nxt = min(nxt, busy[0])
            await sleep_until(nxt)

    async def pings(line: Line) -> None:
        await asyncio.sleep(rng.uniform(0, 10))
        while time.time() < end:
            await line.ping()
            await asyncio.sleep(10)

    async def chat(line: Line) -> None:
        while True:
            at = time.time() + rng.expovariate(1 / spec['chat_every'])
            if at + 1.5 >= end:
                return
            await sleep_until(at)
            if (busy and busy[0] - 2 <= at < busy[1]) or (sched.get('burst') and abs(at - sched['burst']) < 6):
                continue  # the busy minute and the burst send their own
            await line.send({'t': 'typing', 'on': True})
            await asyncio.sleep(1.5)
            await line.say('c', rng)

    async def burst(line: Line) -> None:
        await sleep_until(sched['burst'])
        for _ in range(spec['burst']):
            await line.say('b', rng)

    async def busy_chat(line: Line) -> None:
        await sleep_until(busy[0] + rng.uniform(0, 0.85))
        while time.time() < busy[1]:
            await line.say('x', rng)
            await asyncio.sleep(0.85)

    await sleep_until(sched['start'])
    for room in rooms:
        tasks.append(asyncio.create_task(host_states(room)))
        for line in room.lines:
            if line.role == 'slow':
                continue
            tasks.append(asyncio.create_task(pings(line)))
            if spec['chat_every'] > 0:
                tasks.append(asyncio.create_task(chat(line)))
            if sched.get('burst'):
                tasks.append(asyncio.create_task(burst(line)))
            if busy and line.role == 'guest':
                tasks.append(asyncio.create_task(busy_chat(line)))
    await sleep_until(end + spec['drain'])
    for task in tasks:
        task.cancel()

    # The slow ones read at last: what the relay said when it closed them.
    async def drain(line: Line) -> str:
        try:
            while True:
                await asyncio.wait_for(line.ws.recv(), 15)
        except ConnectionClosed as exc:
            return f'{exc.rcvd.code} {exc.rcvd.reason}' if exc.rcvd else 'no close frame (1006)'
        except asyncio.TimeoutError:
            return 'still open'

    slow_lines = [line for room in rooms for line in room.lines if line.role == 'slow']
    endings = collections.Counter(await asyncio.gather(*(drain(line) for line in slow_lines)))
    away = []
    for room in rooms:
        for sid in room.slow_ids:
            at = room.away_at.get(sid)
            away.append(None if at is None else at - (busy[0] if busy else sched['start']))
    link.put('done', {**rec.export(), 'slow_endings': dict(endings), 'slow_away_after': away})
    await link.get()
    for room in rooms:
        for line in room.lines:
            line.closing = True
    await asyncio.gather(*(line.ws.close() for room in rooms for line in room.lines), return_exceptions=True)
    link.put('closed')


async def scenario_rooms(args: argparse.Namespace, rooms: int, members: int, *, slow_rooms: int = 0, slow: int = 0,
                         busy: bool = False, label: str = 'rooms') -> dict[str, Any]:
    relay, url, pid = await relay_for(args, f'{label}-{rooms}x{members}')
    log_from = relay.log_path.stat().st_size if relay else 0
    sampler = Sampler(pid).start()
    await asyncio.sleep(2)
    base = sampler.now()
    counts = split(rooms, args.workers)
    specs, first = [], 0
    every_other = set(range(0, rooms, 2)) if slow_rooms else set()
    every_other = set(sorted(every_other)[:slow_rooms])
    for i, k in enumerate(counts):
        specs.append({'url': url, 'rooms': k, 'first': first, 'members': members, 'seed': 1000 + i,
                      'slow': slow, 'slow_rooms': sorted(r for r in every_other if first <= r < first + k),
                      'queue': args.queue, 'state_every': 5.0, 'busy_state_every': 0.25,
                      'chat_every': args.chat_every, 'burst': args.burst, 'drain': 3.0,
                      'affinity': args.client_affinity})
        first += k
    workers = Workers('rooms', [s for s in specs if s['rooms']])
    try:
        started_setup = time.time()
        await workers.expect('ready')
        ready = sampler.now()
        start = time.time() + 3
        run = args.run
        if busy:
            sched = {'start': start, 'burst': None, 'busy': (start + 20, start + 20 + args.busy), 'end': start + run}
        else:
            sched = {'start': start, 'burst': start + run / 2 if args.burst else None, 'busy': None, 'end': start + run}
        workers.tell('go', sched)
        done = await workers.expect('done', timeout=run + 300)
        lat: dict[str, list[float]] = collections.defaultdict(list)
        per_sec: collections.Counter = collections.Counter()
        errors: collections.Counter = collections.Counter()
        closes: collections.Counter = collections.Counter()
        guest_bytes: collections.Counter = collections.Counter()
        endings: collections.Counter = collections.Counter()
        setup: dict[str, list[float]] = collections.defaultdict(list)
        burst_recv: list[float] = []
        away: list[Optional[float]] = []
        for d in done:
            for k, v in d['lat'].items():
                lat[k].extend(v)
            per_sec.update({int(k): v for k, v in d['per_sec'].items()})
            errors.update(d['errors'])
            closes.update(d['closes'])
            guest_bytes.update(d['guest_bytes'])
            endings.update(d['slow_endings'])
            burst_recv.extend(d['burst_recv'])
            away.extend(d['slow_away_after'])
            for k, v in d['setup'].items():
                setup[k].extend(v)
        got = sum(d['got'] for d in done)
        sent = sum(d['sent'] for d in done)
        guests = sum(members - 1 - (slow if r in every_other else 0) for r in range(rooms))
        steady_secs = [per_sec.get(s, 0) for s in range(int(start) + 1, int(sched['end']))
                       if not (sched['burst'] and s >= sched['burst'] - 1)
                       and not (busy and sched['busy'][0] <= s <= sched['busy'][1])]
        counted = run - (BURST_WINDOW if sched['burst'] else 0)
        result: dict[str, Any] = {
            'rooms': rooms, 'members': members, 'lines': rooms * members, 'run_s': run,
            'setup_s': round(ready[0] - started_setup, 1),
            'create_ms': summary(setup['create']), 'join_ms': summary(setup['join']),
            'rss_base_mb': round(base[2] / 2**20, 1), 'rss_ready_mb': round(ready[2] / 2**20, 1),
            'rss_mb_per_1000_lines': round((ready[2] - base[2]) / (rooms * members) * 1000 / 2**20, 1),
            'cpu_run': sampler.window(start, sched['end']),
            'delivered': got, 'sent_by_clients': sent,
            'delivered_per_s_steady': round(sum(steady_secs) / max(1, len(steady_secs)), 1),
            'delivered_per_s_peak': max(per_sec.values()) if per_sec else 0,
            'inbound_per_s': round(sent / run, 1),
            'errors': dict(errors), 'unexpected_closes': dict(closes),
            'guest_bytes_per_s': round(sum(guest_bytes.values()) / max(1, guests) / run, 1),
            'guest_bytes_by_type_per_s': {k: round(v / max(1, guests) / run, 1)
                                          for k, v in guest_bytes.most_common(8)},
            'guest_bytes_note': f'over the whole run of {run:g} s, the burst included ({counted:g} s without it)',
        }
        for k in sorted(lat):
            result[f'lat_{k}'] = summary(lat[k], 2)
        if sched['burst']:
            burst_at = sched['burst']
            drained = max(burst_recv) - burst_at if burst_recv else 5.0
            result['cpu_steady'] = sampler.window(start + 2, burst_at - 1)
            result['cpu_burst'] = sampler.window(burst_at, burst_at + max(2.0, drained))
            result['burst_messages'] = len(burst_recv)
            result['burst_sent'] = sum(members for _ in range(rooms)) * args.burst
            result['burst_drained_s'] = round(drained, 2)
        else:
            result['cpu_steady'] = sampler.window(start + 2, sched['end'])
        if busy:
            b0, b1 = sched['busy']
            result['cpu_before_busy'] = sampler.window(start + 2, b0)
            result['cpu_busy'] = sampler.window(b0, b1)
            result['cpu_after'] = sampler.window(b1 + 1, sched['end'] + 3)
            result['rss_before_busy_mb'] = sampler.window(b0 - 3, b0).get('rss_end_mb')
            result['rss_busy_max_mb'] = sampler.window(b0, b1).get('rss_max_mb')
            result['rss_after_mb'] = round(sampler.now()[2] / 2**20, 1)
            result['slow_lines'] = len(away)
            result['slow_closed_after_s'] = summary([a for a in away if a is not None], 1)
            result['slow_never_closed'] = sum(1 for a in away if a is None)
            result['slow_endings'] = dict(endings)
            if relay:
                with open(relay.log_path, 'rb') as f:
                    f.seek(log_from)
                    said = f.read().decode('utf-8', 'replace')
                result['relay_closed_full_outbox'] = said.count('outbox closing a connection: 1013')
            result['rss_timeline_mb'] = [(round(t - start, 1), round(r / 2**20, 1)) for t, _, r in sampler.rows
                                         if start - 2 <= t <= sched['end'] + 4][::4]
        workers.tell('close')
        await workers.expect('closed')
        return result
    finally:
        workers.end()
        sampler.stop()
        if relay:
            relay.stop()


# --- Pictures -------------------------------------------------------------------------------

async def scenario_media(args: argparse.Namespace, rooms: int, pictures: int, label: str) -> dict[str, Any]:
    """*pictures* members of each of *rooms* rooms of 10 each send one
    picture at the same moment; everyone else in the room fetches it."""

    relay, url, pid = await relay_for(args, f'media-{label}')
    sampler = Sampler(pid).start()
    host, port = host_port(url)
    size = args.picture_kb * 1000
    rec = Recorder()
    uploads: list[float] = []
    said_after: list[float] = []
    fetches: list[float] = []
    fetched_bytes = 0
    fetch_fail: collections.Counter = collections.Counter()
    pending: list[asyncio.Task] = []
    done_at: dict[str, float] = {}
    lines: list[Line] = []
    boxes: dict[Line, asyncio.Queue] = {}
    preview = 'data:image/jpeg;base64,' + base64.b64encode(os.urandom(750)).decode()
    said_bytes: list[int] = []

    async def fetch(mid: str) -> None:
        nonlocal fetched_bytes
        try:
            status, total, body, ms = await http_get(host, port, f'/m/{mid}', 60)
        except Exception as exc:
            fetch_fail[type(exc).__name__] += 1
            return
        if status != 200 or body != size:
            fetch_fail[f'status {status}, {body} bytes'] += 1
            return
        fetches.append(ms)
        fetched_bytes += total

    async def read(line: Line) -> None:
        from websockets.exceptions import ConnectionClosed

        try:
            async for raw in line.ws:
                msg = json.loads(raw)
                t = msg.get('t')
                if t in ('media-go', 'media-ok', 'error'):
                    boxes[line].put_nowait(msg)
                elif t == 'said' and msg.get('media') and msg.get('from') != line.id:
                    mid = msg['media']['id']
                    said_bytes.append(len(raw))
                    if mid in done_at:
                        said_after.append((time.time() - done_at[mid]) * 1000)
                    pending.append(asyncio.create_task(fetch(mid)))
        except ConnectionClosed:
            pass

    async def upload(line: Line) -> None:
        data = b'\xff\xd8\xff\xe0' + os.urandom(size - 4)
        box = boxes[line]
        started = time.perf_counter()
        await line.send({'t': 'media-start', 'kind': 'image', 'mime': 'image/jpeg', 'name': 'photo.jpg',
                         'size': size, 'w': 1280, 'h': 960, 'preview': preview})
        go = await asyncio.wait_for(box.get(), 60)
        if go.get('t') != 'media-go':
            raise RuntimeError(f'picture refused: {go}')
        part = go['part']
        for n, at in enumerate(range(0, size, part)):
            await line.send({'t': 'media-part', 'id': go['id'], 'n': n,
                             'data': base64.b64encode(data[at:at + part]).decode()})
            ok = await asyncio.wait_for(box.get(), 60)
            if ok.get('t') != 'media-ok':
                raise RuntimeError(f'part refused: {ok}')
        done_at[go['id']] = time.time()
        uploads.append((time.perf_counter() - started) * 1000)

    try:
        await asyncio.sleep(1)
        base = sampler.now()
        senders: list[Line] = []
        for r in range(rooms):
            room = Room(r)
            for m in range(10):
                line = Line(rec, room, f'P{r}.{m}', 'host' if m == 0 else 'guest', url)
                if m == 0:
                    welcome = await line.come_in({'t': 'create', 'v': 3, 'name': line.name}, read=False)
                    room.code = welcome['code']
                else:
                    await line.come_in({'t': 'join', 'v': 3, 'code': room.code, 'name': line.name}, read=False)
                boxes[line] = asyncio.Queue()
                asyncio.create_task(read(line))
                lines.append(line)
                if 1 <= m <= pictures:
                    senders.append(line)
        await asyncio.sleep(1)
        start = time.time()
        await asyncio.gather(*(upload(line) for line in senders))
        uploaded = time.time()
        for _ in range(600):
            if len(fetches) + sum(fetch_fail.values()) >= len(senders) * 9 and all(t.done() for t in pending):
                break
            await asyncio.sleep(0.1)
        finished = time.time()
        held = sampler.now()
        return {
            'rooms': rooms, 'pictures': len(senders), 'picture_bytes': size,
            'upload_ms': summary(uploads), 'all_uploaded_s': round(uploaded - start, 2),
            'said_after_upload_ms': summary(said_after), 'said_message_bytes': said_bytes[0] if said_bytes else 0,
            'fetch_ms': summary(fetches), 'fetches': len(fetches), 'fetch_failures': dict(fetch_fail),
            'fetched_bytes': fetched_bytes, 'fanout_bytes_per_picture': round(fetched_bytes / max(1, len(senders))),
            'upload_wire_bytes_per_picture': round(size * 4 / 3 + 1000),
            'all_fetched_s': round(finished - start, 2),
            'cpu': sampler.window(start, finished), 'rss_before_mb': round(base[2] / 2**20, 1),
            'rss_after_mb': round(held[2] / 2**20, 1),
        }
    finally:
        for line in lines:
            line.closing = True
        await asyncio.gather(*(line.ws.close() for line in lines), return_exceptions=True)
        sampler.stop()
        if relay:
            relay.stop()


# --- Recovery: lines that come back as the app's do -------------------------------------------------

class HubLine:
    """The app's hub line (Backend/dannify/hub.py): after a 1012, back in
    1-5 s; otherwise after a wait growing from 2 s to 120 s, reset once in."""

    def __init__(self, url: str, n: int) -> None:
        self.url, self.n = url, n
        self.ins: list[float] = []
        self.outs: list[float] = []
        self.tries = 0

    async def run(self) -> None:
        backoff = 2.0
        while True:
            restart = False
            was_in = False
            self.tries += 1
            try:
                async with open_line(self.url) as ws:
                    await ws.send(dumps(hello(self.n)))
                    backoff = 2.0
                    async for raw in ws:
                        msg = json.loads(raw)
                        if msg.get('t') == 'hi':
                            was_in = True
                            self.ins.append(time.time())
                        elif msg.get('t') == 'push':
                            await ws.send(dumps({'t': 'applied', 'kind': msg['kind'], 'version': msg['version']}))
                    restart = ws.close_code == 1012
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                restart = getattr(getattr(exc, 'rcvd', None), 'code', None) == 1012
            if was_in:
                self.outs.append(time.time())
            wait = random.uniform(1.0, 5.0) if restart else random.uniform(backoff / 2, backoff)
            backoff = min(backoff * 2, 120.0)
            await asyncio.sleep(wait)


class RoomLine:
    """A device in a room (frontend/src/model/room/engine.js): lost, it
    waits 1, 2, 4, 8, then 15 s (reset once connected), first waking the
    relay with a GET every 2.5 s; the host makes its room again with its
    key, a guest comes back with its token, and a guest that finds no room
    yet (its host not back) tries again while its place would be kept."""

    def __init__(self, url: str, room: dict[str, Any], role: str, name: str, rng: random.Random) -> None:
        self.url, self.room, self.role, self.name, self.rng = url, room, role, name, rng
        self.token = ''
        self.key = ''
        self.ins: list[float] = []
        self.outs: list[float] = []
        self.lost_at = 0.0
        self.gave_up = ''
        self.tries = 0
        self.tracks = [a_track(rng) for _ in range(21)]

    def intent(self) -> dict[str, Any]:
        if self.role == 'host':
            msg = {'t': 'create', 'v': 3, 'name': self.name}
            if self.room.get('code'):
                msg.update(code=self.room['code'], key=self.key, token=self.token)
            return msg
        return {'t': 'join', 'v': 3, 'name': self.name, 'code': self.room['code'], 'token': self.token}

    async def wake(self) -> bool:
        host, port = host_port(self.url)
        until = time.time() + 75
        while time.time() < until:
            try:
                status, *_ = await http_get(host, port, '/', 20)
                if status == 200:
                    return True
            except Exception:
                pass
            await asyncio.sleep(2.5)
        return False

    async def run(self) -> None:
        from websockets.exceptions import ConnectionClosed

        retries = 0
        first = True
        while not self.gave_up:
            if not first:
                wait = min(15.0, 2.0 ** min(retries, 4))
                retries += 1
                await asyncio.sleep(wait)
            first = False
            if self.role != 'host':
                await self.room['made'].wait()
            if not await self.wake():
                continue
            self.tries += 1
            try:
                ws = await open_line(self.url)
            except Exception:
                continue
            retries = 0
            inside = False
            jobs: list[asyncio.Task] = []
            try:
                await ws.send(dumps(self.intent()))
                async for raw in ws:
                    msg = json.loads(raw)
                    t = msg.get('t')
                    if t == 'room':
                        inside = True
                        self.ins.append(time.time())
                        self.lost_at = 0.0
                        self.token = msg.get('token') or self.token
                        self.key = msg.get('key') or self.key
                        if self.role == 'host':
                            self.room['code'] = msg['code']
                            self.room['made'].set()
                        jobs = [asyncio.create_task(self.pings(ws))]
                        if self.role == 'host':
                            jobs.append(asyncio.create_task(self.states(ws)))
                    elif t == 'key':
                        self.key = msg.get('key') or self.key
                    elif t == 'error':
                        code = msg.get('code')
                        if code == 'taken' and self.role == 'host':
                            self.role = 'guest'
                            await ws.send(dumps(self.intent()))
                        elif code in ('no-room', 'slow-down') and self.lost_at and time.time() - self.lost_at < 90:
                            await ws.close()
                            break
                        else:
                            self.gave_up = str(code)
                            await ws.close()
                            break
            except ConnectionClosed:
                pass
            finally:
                for job in jobs:
                    job.cancel()
            if inside:
                self.outs.append(time.time())
                self.lost_at = time.time()

    async def pings(self, ws: Any) -> None:
        for i in range(7):
            await ws.send(dumps({'t': 'ping', 'c': i}))
            await asyncio.sleep(0.4)
        while True:
            await asyncio.sleep(10)
            await ws.send(dumps({'t': 'ping', 'c': 99}))

    async def states(self, ws: Any) -> None:
        rev = 0
        await asyncio.sleep(self.rng.uniform(0, 5))
        while True:
            rev += 1
            await ws.send(dumps(state_message(self.tracks, rev)))
            await asyncio.sleep(5)


async def recovery_worker(spec: dict[str, Any], link: Link) -> None:
    url = spec['url']
    rng = random.Random(spec['seed'])
    hubs = [HubLine(url, spec['first'] + i) for i in range(spec['apps'])]
    room_lines: list[RoomLine] = []
    for r in range(spec['rooms']):
        room = {'code': '', 'made': asyncio.Event()}
        room_lines.append(RoomLine(url, room, 'host', f'Host {r}', rng))
        room_lines += [RoomLine(url, room, 'guest', f'Guest {r}.{g}', rng) for g in range(spec['members'] - 1)]
    tasks: list[asyncio.Task] = []
    rate = spec['rate']
    for i, hub in enumerate(hubs):
        tasks.append(asyncio.create_task(_later(i / rate, hub.run())))
    for i, line in enumerate(room_lines):
        tasks.append(asyncio.create_task(_later(i / rate, line.run())))

    def back_since(lines: list[Any], since: float) -> list[Optional[float]]:
        return [next((t for t in line.ins if t >= since), None) for line in lines]

    while not all(line.ins for line in [*hubs, *room_lines]):
        await asyncio.sleep(0.5)
    link.put('all-in')
    while True:
        kind, data = await link.get()
        if kind == 'status':
            link.put('status', {
                'apps': sum(1 for t in back_since(hubs, data) if t is not None),
                'rooms': sum(1 for t in back_since(room_lines, data) if t is not None)})
        elif kind == 'report':
            link.put('report', {
                'apps': back_since(hubs, data), 'rooms': back_since(room_lines, data),
                'room_roles': [line.role for line in room_lines],
                'gave_up': collections.Counter(line.gave_up for line in room_lines if line.gave_up),
                'tries_apps': sum(h.tries for h in hubs), 'tries_rooms': sum(r.tries for r in room_lines)})
        elif kind == 'close':
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            link.put('closed')
            return


async def _later(wait: float, job: Any) -> Any:
    await asyncio.sleep(wait)
    return await job


async def scenario_recovery(args: argparse.Namespace, mode: str, down: float) -> dict[str, Any]:
    if args.url:
        raise SystemExit('recovery needs a relay of its own: leave out --url')
    relay = Relay(args, f'recovery-{mode}-{down:g}')
    relay.start()
    url = relay.url
    apps, rooms, members = args.recovery_apps, args.recovery_rooms, args.members
    specs = [{'url': url, 'apps': a, 'rooms': r, 'members': members, 'first': 1_000_000 * i, 'seed': 77 + i,
              'rate': max(1.0, args.rate / args.workers), 'affinity': args.client_affinity}
             for i, (a, r) in enumerate(zip(split(apps, args.workers), split(rooms, args.workers)))]
    workers = Workers('recovery', specs)
    sampler = Sampler(relay.pid).start()
    try:
        await workers.expect('all-in', timeout=600)
        await asyncio.sleep(10)
        lines = apps + rooms * members
        killed = time.time()
        if mode == 'kill':
            relay.kill()
        else:
            relay.stop()  # 1012 to every line, one after another, then the process ends
        # Back means in again on the relay started after this one ended (a
        # line closed early in a graceful stop can come back to the old one
        # while it is still telling the rest).
        stopped = time.time()
        sampler.stop()
        await sleep_until(killed + down)
        up = relay.start()
        sampler = Sampler(relay.pid).start()
        timeline = []
        until = up + args.recovery_timeout
        while time.time() < until:
            await asyncio.sleep(1)
            workers.tell('status', stopped)
            counts = await workers.expect('status')
            a, r = sum(c['apps'] for c in counts), sum(c['rooms'] for c in counts)
            timeline.append((round(time.time() - up, 1), a, r))
            if a + r >= lines:
                break
        workers.tell('report', stopped)
        reports = await workers.expect('report')
        back_apps = [t for rep in reports for t in rep['apps']]
        back_rooms = [t for rep in reports for t in rep['rooms']]
        gave_up: collections.Counter = collections.Counter()
        for rep in reports:
            gave_up.update(rep['gave_up'])

        def when(times: list[Optional[float]], share: float) -> Optional[float]:
            got = sorted(t for t in times if t is not None)
            need = math.ceil(share * len(times))
            return round(got[need - 1] - up, 1) if need and len(got) >= need else None

        result = {
            'mode': mode, 'down_s': down, 'apps': apps, 'room_lines': rooms * members,
            'shutdown_s': round(stopped - killed, 1),
            'relay_back_after_s': round(up - killed, 1),
            'apps_back_s_after_restart': {f'p{int(s * 100)}': when(back_apps, s) for s in (0.5, 0.95, 1.0)},
            'rooms_back_s_after_restart': {f'p{int(s * 100)}': when(back_rooms, s) for s in (0.5, 0.95, 1.0)},
            'all_back_s_after_restart': {f'p{int(s * 100)}': when(back_apps + back_rooms, s) for s in (0.5, 0.95, 1.0)},
            'not_back': sum(1 for t in back_apps + back_rooms if t is None),
            'room_lines_gave_up': dict(gave_up),
            'connect_tries': {'apps': sum(rep['tries_apps'] for rep in reports),
                              'rooms': sum(rep['tries_rooms'] for rep in reports)},
            'cpu_first_30s': sampler.window(up, up + 30),
            'timeline': timeline[::max(1, len(timeline) // 40)],
        }
        workers.tell('close')
        await workers.expect('closed')
        return result
    finally:
        workers.end()
        sampler.stop()
        relay.stop()


# --- run --------------------------------------------------------------------------------------

async def relay_for(args: argparse.Namespace, label: str) -> tuple[Optional[Relay], str, int]:
    """A fresh relay for a step (or the one given)."""

    if args.url:
        return None, args.url, args.pid
    relay = Relay(args, f'{args.label}-{label}')
    relay.start()
    return relay, relay.url, relay.pid


def ints(text: str) -> list[int]:
    return [int(x) for x in text.split(',') if x.strip()]


def floats(text: str) -> list[float]:
    return [float(x) for x in text.split(',') if x.strip()]


async def run_command(args: argparse.Namespace) -> None:
    if args.url:
        host = urllib.parse.urlsplit(args.url).hostname or ''
        if host not in LOCAL_HOSTS:
            raise SystemExit(f'refusing {host}: this is for a relay on this machine, never the live one')
        if not args.pid:
            raise SystemExit('--url needs --pid (the relay process, for its CPU and memory)')
    if not args.token:
        raise SystemExit(f'set {TOKEN_ENV} (or --token): the owner push needs it')
    if args.client_affinity is None:
        args.client_affinity = clients_mask(args.affinity)
    pin(args.client_affinity)
    out = Path(args.out)
    results: dict[str, Any] = json.loads(out.read_text()) if out.exists() else {}
    config = results.setdefault(args.label, {
        'affinity': hex(args.affinity), 'cpu_cap': args.cpu_cap, 'workers': args.workers,
        'client_affinity': hex(args.client_affinity or 0), 'patch': args.patch, 'when': time.strftime('%Y-%m-%d %H:%M')})

    def keep(key: str, value: Any) -> None:
        config[key] = value
        out.write_text(json.dumps(results, indent=1))

    for scenario in args.scenarios:
        if scenario == 'apps':
            for n in ints(args.apps):
                r = await scenario_apps(args, n)
                keep(f'apps-{n}', r)
                print(f"[{args.label}] apps {n}: connected {r['connected']} failed {r['failed']} | connect ms "
                      f"{short(r['connect_ms'])} | RSS {r['rss_base_mb']} -> {r['rss_held_mb']} MB "
                      f"({r['rss_mb_per_1000']} MB/1000) | CPU connect {r['cpu_connect'].get('cpu_avg')}% hold "
                      f"{r['cpu_hold'].get('cpu_avg')}% | push ms {short(r['push_fanout_ms'])}", flush=True)
        elif scenario == 'rooms':
            for n in ints(args.rooms):
                r = await scenario_rooms(args, n, args.members)
                keep(f'rooms-{n}x{args.members}', r)
                print(f"[{args.label}] rooms {n}x{args.members}: steady state ms "
                      f"{short(r.get('lat_state|steady|plain', {}))} | chat ms {short(r.get('lat_chat|steady|plain', {}))}"
                      f" | pong ms {short(r.get('lat_pong|steady|plain', {}))} | burst ms "
                      f"{short(r.get('lat_burst|burst|plain', {}))} drained {r.get('burst_drained_s')} s, state then "
                      f"{short(r.get('lat_state|burst|plain', {}))} | msgs/s {r['delivered_per_s_steady']} (peak "
                      f"{r['delivered_per_s_peak']}) | CPU steady {r['cpu_steady'].get('cpu_avg')}% peak "
                      f"{r['cpu_steady'].get('cpu_peak_2s')}%, burst {r.get('cpu_burst', {}).get('cpu_avg')}% | mem "
                      f"{r['rss_ready_mb']} MB | errors {r['errors']}", flush=True)
        elif scenario == 'slow':
            r = await scenario_rooms(args, args.slow_rooms, args.members, slow_rooms=args.slow_rooms // 2,
                                     slow=args.slow, busy=True, label='slow')
            keep(f'slow-{args.slow_rooms}x{args.members}', r)
            print(f"[{args.label}] slow: busy state ms plain {short(r.get('lat_state|busy|plain', {}))} | with slow "
                  f"{short(r.get('lat_state|busy|with-slow', {}))} | slow closed after s "
                  f"{short(r['slow_closed_after_s'])} never {r['slow_never_closed']} | relay closed "
                  f"{r.get('relay_closed_full_outbox')} for a full outbox | endings {r['slow_endings']} | "
                  f"RSS {r['rss_before_busy_mb']} -> {r['rss_busy_max_mb']} -> {round(r['rss_after_mb'], 1)} MB",
                  flush=True)
        elif scenario == 'media':
            for rooms, pictures, label in ((1, 1, 'one'), (args.media_rooms, args.pictures, 'busy')):
                r = await scenario_media(args, rooms, pictures, f'{args.label}-{label}')
                keep(f'media-{label}', r)
                print(f"[{args.label}] media {label}: upload ms {short(r['upload_ms'])} | fetch ms "
                      f"{short(r['fetch_ms'])} | fan-out {r['fanout_bytes_per_picture']} B/picture | all fetched "
                      f"{r['all_fetched_s']} s | failures {r['fetch_failures']} | CPU {r['cpu'].get('cpu_avg')}%",
                      flush=True)
        elif scenario == 'recovery':
            for mode in args.modes.split(','):
                for down in floats(args.down) if mode == 'kill' else [0.0]:
                    r = await scenario_recovery(args, mode, down)
                    keep(f'recovery-{mode}-{down:g}', r)
                    print(f"[{args.label}] recovery {mode} down {down:g}s (stopping took {r['shutdown_s']} s): back "
                          f"after restart apps "
                          f"{r['apps_back_s_after_restart']} rooms {r['rooms_back_s_after_restart']} | not back "
                          f"{r['not_back']} | CPU {r['cpu_first_30s'].get('cpu_avg')}%", flush=True)
        else:
            raise SystemExit(f'no scenario {scenario}')


WORKERS = {'apps': apps_worker, 'rooms': rooms_worker, 'recovery': recovery_worker}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    mask = lambda text: int(text, 0)  # noqa: E731

    s = sub.add_parser('serve', help='run the relay with the per-address limits raised')
    s.add_argument('--host', default='127.0.0.1')
    s.add_argument('--port', type=int, default=int(os.environ.get('PORT', '8891')))
    s.add_argument('--affinity', type=mask, default=0, help='CPU mask, e.g. 0x1000')
    s.add_argument('--cpu-cap', type=float, default=0.0, help='cores of CPU at most, e.g. 0.1')
    s.add_argument('--max-connections', type=int, default=0, help='instead of server.MAX_CONNECTIONS')
    s.add_argument('--patch', action='append', choices=sorted(PATCHES), help='an experiment on top of server.py')
    s.add_argument('--stop-file', default='')
    s.add_argument('--pid-file', default='')

    r = sub.add_parser('run', help='run scenarios: apps rooms slow media recovery')
    r.add_argument('scenarios', nargs='+')
    r.add_argument('--port', type=int, default=8891, help='for the relays it starts (8890-8899)')
    r.add_argument('--url', default='', help='a relay already running on this machine (ws://127.0.0.1:PORT/ws)')
    r.add_argument('--pid', type=int, default=0, help='its process id, with --url')
    r.add_argument('--token', default=os.environ.get(TOKEN_ENV, ''))
    r.add_argument('--affinity', type=mask, default=0, help="the relay's CPU mask")
    r.add_argument('--cpu-cap', type=float, default=0.0, help="the relay's CPU cap in cores (0.1 = Render free)")
    r.add_argument('--patch', action='append', choices=sorted(PATCHES))
    r.add_argument('--relay-prefix', default='', help='a command the relay is started under, e.g. on Linux '
                   '"systemd-run --user --scope -p CPUQuota=10%%" (Render free\'s 0.1 CPU, as a cgroup quota)')
    r.add_argument('--client-affinity', type=mask, default=None, help="the clients' CPU mask (default: the rest)")
    r.add_argument('--label', default='local')
    r.add_argument('--workers', type=int, default=4)
    r.add_argument('--apps', default='100,500,1000,2000')
    r.add_argument('--hold', type=float, default=70)
    r.add_argument('--rate', type=float, default=50, help='new lines a second')
    r.add_argument('--pushes', type=int, default=3)
    r.add_argument('--push-size', type=int, default=2048, help='bytes of the control file pushed')
    r.add_argument('--rooms', default='10,50,100')
    r.add_argument('--members', type=int, default=10)
    r.add_argument('--run', type=float, default=60)
    r.add_argument('--queue', type=int, default=20, help='songs next in each state')
    r.add_argument('--chat-every', type=float, default=60, help='seconds between one person\'s messages, on average')
    r.add_argument('--burst', type=int, default=5, help='messages each person sends at once, once')
    r.add_argument('--slow-rooms', type=int, default=10)
    r.add_argument('--slow', type=int, default=2, help='members who never read, in half the rooms')
    r.add_argument('--busy', type=float, default=40)
    r.add_argument('--media-rooms', type=int, default=10)
    r.add_argument('--pictures', type=int, default=3)
    r.add_argument('--picture-kb', type=int, default=300)
    r.add_argument('--recovery-apps', type=int, default=1000)
    r.add_argument('--recovery-rooms', type=int, default=20)
    r.add_argument('--modes', default='restart,kill')
    r.add_argument('--down', default='3,45', help='seconds the relay stays down after a kill')
    r.add_argument('--recovery-timeout', type=float, default=300)
    r.add_argument('--out', default='load_test_results.json')
    r.add_argument('--log-dir', default=str(Path(os.environ.get('TEMP', '/tmp')) / 'dannify-load-test'))

    args = parser.parse_args()
    if args.command == 'serve':
        serve_command(args)
    else:
        asyncio.run(run_command(args))


if __name__ == '__main__':
    main()
