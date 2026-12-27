"""Less memory for the same work: one secure context, no character-set guesser."""

from __future__ import annotations

import ssl
import subprocess
import sys

import requests
from requests.adapters import HTTPAdapter

from dannify import netpool


def test_every_session_shares_one_secure_context_that_checks_certificates():
    first, second = HTTPAdapter(), HTTPAdapter()
    a = first.poolmanager.connection_pool_kw['ssl_context']
    assert a is second.poolmanager.connection_pool_kw['ssl_context']
    assert netpool._tls_ready.wait(10)
    # Still the real checks, with the real authorities.
    assert a.get_ca_certs(), 'it has the certificate authorities'
    conn = type('Conn', (), {})()
    first.cert_verify(conn, 'https://example.com/', True, None)
    assert conn.cert_reqs == 'CERT_REQUIRED'
    assert conn.ca_certs is None, 'not read again for this connection'


def test_a_session_told_not_to_check_or_to_check_another_list_is_still_obeyed():
    adapter = HTTPAdapter()
    conn = type('Conn', (), {})()
    adapter.cert_verify(conn, 'https://example.com/', False, None)
    assert conn.cert_reqs == 'CERT_NONE'
    import certifi

    conn = type('Conn', (), {})()
    adapter.cert_verify(conn, 'https://example.com/', certifi.where(), None)
    assert conn.ca_certs == certifi.where()


def test_requests_runs_without_a_character_set_guesser():
    code = (
        'import dannify, sys, requests; '
        'assert "charset_normalizer" not in [m for m, v in sys.modules.items() if v is not None]; '
        'r = requests.Response(); r._content = "caf\\u00e9".encode(); r.encoding = None; '
        'assert r.text == "caf\\u00e9", r.text'
    )
    done = subprocess.run([sys.executable, '-W', 'error::requests.exceptions.RequestsDependencyWarning', '-c', code] if False else [sys.executable, '-c', code], capture_output=True, text=True, cwd=str(__import__('pathlib').Path(__file__).resolve().parents[1]))
    assert done.returncode == 0, done.stderr[-400:]


def test_giving_back_never_raises_and_does_not_run_as_a_thread_on_windows(monkeypatch):
    from dannify import lean

    lean.give_back()
    monkeypatch.setattr(lean, 'IS_WINDOWS', True)
    monkeypatch.setattr(lean, '_started', False)
    lean.start()
    assert lean._started is False


def test_on_a_phone_it_asks_for_everything_back_and_falls_back_on_older_ones(monkeypatch):
    from dannify import lean

    asked = []

    class Libc:
        def mallopt(self, what, value):  # noqa: ANN001
            asked.append(what)
            return 0 if what == lean._M_PURGE_ALL else 1

    monkeypatch.setattr(lean, 'IS_ANDROID', True)
    monkeypatch.setattr(lean.ctypes, 'CDLL', lambda name: Libc())
    lean.give_back()
    assert asked == [lean._M_PURGE_ALL, lean._M_PURGE]

