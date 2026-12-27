"""A bad network you can switch on: a small local proxy that carries Dannify's
real connections to the real servers, and can slow them, cap them, cut them or
go silent. Nothing is read or changed on the way: it passes encrypted bytes.

Point the real backend at it with ``HTTPS_PROXY=http://127.0.0.1:PORT``, and it
is the line every request goes over. An Android emulator goes through it with
``-http-proxy http://127.0.0.1:PORT``.

Used in-process by badnet.py, or on its own, switched from another window::

    python faultproxy.py --port 8950 --control 8951
    curl "http://127.0.0.1:8951/set?delay_ms=300&down_kbit=256"
    curl "http://127.0.0.1:8951/set?silent=1"
    curl "http://127.0.0.1:8951/cut"
    curl "http://127.0.0.1:8951/clear"
    curl "http://127.0.0.1:8951/stats"

What can be set, all changeable while connections are open:

=============  ==============================================================
``delay_ms``   added to each direction (so twice this on a round trip)
``down_kbit``  everything arriving, shared, in kilobits a second (0: no cap)
``up_kbit``    everything going out, the same
``silent``     nothing moves and nothing new connects, sockets left open: the
               line has gone quiet without saying so. What was on its way
               arrives when it ends, as TCP would have it
``refuse``     new connections are refused at once: no way out at all
``cut_after``  a connection is cut once this many bytes have come down it
``only``       the above only for hosts containing this ("googlevideo")
=============  ==============================================================
"""

from __future__ import annotations

import argparse
import json
import queue
import select
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

CHUNK = 64 * 1024


class _Bucket:
    """So many bytes a second, shared by everything going that way."""

    def __init__(self) -> None:
        self.level = 0.0
        self.at = time.monotonic()
        self.lock = threading.Lock()

    def take(self, count: int, rate: float) -> float:
        """How long to wait before *count* bytes may go."""

        if rate <= 0:
            return 0.0
        with self.lock:
            now = time.monotonic()
            self.level = min(rate * 0.25, self.level + (now - self.at) * rate)
            self.at = now
            self.level -= count
            return max(0.0, -self.level / rate)


class FaultProxy:
    def __init__(self, port: int = 0) -> None:
        self.delay_ms = 0.0
        self.down_kbit = 0.0
        self.up_kbit = 0.0
        self.silent = False
        self.refuse = False
        self.cut_after = 0
        self.only = ''
        self.stats: dict[str, int] = {'connections': 0, 'refused': 0, 'cut': 0, 'down': 0, 'up': 0}
        self.hosts: dict[str, int] = {}
        self._down = _Bucket()
        self._up = _Bucket()
        self._tunnels: set['_Tunnel'] = set()
        self._lock = threading.Lock()
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(('127.0.0.1', port))
        self._server.listen(256)
        self.port = self._server.getsockname()[1]
        self._running = True
        threading.Thread(target=self._accept, daemon=True, name='faultproxy').start()

    # --- switching --------------------------------------------------------

    def clear(self) -> None:
        self.delay_ms = self.down_kbit = self.up_kbit = 0.0
        self.silent = self.refuse = False
        self.cut_after = 0
        self.only = ''

    def set(self, **values: Any) -> None:
        for name, value in values.items():
            if not hasattr(self, name) or name.startswith('_'):
                raise ValueError(name)
            setattr(self, name, value)

    def applies(self, host: str) -> bool:
        return not self.only or self.only in host

    def cut(self, host: str = '') -> int:
        """Every open connection (to hosts containing *host*) dies, now."""

        with self._lock:
            chosen = [t for t in self._tunnels if host in t.host]
        for tunnel in chosen:
            tunnel.close()
        self.stats['cut'] += len(chosen)
        return len(chosen)

    def close(self) -> None:
        self._running = False
        try:
            self._server.close()
        except OSError:
            pass
        self.cut()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            open_now = len(self._tunnels)
        return {**self.stats, 'open': open_now, 'hosts': dict(self.hosts)}

    # --- carrying ---------------------------------------------------------

    def _accept(self) -> None:
        while self._running:
            try:
                client, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(client,), daemon=True, name='faultproxy-conn').start()

    def _serve(self, client: socket.socket) -> None:
        try:
            client.settimeout(30)
            head = b''
            while b'\r\n\r\n' not in head:
                part = client.recv(4096)
                if not part or len(head) > 65536:
                    client.close()
                    return
                head += part
            line = head.split(b'\r\n', 1)[0].decode('latin-1').split()
            if len(line) < 2 or line[0].upper() != 'CONNECT':
                client.sendall(b'HTTP/1.1 405 Only CONNECT\r\n\r\n')
                client.close()
                return
            host, _, port = line[1].rpartition(':')
            host = host.strip('[]')
            self.hosts[host] = self.hosts.get(host, 0) + 1
            if self.refuse and self.applies(host):
                self.stats['refused'] += 1
                client.close()
                return
            # A line gone quiet: the request goes nowhere and nothing comes back.
            while self.silent and self.applies(host) and self._running:
                time.sleep(0.05)
            upstream = socket.create_connection((host, int(port)), timeout=20)
            client.settimeout(None)
            client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            upstream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            upstream.settimeout(None)
            if self.delay_ms and self.applies(host):
                time.sleep(self.delay_ms * 2 / 1000)  # the connection's own round trip
            client.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            self.stats['connections'] += 1
            _Tunnel(self, client, upstream, host)
        except OSError:
            try:
                client.close()
            except OSError:
                pass

    def _add(self, tunnel: '_Tunnel') -> None:
        with self._lock:
            self._tunnels.add(tunnel)

    def _remove(self, tunnel: '_Tunnel') -> None:
        with self._lock:
            self._tunnels.discard(tunnel)


