"""The bad network used by tests/netlab/badnet.py does what it says, against a
small server on this machine."""

from __future__ import annotations

import importlib.util
import socket
import threading
import time
from pathlib import Path

import pytest


def _load():
    path = Path(__file__).parent / 'netlab' / 'faultproxy.py'
    spec = importlib.util.spec_from_file_location('faultproxy', path)
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules['faultproxy'] = module
    spec.loader.exec_module(module)
    return module


faultproxy = _load()
BLOCK = b'x' * 65536


@pytest.fixture
def server():
    """Answers each line with the same number of blocks of 64 KB."""

    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(32)

    def serve(conn):
        try:
            data = conn.recv(64)
            for _ in range(int(data or b'0')):
                conn.sendall(BLOCK)
        except OSError:
            pass
        finally:
            conn.close()

    def accept():
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=serve, args=(conn,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    yield listener.getsockname()[1]
    listener.close()


@pytest.fixture
def proxy():
    made = faultproxy.FaultProxy()
    yield made
    made.close()


def through(proxy, port):
    conn = socket.create_connection(('127.0.0.1', proxy.port), timeout=5)
    conn.sendall(f'CONNECT 127.0.0.1:{port} HTTP/1.1\r\n\r\n'.encode())
    head = b''
    while b'\r\n\r\n' not in head:
        part = conn.recv(1)
        if not part:
            raise ConnectionError('closed')
        head += part
    assert b' 200 ' in head
    return conn


def read_all(conn):
    got = 0
    try:
        while True:
            data = conn.recv(65536)
            if not data:
                return got
            got += len(data)
    except OSError:
        return got


def test_it_carries_everything_when_nothing_is_set(proxy, server):
    conn = through(proxy, server)
    conn.sendall(b'8')
    assert read_all(conn) == 8 * 65536
    assert proxy.snapshot()['down'] == 8 * 65536


def test_a_delay_is_added_each_way(proxy, server):
    proxy.set(delay_ms=150)
    conn = through(proxy, server)
    started = time.monotonic()
    conn.sendall(b'1')
    assert conn.recv(1)
    assert 0.28 < time.monotonic() - started < 1.5


def test_a_cap_holds_the_rate(proxy, server):
    proxy.set(down_kbit=2000)  # 250 KB a second
    conn = through(proxy, server)
    started = time.monotonic()
    conn.sendall(b'8')  # 512 KB
    assert read_all(conn) == 8 * 65536
    assert time.monotonic() - started > 1.2


def test_a_connection_is_cut_part_way(proxy, server):
    proxy.set(cut_after=100_000)
    conn = through(proxy, server)
    conn.sendall(b'64')
    assert read_all(conn) < 64 * 65536
    assert proxy.snapshot()['cut'] == 1


def test_cut_kills_what_is_open(proxy, server):
    proxy.set(down_kbit=400)
    conn = through(proxy, server)
    conn.sendall(b'64')
    conn.recv(1024)
    assert proxy.cut() == 1
    assert read_all(conn) < 64 * 65536


def test_silent_holds_everything_until_it_ends(proxy, server):
    conn = through(proxy, server)
    proxy.set(silent=True)
    conn.sendall(b'1')
    conn.settimeout(0.4)
    with pytest.raises(socket.timeout):
        conn.recv(1)
    # And nothing new gets through either.
    fresh = socket.create_connection(('127.0.0.1', proxy.port), timeout=5)
    fresh.sendall(f'CONNECT 127.0.0.1:{server} HTTP/1.1\r\n\r\n'.encode())
    fresh.settimeout(0.4)
    with pytest.raises(socket.timeout):
        fresh.recv(1)
    proxy.set(silent=False)
    conn.settimeout(5)
    assert conn.recv(1)
    fresh.settimeout(5)
    assert fresh.recv(1)


def test_refuse_closes_new_ones_at_once(proxy, server):
    proxy.set(refuse=True)
    with pytest.raises((ConnectionError, OSError)):
        through(proxy, server)
    assert proxy.snapshot()['refused'] == 1


def test_only_chooses_the_hosts(proxy, server):
    proxy.set(refuse=True, only='googlevideo')
    conn = through(proxy, server)  # 127.0.0.1 is not one
    conn.sendall(b'1')
    assert read_all(conn) == 65536
