"""A song's stream when the CDN drops the connection before it answers: tried
again, a moment later, instead of failing the song. Seen on a phone on a slow
line, where there is no media tool to fall back to."""

from __future__ import annotations

import pytest
import requests

from dannify import streaming


class _Answer:
    status_code = 206
    headers: dict[str, str] = {}
    url = ''

    def close(self) -> None:
        pass


class _Session:
    def __init__(self, drops: int, error=None) -> None:
        self.drops = drops
        self.asked = 0
        self.error = error or requests.exceptions.ConnectionError(ConnectionResetError(104, 'Connection reset by peer'))

    def get(self, url, **kwargs):  # noqa: ANN001, ANN003
        self.asked += 1
        self.timeout = kwargs.get('timeout')
        if self.asked <= self.drops:
            raise self.error
        return _Answer()


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(streaming.time, 'sleep', lambda seconds: None)


def test_a_dropped_connection_is_tried_again(monkeypatch):
    session = _Session(drops=2)
    monkeypatch.setattr(streaming, '_proxy_session', lambda: session)
    answer = streaming._http_get_range('https://cdn.example/videoplayback', 'bytes=0-')
    assert answer.status_code == 206 and session.asked == 3


def test_a_connection_that_keeps_dropping_still_fails(monkeypatch):
    session = _Session(drops=10)
    monkeypatch.setattr(streaming, '_proxy_session', lambda: session)
    with pytest.raises(requests.exceptions.ConnectionError):
        streaming._http_get_range('https://cdn.example/videoplayback', 'bytes=0-')
    assert session.asked == streaming._UPSTREAM_TRIES


def test_an_answer_is_never_asked_for_twice(monkeypatch):
    session = _Session(drops=0)
    monkeypatch.setattr(streaming, '_proxy_session', lambda: session)
    streaming._http_get_range('https://cdn.example/videoplayback', None)
    assert session.asked == 1


def test_a_handshake_too_slow_is_tried_once_more(monkeypatch):
    session = _Session(drops=1, error=requests.exceptions.ConnectTimeout('handshake timed out'))
    monkeypatch.setattr(streaming, '_proxy_session', lambda: session)
    answer = streaming._http_get_range('https://cdn.example/videoplayback', 'bytes=0-')
    assert answer.status_code == 206 and session.asked == 2
    # Long enough for a slow phone line's secure handshake.
    assert session.timeout[0] >= 8


def test_a_line_that_stays_too_slow_fails_after_the_second_try(monkeypatch):
    session = _Session(drops=10, error=requests.exceptions.ReadTimeout('read timed out'))
    monkeypatch.setattr(streaming, '_proxy_session', lambda: session)
    with pytest.raises(requests.exceptions.Timeout):
        streaming._http_get_range('https://cdn.example/videoplayback', 'bytes=0-')
    assert session.asked == 2