class _Tunnel:
    """One connection, each way read at once and sent when its time has come."""

    def __init__(self, proxy: FaultProxy, client: socket.socket, upstream: socket.socket, host: str) -> None:
        self.proxy = proxy
        self.client = client
        self.upstream = upstream
        self.host = host
        self.came_down = 0
        self.closed = threading.Event()
        proxy._add(self)
        for source, target, down in ((upstream, client, True), (client, upstream, False)):
            line: queue.Queue = queue.Queue(maxsize=64)
            threading.Thread(target=self._read, args=(source, line), daemon=True, name='tunnel-read').start()
            threading.Thread(target=self._send, args=(target, line, down), daemon=True, name='tunnel-send').start()

    def close(self, *, reset: bool = True) -> None:
        if self.closed.is_set():
            return
        self.closed.set()
        for sock in (self.client, self.upstream):
            try:
                # Without lingering: the other end hears a reset, as from a
                # line that dropped.
                if reset:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('hh', 1, 0))
                else:
                    sock.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        self.proxy._remove(self)

    def _read(self, source: socket.socket, line: queue.Queue) -> None:
        try:
            while not self.closed.is_set():
                ready, _, _ = select.select([source], [], [], 0.25)
                if not ready:
                    continue
                data = source.recv(CHUNK)
                if not data:
                    break
                line.put((time.monotonic(), data))
        except (OSError, ValueError):
            pass
        line.put((time.monotonic(), None))

    def _send(self, target: socket.socket, line: queue.Queue, down: bool) -> None:
        proxy = self.proxy
        try:
            while not self.closed.is_set():
                try:
                    at, data = line.get(timeout=0.25)
                except queue.Empty:
                    continue
                if data is None:
                    # This side ended properly, so the other does too.
                    self.close(reset=False)
                    return
                applies = proxy.applies(self.host)
                if applies and proxy.delay_ms:
                    wait = at + proxy.delay_ms / 1000 - time.monotonic()
                    if wait > 0:
                        time.sleep(wait)
                while applies and proxy.silent and not self.closed.is_set():
                    time.sleep(0.05)
                rate = (proxy.down_kbit if down else proxy.up_kbit) * 1000 / 8 if applies else 0
                pause = (proxy._down if down else proxy._up).take(len(data), rate)
                if pause:
                    time.sleep(pause)
                target.sendall(data)
                proxy.stats['down' if down else 'up'] += len(data)
                if down:
                    self.came_down += len(data)
                    if applies and proxy.cut_after and self.came_down >= proxy.cut_after:
                        proxy.stats['cut'] += 1
                        break
        except (OSError, ValueError):
            pass
        self.close()


def _control(proxy: FaultProxy, port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:  # noqa: N802
            url = urlsplit(self.path)
            query = {k: v[-1] for k, v in parse_qs(url.query).items()}
            out: Any = {'ok': True}
            if url.path == '/set':
                for name, value in query.items():
                    if name in ('silent', 'refuse'):
                        proxy.set(**{name: value not in ('0', 'false', '')})
                    elif name == 'only':
                        proxy.set(only=value)
                    else:
                        proxy.set(**{name: float(value)})
            elif url.path == '/clear':
                proxy.clear()
            elif url.path == '/cut':
                out = {'cut': proxy.cut(query.get('host', ''))}
            elif url.path == '/stats':
                out = proxy.snapshot()
            body = json.dumps(out).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8950)
    parser.add_argument('--control', type=int, default=8951)
    args = parser.parse_args(argv)
    proxy = FaultProxy(args.port)
    print(f'carrying on 127.0.0.1:{proxy.port}, switched on 127.0.0.1:{args.control}', flush=True)
    _control(proxy, args.control)


if __name__ == '__main__':
    main()
