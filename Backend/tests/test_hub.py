"""The live line to the hub (dannify/hub.py), against the real rooms relay
(rooms/server.py) running on this machine."""

import asyncio
import base64
import hashlib
import json
import sys
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from dannify import control, household, hub, live
from tests.test_control import CONTROL_PUBLIC, _fresh, signed_control  # noqa: F401  (_fresh: the fixture)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'rooms'))
import server as relay_server  # noqa: E402  (the relay as deployed)

OWNER = 'test-owner-token-' + 'x' * 32


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode('ascii')


async def until(check, timeout=5.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not check():
        if loop.time() > end:
            raise AssertionError('never happened')
        await asyncio.sleep(0.02)


def with_relay(test):
    async def go():
        relay = relay_server.Relay()
        async with serve(relay.handle, '127.0.0.1', 0, process_request=relay.process_request,
                         max_size=relay_server.MAX_MESSAGE) as srv:
            url = f'ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}/ws'
            await test(url, relay)

    asyncio.run(asyncio.wait_for(go(), 20))


async def push(url, raw, sig, version):
    async with connect(url) as owner:
        await owner.send(json.dumps({'t': 'owner', 'token': OWNER}))
        assert json.loads(await owner.recv())['ok'] is True
        await owner.send(json.dumps({'t': 'push', 'kind': 'control', 'version': version, 'raw': b64(raw),
                                     'sig': b64(sig.encode('ascii'))}))
        assert json.loads(await owner.recv())['t'] == 'pushed'


def test_a_pushed_pause_is_in_force_at_once_and_said_applied(tmp_path, monkeypatch):
    monkeypatch.setenv('ROOMS_STATS_TOKEN', OWNER)
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    live.init(tmp_path)
    raw, sig = signed_control({'version': 21, 'pause': {'id': 'now', 'text': {'en': 'Back soon'}}})

    async def test(url, relay):
        line = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'windows'))
        await until(lambda: relay.apps)
        await push(url, raw, sig, 21)
        await until(lambda: control.paused() is not None, 2)
        await until(lambda: relay.applied.get('control', {}).get(21))
        assert hub.connected()
        line.cancel()

    with_relay(test)
    assert control.paused()['id'] == 'now'
    assert (tmp_path / live.CONTROL_NAME).exists(), 'kept for the next start, offline too'


def test_a_forged_push_is_not_believed(tmp_path, monkeypatch):
    monkeypatch.setenv('ROOMS_STATS_TOKEN', OWNER)
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    live.init(tmp_path)
    raw, _sig = signed_control({'version': 22, 'pause': {'id': 'forged'}})
    _other, wrong = signed_control({'version': 22, 'pause': {'id': 'other'}})

    async def test(url, relay):
        line = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'windows'))
        await until(lambda: relay.apps)
        await push(url, raw, wrong, 22)
        await asyncio.sleep(0.5)
        assert not relay.applied.get('control', {}).get(22)
        line.cancel()

    with_relay(test)
    assert control.paused() is None


def test_what_is_in_force_comes_with_the_hello(tmp_path, monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    live.init(tmp_path)
    raw, sig = signed_control({'version': 23, 'off': {'rooms': {}}})

    async def test(url, relay):
        relay.latest['control'] = {'kind': 'control', 'version': 23, 'raw': b64(raw), 'sig': b64(sig.encode('ascii'))}
        line = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'android'))
        await until(lambda: 'rooms' in control.switched_off())
        app = next(iter(relay.apps.values()))
        assert (app.platform, app.version) == ('android', '5.0.0')
        line.cancel()

    with_relay(test)


def test_the_install_id_is_made_once_and_kept(tmp_path):
    first = hub.install_id(tmp_path)
    assert len(first) == 32 and int(first, 16) >= 0
    assert hub.install_id(tmp_path) == first


def test_lyrics_said_on_the_line_reach_the_owner_and_wait_while_it_is_down(tmp_path, monkeypatch):
    monkeypatch.setenv('ROOMS_STATS_TOKEN', OWNER)
    monkeypatch.setattr(relay_server, 'LYRICS_TRIES', (0,))
    sent = []
    monkeypatch.setattr(relay_server, 'post_json', lambda url, body, token: sent.append(json.loads(body)) or 202)
    hub._outbox.clear()
    # Said before the line is up: kept, and sent once it is.
    hub.say({'t': 'lyrics', 'video_id': 'dQw4w9WgXcQ', 'title': 'A song', 'artist': 'Someone', 'synced': True,
             'lines': [{'t': 1.0, 'text': 'one'}, {'t': 2.5, 'text': 'two'}]})

    async def test(url, relay):
        task = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'windows'))
        try:
            await until(lambda: sent)
            assert sent[0]['video_id'] == 'dQw4w9WgXcQ' and sent[0]['from_app'] == hub.install_id(tmp_path)
            assert not hub._outbox
        finally:
            task.cancel()

    with_relay(test)


