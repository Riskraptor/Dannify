"""flight.once: one lookup at a time per key. Whoever asks for the same thing
while it is being looked up waits for that answer, rather than asking the
service again."""

from __future__ import annotations

import threading
import time

import pytest

from dannify import flight


def _together(n, fn):
    """Run *fn* on *n* threads at once; their answers, or what they raised."""

    out = [None] * n
    gate = threading.Barrier(n)

    def run(i):
        gate.wait()
        try:
            out[i] = fn()
        except Exception as exc:  # noqa: BLE001
            out[i] = exc

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    return out


def test_asked_together_it_is_looked_up_once():
    calls = []

    def look():
        calls.append(1)
        time.sleep(0.2)
        return {'answer': 42}

    got = _together(6, lambda: flight.once(('t', 'same'), look))
    assert len(calls) == 1
    assert all(g == {'answer': 42} for g in got)


def test_different_keys_are_looked_up_each():
    calls = []

    def look(k):
        calls.append(k)
        time.sleep(0.1)
        return k

    keys = iter(range(4))
    lock = threading.Lock()

    def ask():
        with lock:
            k = next(keys)
        return flight.once(('t', 'each', k), lambda: look(k))

    got = _together(4, ask)
    assert sorted(calls) == [0, 1, 2, 3]
    assert sorted(got) == [0, 1, 2, 3]


def test_a_failure_reaches_everyone_waiting_and_is_not_kept():
    calls = []

    def fail():
        calls.append(1)
        time.sleep(0.2)
        raise ConnectionError('offline')

    got = _together(4, lambda: flight.once(('t', 'fail'), fail))
    assert len(calls) == 1
    assert all(isinstance(g, ConnectionError) for g in got)
    # Asked again afterwards: looked up again, not the old failure.
    assert flight.once(('t', 'fail'), lambda: 'back') == 'back'


def test_asked_one_after_another_it_is_looked_up_each_time():
    """Only a lookup still running is shared: keeping answers is the
    caller's own cache's business."""

    calls = []
    for _ in range(3):
        flight.once(('t', 'serial'), lambda: calls.append(1))
    assert len(calls) == 3


def test_asking_again_from_inside_the_lookup_does_not_wait_on_itself():
    def outer():
        return flight.once(('t', 'nested'), lambda: 'inner')

    assert flight.once(('t', 'nested'), outer) == 'inner'


def test_a_lookup_that_hangs_does_not_hold_the_others_for_ever(monkeypatch):
    monkeypatch.setattr(flight, 'WAIT_MOST', 0.3)
    release = threading.Event()
    started = threading.Event()

    def hang():
        started.set()
        release.wait(5)
        return 'late'

    first = threading.Thread(target=lambda: flight.once(('t', 'hang'), hang))
    first.start()
    started.wait(2)
    t0 = time.monotonic()
    assert flight.once(('t', 'hang'), lambda: 'own') == 'own'
    assert time.monotonic() - t0 < 2
    release.set()
    first.join(5)


def test_shared_passes_the_arguments_through_and_keys_on_them():
    calls = []

    @flight.shared
    def album(browse_id, limit=10):
        calls.append((browse_id, limit))
        time.sleep(0.15)
        return {'id': browse_id, 'limit': limit}

    got = _together(5, lambda: album('MPRE1', limit=3))
    assert calls == [('MPRE1', 3)]
    assert all(g == {'id': 'MPRE1', 'limit': 3} for g in got)
    assert album('MPRE2') == {'id': 'MPRE2', 'limit': 10}
    assert album.__name__ == 'album'


def test_nothing_is_left_behind():
    for i in range(50):
        flight.once(('t', 'gone', i), lambda: None)
    with pytest.raises(ValueError):
        flight.once(('t', 'gone', 'x'), lambda: (_ for _ in ()).throw(ValueError('no')))
    assert not [k for k in flight._running if k[:2] == ('t', 'gone')]