# --- Device control: the household's route, and sending only while the line is up ---


def route_of(h):
    return hashlib.sha256(bytes.fromhex(household.route_proof(h))).hexdigest()[:32]


def test_a_household_joins_its_route_after_hi(tmp_path):
    first = household.create(tmp_path)

    async def test(url, relay):
        line = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'windows'))
        try:
            await until(lambda: relay.routes)
            assert list(relay.routes) == [route_of(first)]
            assert {'dev', 'pair'} <= hub.features()
            # Left: off the route. A new household: on its own.
            household.forget(tmp_path)
            assert await asyncio.to_thread(hub.rejoin)
            await until(lambda: not relay.routes)
            second = household.create(tmp_path)
            assert await asyncio.to_thread(hub.rejoin)
            await until(lambda: relay.routes)
            assert list(relay.routes) == [route_of(second)]
        finally:
            line.cancel()

    with_relay(test)
    assert hub.features() == frozenset() and not hub.rejoin()


def test_a_copy_with_no_household_joins_no_route(tmp_path):
    async def test(url, relay):
        line = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'windows'))
        try:
            await until(lambda: hub.features())
            await asyncio.sleep(0.3)
            assert relay.apps and not relay.routes
        finally:
            line.cancel()

    with_relay(test)


def recording_relay(heard, features=None, close_after=None):
    """A stand-in relay that keeps what it is sent: its hi names *features*
    (none at all, as before device control, when None)."""

    async def handle(ws):
        async for text in ws:
            msg = json.loads(text)
            heard.append(msg)
            if msg.get('t') == 'hello':
                hi = {'t': 'hi', 'now': 1, 'push': []}
                if features is not None:
                    hi['features'] = features
                await ws.send(json.dumps(hi))
            if close_after is not None and msg.get('b') == close_after:
                await ws.close(1012)
                return

    return handle


def with_server(handler, test):
    async def go():
        async with serve(handler, '127.0.0.1', 0) as srv:
            await test(f'ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}/ws')

    asyncio.run(asyncio.wait_for(go(), 20))


def test_an_old_relay_without_features_gets_no_dev_sub(tmp_path):
    household.create(tmp_path)
    heard = []

    async def test(url):
        line = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'windows'))
        try:
            await until(lambda: hub.connected() and heard)
            await asyncio.sleep(0.4)
            assert hub.features() == frozenset()
            assert not await asyncio.to_thread(hub.rejoin)
            assert hub.say_now({'t': 'ping'}) is True  # the line itself is up
            await until(lambda: len(heard) == 2)
            assert [m['t'] for m in heard] == ['hello', 'ping']
        finally:
            line.cancel()

    with_server(recording_relay(heard), test)


def test_say_now_while_down_is_false_and_never_sent_later(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, 'BACKOFF_FIRST', 0.2)
    monkeypatch.setattr(hub.random, 'uniform', lambda a, b: 0.2)
    heard = []

    async def test(url):
        assert hub.say_now({'t': 'dev', 'b': 'before'}) is False
        line = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'windows'))
        try:
            await until(lambda: hub.features())
            assert hub.say_now({'t': 'dev', 'b': 'first'}) is True
            await until(lambda: any(m.get('b') == 'first' for m in heard))
            await until(lambda: not hub.connected())  # the relay closed it (a restart)
            assert hub.say_now({'t': 'dev', 'b': 'while-down'}) is False
            assert hub.features() == frozenset()
            await until(lambda: hub.features())
            assert hub.say_now({'t': 'dev', 'b': 'after'}) is True
            await until(lambda: any(m.get('b') == 'after' for m in heard))
            assert [m.get('b') for m in heard if m['t'] == 'dev'] == ['first', 'after']
        finally:
            line.cancel()

    with_server(recording_relay(heard, ['dev', 'pair'], close_after='first'), test)


def test_dev_frames_reach_the_listener(tmp_path):
    h = household.create(tmp_path)
    frames = []
    off = hub.on_frame(frames.append)

    async def test(url, relay):
        line = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'windows'))
        try:
            await until(lambda: relay.routes)
            await until(lambda: any(f['t'] == 'dev-subbed' for f in frames))
            assert {k: frames[0][k] for k in ('t', 'up')} == {'t': 'dev-line', 'up': True}
            async with connect(url) as peer:
                await peer.send(json.dumps({'t': 'hello', 'v': 3, 'app': {
                    'id': 'b' * 32, 'platform': 'android', 'version': '5.0.0'}}))
                await peer.send(json.dumps({'t': 'dev-sub', 'v': 1, 'r': household.route_proof(h)}))
                await peer.send(json.dumps({'t': 'dev', 'b': 'c2VhbGVk'}))
                await until(lambda: any(f['t'] == 'dev' for f in frames))
            await until(lambda: any(f['t'] == 'dev-left' for f in frames))
            sent = next(f for f in frames if f['t'] == 'dev')
            assert sent['b'] == 'c2VhbGVk' and len(sent['c']) == 8
            assert hub.say_now({'t': 'pair-open', 'p': 'a1' * 16})
            assert hub.say_now({'t': 'dev-sub', 'v': 1, 'r': 'not a proof'})
            await until(lambda: any(f['t'] == 'pair-open' for f in frames))
            await until(lambda: any(f['t'] == 'error' for f in frames))
            assert next(f for f in frames if f['t'] == 'error')['code'] == 'bad-dev'
        finally:
            line.cancel()
            await asyncio.sleep(0.05)

    try:
        with_relay(test)
        assert frames[-1] == {'t': 'dev-line', 'up': False}
        count = len(frames)
        off()
        hub._tell({'t': 'dev', 'c': 'x', 'b': 'y'})
        assert len(frames) == count
    finally:
        off()


class QuietLine:
    """A line as _deaf sees it: *answers* or not when asked."""

    def __init__(self, answers):
        self.answers, self.heard, self.asked, self.aborted = answers, 0.0, 0, False
        self.transport = self

    def abort(self):
        self.aborted = True

    async def ping(self):
        self.asked += 1
        answer = asyncio.get_running_loop().create_future()
        if self.answers:
            answer.set_result(0.0)
        return answer


def run_deaf(line, monkeypatch, secs=0.4):
    monkeypatch.setattr(hub, 'HEARD_WITHIN', 0.05)
    monkeypatch.setattr(hub, 'HEARD_CHECK', 0.02)
    monkeypatch.setattr(hub, 'ASK_WAIT', 0.05)

    async def go():
        task = asyncio.create_task(hub._deaf(line))
        await asyncio.sleep(secs)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(asyncio.wait_for(go(), 5))


def test_a_quiet_line_that_answers_when_asked_is_left_open(monkeypatch):
    # The relay's own pings do not reach here through Render's network: waiting
    # to hear them, every healthy line was reopened every few minutes, and
    # devices came and went from each other's lists (released in 5.0.0).
    line = QuietLine(answers=True)
    run_deaf(line, monkeypatch)
    assert line.asked >= 1
    assert line.aborted is False


def test_a_line_that_does_not_answer_is_let_go(monkeypatch):
    # A carrier's way in gone without a word.
    line = QuietLine(answers=False)
    run_deaf(line, monkeypatch)
    assert line.aborted is True


def test_a_line_that_was_let_go_comes_back(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, 'HEARD_WITHIN', 0.05)
    monkeypatch.setattr(hub, 'HEARD_CHECK', 0.02)
    monkeypatch.setattr(hub, 'ASK_WAIT', 0.05)
    monkeypatch.setattr(hub.random, 'uniform', lambda a, b: 0.05)
    heard = []
    real = hub._line_class

    class Dumb(real()):
        async def ping(self, data=None):
            return asyncio.get_running_loop().create_future()  # never answered

    monkeypatch.setattr(hub, '_line_class', lambda: Dumb)

    async def test(url):
        line = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'android'))
        try:
            await until(lambda: [m['t'] for m in heard].count('hello') >= 2, timeout=5)
        finally:
            line.cancel()

    with_server(recording_relay(heard), test)


def test_a_line_that_dies_while_sending_leaves_no_error_behind(tmp_path, monkeypatch):
    # The sender's failure is the line's end, already handled: left unread it
    # was reported from phones as an error of its own, at every lost line.
    import gc

    problems = []
    monkeypatch.setattr(hub, 'BACKOFF_FIRST', 0.1)
    monkeypatch.setattr(hub.random, 'uniform', lambda a, b: 0.1)

    async def handle(ws):
        hello = json.loads(await ws.recv())
        assert hello['t'] == 'hello'
        await ws.send(json.dumps({'t': 'hi', 'now': 1, 'push': []}))
        await ws.close(1011)

    async def test(url):
        asyncio.get_running_loop().set_exception_handler(lambda loop, context: problems.append(context))
        hub.say_now({'t': 'dev', 'b': 'x'})
        line = asyncio.create_task(hub.run(url, tmp_path, '5.0.0', 'android'))
        try:
            await asyncio.sleep(0.6)
            for _ in range(5):
                hub.say_now({'t': 'dev', 'b': 'x'})
                await asyncio.sleep(0.1)
            gc.collect()
            await asyncio.sleep(0.05)
        finally:
            line.cancel()

    with_server(handle, test)
    assert problems == []
