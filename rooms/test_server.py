"""The rooms relay, end to end over real WebSockets on this machine.

    python -m pytest rooms/test_server.py
"""

import asyncio
import json
import time
import urllib.error
import urllib.request

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

import server as rooms

TRACK = {'id': 'dQw4w9WgXcQ', 'title': 'Song', 'artist': 'Someone', 'cover': 'https://i.ytimg.com/x.jpg', 'duration': 213}


def run(test):
    """Start a relay on a free port, run *test(url, relay)*, stop it."""

    async def go():
        relay = rooms.Relay()
        async with serve(relay.handle, '127.0.0.1', 0, process_request=relay.process_request, max_size=rooms.MAX_MESSAGE) as srv:
            port = srv.sockets[0].getsockname()[1]
            await asyncio.wait_for(test(f'ws://127.0.0.1:{port}/ws', relay, port), 20)

    asyncio.run(go())


async def say(ws, **msg):
    await ws.send(json.dumps(msg))


async def hear(ws, kind=None, timeout=3):
    """The next message (of *kind*, skipping others)."""

    while True:
        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout))
        if kind is None or msg['t'] == kind:
            return msg


async def nothing(ws, timeout=0.4):
    try:
        msg = await asyncio.wait_for(ws.recv(), timeout)
    except asyncio.TimeoutError:
        return True
    raise AssertionError(f'unexpected {msg}')


def test_a_plain_get_is_a_health_check_that_wakes_it():
    async def test(url, relay, port):
        body = await asyncio.to_thread(lambda: urllib.request.urlopen(f'http://127.0.0.1:{port}/').read())
        assert body == b'Dannify rooms\n'

    run(test)


def get(port, path, headers=None):
    request = urllib.request.Request(f'http://127.0.0.1:{port}{path}', headers=headers or {})
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


def test_stats_are_counts_for_the_owner_site_only(monkeypatch):
    token = 'test-stats-token-' + 'x' * 32
    monkeypatch.setenv('ROOMS_STATS_TOKEN', token)

    async def test(url, relay, port):
        async with connect(url) as host, connect(url) as guest, connect(url) as other:
            await say(host, t='create', name='Dan')
            code = (await hear(host, 'room'))['code']
            for ws, name in ((guest, 'Amina'), (other, 'Juma')):
                await say(ws, t='join', code=code, name=name)
                await hear(ws, 'room')
            await other.close()
            while not any(m['away'] for m in (await hear(host, 'members'))['members']):
                pass
            async with connect(url) as lone:
                await say(lone, t='create', name='Solo')
                await hear(lone, 'room')
                status, headers, body = await asyncio.to_thread(get, port, '/stats', {'Authorization': f'Bearer {token}'})
            assert status == 200 and headers['Content-Type'] == 'application/json'
            stats = json.loads(body)
            # What the owner's site has always read, unchanged; the apps on the line beside it.
            assert {k: stats[k] for k in ('rooms', 'people', 'away')} == {'rooms': 2, 'people': 4, 'away': 1}
            assert stats['apps'] == {'online': 0, 'platforms': {}, 'versions': {}}
            for secret in (code, 'Dan', 'Amina', 'Juma', 'Solo'):
                assert secret.encode() not in body
            for wrong in ({}, {'Authorization': 'Bearer nope'}, {'Authorization': token}):
                status, headers, body = await asyncio.to_thread(get, port, '/stats', wrong)
                assert status == 401 and body == b'Not allowed\n'

    run(test)

    # Unset: no stats, a plain health check.
    monkeypatch.delenv('ROOMS_STATS_TOKEN')

    async def off(url, relay, port):
        status, _, body = await asyncio.to_thread(get, port, '/stats', {'Authorization': f'Bearer {token}'})
        assert status == 200 and body == b'Dannify rooms\n'

    run(off)


def test_a_room_is_made_joined_and_hears_what_the_host_plays():
    async def test(url, relay, port):
        async with connect(url) as host, connect(url) as guest:
            await say(host, t='create', name='Dan')
            made = await hear(host, 'room')
            assert len(made['code']) == 6 and made['key'] and made['you']['name'] == 'Dan'
            await say(guest, t='join', code=made['code'].lower(), name='Amina')
            joined = await hear(guest, 'room')
            assert joined['host'] == made['you']['id'] and 'key' not in joined
            members = await hear(host, 'members')
            assert [m['name'] for m in members['members']] == ['Dan', 'Amina']

            await say(host, t='state', state={'track': TRACK, 'playing': True, 'pos': 61.5, 'at': 1000, 'rev': 3,
                                             'queue': [TRACK, {'nonsense': 1}], 'extra': 'dropped'})
            state = (await hear(guest, 'state'))['state']
            assert state['track']['id'] == TRACK['id'] and state['playing'] and state['pos'] == 61.5
            assert len(state['queue']) == 1 and 'extra' not in state

            # A guest cannot say what plays.
            await say(guest, t='state', state={'track': TRACK, 'playing': False, 'pos': 0, 'at': 1})
            await nothing(host)

            # A late joiner gets what is playing straight away.
            async with connect(url) as late:
                await say(late, t='join', code=made['code'], name='Late')
                assert (await hear(late, 'room'))['state']['pos'] == 61.5

    run(test)


def test_the_clock_answers_with_its_own_time():
    async def test(url, relay, port):
        async with connect(url) as ws:
            await say(ws, t='ping', c=123)
            pong = await hear(ws, 'pong')
            assert pong['c'] == 123 and abs(pong['s'] - rooms.now_ms()) < 2000

    run(test)


def test_a_guest_suggests_and_only_the_host_hears_it():
    async def test(url, relay, port):
        async with connect(url) as host, connect(url) as guest, connect(url) as other:
            await say(host, t='create', name='Dan')
            code = (await hear(host, 'room'))['code']
            for ws, name in ((guest, 'Amina'), (other, 'Juma')):
                await say(ws, t='join', code=code, name=name)
                await hear(ws, 'room')
            await say(guest, t='suggest', track=TRACK)
            got = await hear(host, 'suggest')
            assert got['from']['name'] == 'Amina' and got['track']['title'] == 'Song'
            assert (await hear(guest, 'suggested'))['t'] == 'suggested'
            with pytest.raises(asyncio.TimeoutError):
                await hear(other, 'suggest', timeout=0.4)

    run(test)


def test_asking_first_keeps_a_guest_at_the_door_until_let_in():
    async def test(url, relay, port):
        async with connect(url) as host, connect(url) as guest, connect(url) as stranger:
            await say(host, t='create', name='Dan', ask=True)
            code = (await hear(host, 'room'))['code']
            await say(guest, t='join', code=code, name='Amina')
            assert (await hear(guest))['t'] == 'waiting'
            knock = await hear(host, 'knock')
            assert knock['name'] == 'Amina'
            await say(host, t='let', id=knock['id'], yes=True)
            assert (await hear(guest, 'room'))['code'] == code

            await say(stranger, t='join', code=code, name='Who')
            knock = await hear(host, 'knock')
            await say(host, t='let', id=knock['id'], yes=False)
            assert (await hear(stranger))['t'] in ('waiting', 'denied')
            assert (await hear(stranger, 'denied'))['t'] == 'denied'

    run(test)


def test_a_dropped_guest_comes_back_as_itself():
    async def test(url, relay, port):
        async with connect(url) as host:
            await say(host, t='create', name='Dan')
            code = (await hear(host, 'room'))['code']
            guest = await connect(url)
            await say(guest, t='join', code=code, name='Amina')
            first = await hear(guest, 'room')
            await guest.close()
            away = await hear(host, 'members')
            while not any(m['away'] for m in away['members']):
                away = await hear(host, 'members')
            async with connect(url) as again:
                await say(again, t='join', code=code, token=first['token'])
                back = await hear(again, 'room')
                assert back['you']['id'] == first['you']['id']
                assert not any(m['away'] for m in back['members'])

    run(test)


def test_when_the_host_leaves_the_longest_here_takes_over():
    async def test(url, relay, port):
        async with connect(url) as host, connect(url) as guest:
            await say(host, t='create', name='Dan')
            made = await hear(host, 'room')
            await say(guest, t='join', code=made['code'], name='Amina')
            mine = await hear(guest, 'room')
            await say(host, t='leave')
            assert (await hear(guest, 'key'))['key'] == made['key']
            members = await hear(guest, 'members')
            assert members['host'] == mine['you']['id']

    run(test)


def test_the_host_removes_a_guest_and_its_connection_ends():
    async def test(url, relay, port):
        async with connect(url) as host, connect(url) as guest:
            await say(host, t='create', name='Dan')
            code = (await hear(host, 'room'))['code']
            await say(guest, t='join', code=code, name='Amina')
            gid = (await hear(guest, 'room'))['you']['id']
            await say(host, t='kick', id=gid)
            assert (await hear(guest, 'kicked'))['t'] == 'kicked'
            with pytest.raises(ConnectionClosed):
                await asyncio.wait_for(guest.recv(), 3)
            assert [m.name for m in relay.rooms[code].members.values()] == ['Dan']

    run(test)


def test_a_host_takes_its_room_back_after_the_server_forgot_it():
    async def test(url, relay, port):
        async with connect(url) as host:
            await say(host, t='create', name='Dan')
            made = await hear(host, 'room')
        relay.rooms.clear()  # the free instance slept and woke
        async with connect(url) as host:
            await say(host, t='create', name='Dan', code=made['code'], key=made['key'])
            again = await hear(host, 'room')
            assert again['code'] == made['code']
        async with connect(url) as thief:
            await say(thief, t='create', name='X', code=made['code'], key='wrong-key-wrong-key')
            assert (await hear(thief))['code'] == 'taken'

    run(test)


def test_codes_are_not_for_guessing():
    async def test(url, relay, port):
        async with connect(url) as host:
            await say(host, t='create', name='Dan')
            made = await hear(host, 'room')
            async with connect(url) as ws:
                await say(ws, t='join', code='ZZZZZZ', name='x')
                assert (await hear(ws))['code'] == 'no-room'
                for _ in range(rooms.FAIL_LIMIT - 1):
                    await say(ws, t='join', code='ZZZZZZ', name='x')
                    assert (await hear(ws))['code'] == 'no-room'
                # Too many wrong: the next try waits, even with the right code.
                await say(ws, t='join', code=made['code'], name='x')
                refused = await hear(ws)
                assert refused['code'] == 'slow-down' and 0 < refused['wait'] <= rooms.FAIL_WINDOW + 1
            # Somebody of the room coming back is never kept out by it.
            async with connect(url) as guest:
                relay.fails.clear()
                await say(guest, t='join', code=made['code'], name='Amina')
                first = await hear(guest, 'room')
            for _ in range(rooms.FAIL_LIMIT):
                relay.failed('127.0.0.1')
            async with connect(url) as again:
                await say(again, t='join', code=made['code'], token=first['token'])
                assert (await hear(again, 'room'))['you']['id'] == first['you']['id']

    run(test)


def test_joins_are_limited_by_the_minute_and_more_when_many_guess():
    async def test(url, relay, port):
        async with connect(url) as host:
            await say(host, t='create', name='Dan')
            code = (await hear(host, 'room'))['code']
            relay.joins['127.0.0.1'] = [rooms.time.time()] * rooms.JOIN_LIMIT
            async with connect(url) as ws:
                await say(ws, t='join', code=code, name='x')
                assert (await hear(ws))['code'] == 'slow-down'
            relay.joins.clear()
            # Many wrong codes from everywhere at once: each address gets few.
            relay.busy = [rooms.time.time()] * rooms.BUSY_FAILS
            for _ in range(rooms.BUSY_FAIL_LIMIT):
                relay.failed('127.0.0.1')
            async with connect(url) as ws:
                await say(ws, t='join', code=code, name='x')
                assert (await hear(ws))['code'] == 'slow-down'

    run(test)


def test_reactions_reach_everyone_but_not_a_flood():
    async def test(url, relay, port):
        async with connect(url) as host, connect(url) as guest:
            await say(host, t='create', name='Dan')
            code = (await hear(host, 'room'))['code']
            await say(guest, t='join', code=code, name='Amina')
            await hear(guest, 'room')
            await say(guest, t='react', e='🔥')
            assert (await hear(host, 'react'))['e'] == '🔥'
            await say(guest, t='react', e='🔥')  # too soon
            await say(guest, t='react', e='💩')  # not one of them
            with pytest.raises(asyncio.TimeoutError):
                await hear(host, 'react', timeout=0.4)

    run(test)


def test_what_is_said_reaches_those_in_the_room_and_is_kept_nowhere():
    async def test(url, relay, port):
        async with connect(url) as host, connect(url) as guest:
            await say(host, t='create', name='Dan')
            code = (await hear(host, 'room'))['code']
            await say(guest, t='join', code=code, name='Amina')
            assert (await hear(guest, 'room'))['chat'] is True
            await say(guest, t='say', text='  this one is \u202ehot\x00  ')
            heard = await hear(host, 'said')
            assert heard['text'] == 'this one is hot' and heard['name'] == 'Amina' and heard['id']
            assert (await hear(guest, 'said'))['id'] == heard['id'], 'the sender sees it as sent'
            for n in range(rooms.SAY_BURST - 1):
                await say(guest, t='say', text=f'and {n}')  # a few at once pass
            for n in range(rooms.SAY_BURST - 1):
                assert (await hear(host, 'said'))['text'] == f'and {n}'
            await say(guest, t='say', text='again')  # one too many: let go (an old device)
            await say(guest, t='say', text='   ')  # nothing
            with pytest.raises(asyncio.TimeoutError):
                await hear(host, 'said', timeout=0.4)
            await asyncio.sleep(rooms.SAY_EVERY)
            await say(guest, t='say', text='x' * 1000)
            assert len((await hear(host, 'said'))['text']) == rooms.MAX_SAY

            # Somebody who comes in later sees none of it.
            async with connect(url) as late:
                await say(late, t='join', code=code, name='Late')
                welcome = await hear(late, 'room')
                assert 'said' not in json.dumps(welcome) and 'this one' not in json.dumps(welcome)
                with pytest.raises(asyncio.TimeoutError):
                    await hear(late, 'said', timeout=0.4)

            # The host turns the chat off: only the host is heard.
            await say(host, t='chat', on=False)
            while (await hear(guest, 'members'))['chat']:
                pass  # the late one's coming and going, told first
            await asyncio.sleep(rooms.SAY_EVERY)
            await say(guest, t='say', text='hello?')
            assert (await hear(guest, 'error'))['code'] == 'chat-off'
            await say(host, t='say', text='quiet please')
            assert (await hear(guest, 'said'))['text'] == 'quiet please'

    run(test)


def test_a_name_is_changed_in_the_room():
    async def test(url, relay, port):
        async with connect(url) as host, connect(url) as guest:
            await say(host, t='create', name='Dan')
            code = (await hear(host, 'room'))['code']
            await say(guest, t='join', code=code, name='Galaxy A54')
            await hear(guest, 'room')
            await hear(host, 'members')
            await say(guest, t='rename', name='Amina')
            members = await hear(host, 'members')
            assert [m['name'] for m in members['members']] == ['Dan', 'Amina']

    run(test)


async def room_of(url, *people, ask=False):
    """A room made by the first of *people* (name, v) and joined by the
    rest: their connections, and the host's welcome."""

    socks = []
    made = None
    for i, (name, v) in enumerate(people):
        ws = await connect(url)
        socks.append(ws)
        extra = {'v': v} if v else {}
        if i == 0:
            await say(ws, t='create', name=name, ask=ask, **extra)
            made = await hear(ws, 'room')
        else:
            await say(ws, t='join', code=made['code'], name=name, **extra)
            await hear(ws, 'room')
    return socks, made


async def settle(*socks):
    """Let what is on its way arrive, and forget it."""

    for ws in socks:
        while True:
            try:
                await asyncio.wait_for(ws.recv(), 0.25)
            except asyncio.TimeoutError:
                break


def test_a_welcome_says_what_this_relay_can_do_and_how_long_the_code_lasts():
    async def test(url, relay, port):
        (host,), made = await room_of(url, ('Dan', 2))
        assert made['v'] == rooms.VERSION and set(made['features']) >= {'typing', 'marks', 'mentions', 'renew', 'expiry'}
        assert abs(made['codeEnds'] - (rooms.now_ms() + rooms.CODE_LIFE * 1000)) < 5000
        assert made['grace'] == int(rooms.AWAY_GRACE)
        await host.close()

    run(test)


def test_typing_reaches_the_others_now_and_then_and_stops():
    async def test(url, relay, port):
        (host, guest, old), made = await room_of(url, ('Dan', 2), ('Amina', 2), ('Juma', 0))
        await settle(host, guest, old)
        await say(guest, t='typing', on=True)
        typing = await hear(host, 'typing')
        assert typing == {'t': 'typing', 'from': typing['from'], 'name': 'Amina', 'on': True}
        # Said again at once: not passed on again (a device repeats it every
        # few seconds while typing goes on).
        await say(guest, t='typing', on=True)
        await nothing(host)
        # Dannify 4.17 never hears it, and the one typing does not hear itself.
        await nothing(old)
        await nothing(guest)
        await say(guest, t='typing', on=False)
        assert (await hear(host, 'typing'))['on'] is False
        await say(guest, t='typing', on=False)  # already stopped
        await nothing(host)
        # Typing, then gone: the others are told it stopped.
        await asyncio.sleep(rooms.TYPING_EVERY)
        await say(guest, t='typing', on=True)
        await hear(host, 'typing')
        await guest.close()
        assert (await hear(host, 'typing'))['on'] is False
        for ws in (host, old):
            await ws.close()

    run(test)


def test_typing_is_quiet_when_the_chat_is_off_for_guests():
    async def test(url, relay, port):
        (host, guest), made = await room_of(url, ('Dan', 2), ('Amina', 2))
        await say(host, t='chat', on=False)
        await settle(host, guest)
        await say(guest, t='typing', on=True)
        await nothing(host)
        await say(host, t='typing', on=True)
        assert (await hear(guest, 'typing'))['name'] == 'Dan'
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_a_message_is_marked_for_everyone_who_understands_marks():
    async def test(url, relay, port):
        (host, guest, old), made = await room_of(url, ('Dan', 2), ('Amina', 2), ('Juma', 0))
        await settle(host, guest, old)
        await say(guest, t='say', text='this one')
        said = await hear(host, 'said')
        await settle(guest, old)
        await say(host, t='mark', id=said['id'], e='\U0001f525')
        for ws in (host, guest):
            mark = await hear(ws, 'mark')
            assert mark['id'] == said['id'] and mark['e'] == '\U0001f525' and mark['on'] is True and mark['name'] == 'Dan'
        await nothing(old, 0.3)
        await asyncio.sleep(rooms.MARK_EVERY)
        await say(host, t='mark', id=said['id'], e='\U0001f525', on=False)
        assert (await hear(guest, 'mark'))['on'] is False
        # Not a message's id, not one of the marks, too soon: nothing.
        await asyncio.sleep(rooms.MARK_EVERY)
        await say(host, t='mark', id='<b>hi</b>', e='\U0001f525')
        await say(host, t='mark', id=said['id'], e='\U0001f4a9')
        await settle(guest)
        await say(host, t='mark', id=said['id'], e='❤️')
        await say(host, t='mark', id=said['id'], e='\U0001f602')
        assert (await hear(guest, 'mark'))['e'] == '❤️'
        await nothing(guest)
        for ws in (host, guest, old):
            await ws.close()

    run(test)


def test_a_mention_names_people_in_the_room_only():
    async def test(url, relay, port):
        (host, guest, old), made = await room_of(url, ('Dan', 2), ('Amina', 2), ('Juma', 0))
        ids = {m.name: m.id for m in relay.rooms[made['code']].members.values()}
        await settle(host, guest, old)
        await say(host, t='say', text='@Amina @Juma listen',
                  mentions=[ids['Amina'], ids['Juma'], ids['Amina'], 'deadbeef', ids['Dan'], 7])
        for ws in (host, guest, old):
            said = await hear(ws, 'said')
            assert said['mentions'] == [ids['Amina'], ids['Juma']]
        await asyncio.sleep(rooms.SAY_EVERY)
        await say(host, t='say', text='nobody', mentions='everyone')
        assert 'mentions' not in await hear(guest, 'said')
        for ws in (host, guest, old):
            await ws.close()

    run(test)


def test_a_new_code_ends_the_old_one_and_everyone_in_the_room_moves_to_it():
    async def test(url, relay, port):
        (host, guest, old), made = await room_of(url, ('Dan', 2), ('Amina', 2), ('Juma', 0))
        away = await connect(url)
        await say(away, t='join', code=made['code'], name='Wanjiru', v=2)
        mine = await hear(away, 'room')
        await away.close()
        await settle(host, guest, old)
        await say(guest, t='renew')  # only the host can
        await nothing(host)
        await say(host, t='renew')
        new = (await hear(host, 'code'))['code']
        assert new != made['code'] and len(new) == rooms.CODE_LEN
        key = (await hear(host, 'key'))['key']
        moved = await hear(guest, 'code')
        assert moved['code'] == new and moved['codeEnds'] > rooms.now_ms()
        # Dannify 4.17 is given a fresh welcome with the new code in it.
        welcome = await hear(old, 'room')
        assert welcome['code'] == new and welcome['you']['name'] == 'Juma'
        # Twice at once is once.
        await say(host, t='renew')
        await nothing(host)
        # The old code lets nobody new in, and says why to those who can hear it.
        for v, why in ((2, 'old-code'), (0, 'no-room')):
            async with connect(url) as late:
                await say(late, t='join', code=made['code'], name='Late', **({'v': v} if v else {}))
                assert (await hear(late))['code'] == why
        # Somebody of the room, away while it changed, still comes back.
        async with connect(url) as back:
            await say(back, t='join', code=made['code'], token=mine['token'], v=2)
            assert (await hear(back, 'room'))['code'] == new
        async with connect(url) as late:
            await say(late, t='join', code=new.lower(), name='Late')
            assert (await hear(late, 'room'))['code'] == new
        # The host's new key brings the room back under the new code.
        relay.rooms.clear()
        relay.retired.clear()
        async with connect(url) as again:
            await say(again, t='create', name='Dan', code=new, key=key, v=2)
            assert (await hear(again, 'room'))['code'] == new
        for ws in (host, guest, old):
            await ws.close()

    run(test)


def test_a_code_lets_new_people_in_for_its_life_and_its_own_people_always():
    async def test(url, relay, port):
        (host, guest), made = await room_of(url, ('Dan', 2), ('Amina', 2))
        async with connect(url) as g:
            await say(g, t='join', code=made['code'], name='Juma', v=2)
            first = await hear(g, 'room')
        relay.rooms[made['code']].code_at -= rooms.CODE_LIFE + 1
        for v, why in ((2, 'code-ended'), (0, 'no-room')):
            async with connect(url) as late:
                await say(late, t='join', code=made['code'], name='Late', **({'v': v} if v else {}))
                assert (await hear(late))['code'] == why
        async with connect(url) as back:
            await say(back, t='join', code=made['code'], token=first['token'], v=2)
            assert (await hear(back, 'room'))['you']['id'] == first['you']['id']
        # A new code starts a new life.
        await settle(host)
        await say(host, t='renew')
        new = (await hear(host, 'code'))['code']
        async with connect(url) as late:
            await say(late, t='join', code=new, name='Late', v=2)
            assert (await hear(late, 'room'))['code'] == new
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_a_key_brings_back_its_own_room_only_while_fresh():
    async def test(url, relay, port):
        (host,), made = await room_of(url, ('Dan', 2))
        await host.close()
        relay.rooms.clear()
        key = made['key']
        assert key.startswith('k2.')
        # Another code with this key, or a key changed by a letter: a new room.
        other = 'ABCDEF' if made['code'] != 'ABCDEF' else 'ABCDEG'
        forged = key[:-1] + ('0' if key[-1] != '0' else '1')
        for code, k in ((other, key), (made['code'], forged)):
            async with connect(url) as ws:
                await say(ws, t='create', name='X', code=code, key=k, v=2)
                got = await hear(ws, 'room')
                assert got['code'] not in (code, made['code'])
            relay.rooms.clear()
        # Too old: a new room with a new code.
        stale = int(rooms.time.time() - rooms.KEY_FRESH - 5)
        code_at = int(made['codeEnds'] / 1000 - rooms.CODE_LIFE)
        old_key = f"k2.{rooms._b36(code_at)}.{rooms._b36(stale)}.{relay.sign(made['code'], code_at, stale)}"
        async with connect(url) as ws:
            await say(ws, t='create', name='Dan', code=made['code'], key=old_key, v=2)
            assert (await hear(ws, 'room'))['code'] != made['code']
        relay.rooms.clear()
        # Fresh: the same code, and the same end to it.
        async with connect(url) as ws:
            await say(ws, t='create', name='Dan', code=made['code'], key=key, v=2)
            back = await hear(ws, 'room')
            assert back['code'] == made['code'] and abs(back['codeEnds'] - made['codeEnds']) < 2000

    run(test)


def test_keys_from_before_signed_keys_bring_rooms_back_just_after_a_deploy():
    async def test(url, relay, port):
        legacy = 'aB3' * 11  # what the relay before this one handed out
        async with connect(url) as ws:
            await say(ws, t='create', name='Dan', code='QWE234', key=legacy)
            got = await hear(ws, 'room')
            assert got['code'] == 'QWE234' and got['key'].startswith('k2.')
        async with connect(url) as thief:
            await say(thief, t='create', name='X', code='QWE234', key='another-old-key-0000')
            assert (await hear(thief))['code'] == 'taken'
        async with connect(url) as ws:
            await say(ws, t='create', name='Dan', code='QWE234', key=legacy)
            assert (await hear(ws, 'room'))['code'] == 'QWE234'
        relay.rooms.clear()
        relay.started -= rooms.LEGACY_KEYS_FOR + 1
        async with connect(url) as ws:
            await say(ws, t='create', name='Dan', code='QWE234', key=legacy)
            assert (await hear(ws, 'room'))['code'] != 'QWE234'

    run(test)


def test_the_host_is_handed_a_fresh_key_now_and_then():
    async def test(url, relay, port):
        (host,), made = await room_of(url, ('Dan', 0))
        await relay.sweep_once()
        await nothing(host, 0.3)
        relay.rooms[made['code']].key_sent -= rooms.KEY_REFRESH + 1
        await relay.sweep_once()
        assert (await hear(host, 'key'))['key'].startswith('k2.')
        await host.close()

    run(test)


def test_somebody_left_at_the_door_is_told_no_and_the_host_told_they_went():
    async def test(url, relay, port):
        (host,), made = await room_of(url, ('Dan', 2), ask=True)
        waiting = await connect(url)
        await say(waiting, t='join', code=made['code'], name='Amina', v=2)
        assert (await hear(waiting))['t'] == 'waiting'
        knock = await hear(host, 'knock')
        relay.rooms[made['code']].pending[knock['id']].joined -= rooms.DOOR_WAIT + 1
        await relay.sweep_once()
        assert (await hear(waiting, 'denied'))['why'] == 'wait'
        assert (await hear(host, 'knock-gone'))['id'] == knock['id']
        assert not relay.rooms[made['code']].pending
        # One who gives up waiting: the host is told too.
        async with connect(url) as other:
            await say(other, t='join', code=made['code'], name='Juma', v=2)
            knock = await hear(host, 'knock')
        assert (await hear(host, 'knock-gone'))['id'] == knock['id']
        await host.close()

    run(test)


def test_names_lose_what_would_turn_the_text_around():
    assert rooms.clean_name('‮Amina⁦') == 'Amina'
    assert rooms.clean_name('   ') == 'Listener'
    assert rooms.clean_code(' abc-234 ') == 'ABC234'


def test_dannify_4_17_in_a_room_with_a_newer_one_hears_what_it_always_did():
    async def test(url, relay, port):
        (old_host, new_guest), made = await room_of(url, ('Dan', 0), ('Amina', 2))
        assert 'key' in made and made['code']
        await settle(old_host, new_guest)
        await say(new_guest, t='typing', on=True)
        await say(new_guest, t='say', text='hello @Dan', mentions=[made['you']['id']])
        said = await hear(old_host)
        assert said['t'] == 'said' and said['text'] == 'hello @Dan'
        await say(old_host, t='state', state={'track': TRACK, 'playing': True, 'pos': 1, 'at': 1000})
        assert (await hear(new_guest, 'state'))['state']['playing'] is True
        await say(old_host, t='leave')
        assert (await hear(new_guest, 'key'))['key'].startswith('k2.')
        for ws in (old_host, new_guest):
            await ws.close()

    run(test)


def test_who_is_asking_is_read_past_the_proxies_not_from_what_the_client_wrote():
    # Behind Cloudflare and Render: the client's own address is the right-most
    # that is not a proxy; whatever it wrote itself sits to the left of it.
    assert rooms.client_address('203.0.113.9, 172.70.1.2, 10.24.1.5', '10.30.89.5') == '203.0.113.9'
    assert rooms.client_address('198.51.100.1, 203.0.113.9, 10.24.1.5', '10.30.89.5') == '203.0.113.9'
    assert rooms.client_address('203.0.113.9', '10.30.89.5') == '203.0.113.9'
    assert rooms.client_address('2001:db8::7, 2606:4700::1', '10.0.0.1') == '2001:db8::7'
    # Reached directly: the connection says who it is, the header nothing.
    assert rooms.client_address('198.51.100.1', '203.0.113.50') == '203.0.113.50'
    # Nothing but proxies, or nonsense on the way: the connection's address.
    assert rooms.client_address('', '127.0.0.1') == '127.0.0.1'
    assert rooms.client_address('nonsense, 10.1.1.1', '10.2.2.2') == '10.2.2.2'


def test_wrong_codes_count_against_the_client_whatever_it_writes_in_the_header():
    async def test(url, relay, port):
        for i in range(rooms.FAIL_LIMIT):
            spoof = {'X-Forwarded-For': f'198.51.100.{i}, 203.0.113.9'}
            async with connect(url, additional_headers=spoof) as ws:
                await say(ws, t='join', code='ZZZZZZ', name='x')
                assert (await hear(ws))['code'] == 'no-room'
        async with connect(url, additional_headers={'X-Forwarded-For': '192.0.2.77, 203.0.113.9'}) as ws:
            await say(ws, t='join', code='ZZZZZZ', name='x')
            assert (await hear(ws))['code'] == 'slow-down'
        assert set(relay.fails) == {'203.0.113.9'}

    run(test)


def test_one_address_cannot_take_every_room(monkeypatch):
    async def test(url, relay, port):
        held = []
        for _ in range(rooms.CREATE_LIMIT):
            ws = await connect(url)
            held.append(ws)
            await say(ws, t='create', name='Dan')
            await hear(ws, 'room')
        async with connect(url) as ws:
            await say(ws, t='create', name='Dan')
            refused = await hear(ws)
            assert refused['code'] == 'slow-down' and 0 < refused['wait'] <= rooms.CREATE_WINDOW + 1
        assert len(relay.rooms) == rooms.CREATE_LIMIT
        # Another address still can.
        async with connect(url, additional_headers={'X-Forwarded-For': '203.0.113.20'}) as ws:
            await say(ws, t='create', name='Amina')
            assert (await hear(ws))['t'] == 'room'
        for ws in held:
            await ws.close()

    run(test)


def test_one_address_cannot_hold_every_connection(monkeypatch):
    monkeypatch.setattr(rooms, 'MAX_PER_ADDRESS', 3)

    async def test(url, relay, port):
        held = [await connect(url) for _ in range(3)]
        for ws in held:
            await say(ws, t='ping', c=1)
            await hear(ws, 'pong')
        extra = await connect(url)
        with pytest.raises(ConnectionClosed) as closed:
            await extra.recv()
        assert closed.value.rcvd.code == 1013
        await held[0].close()
        while relay.open.get('127.0.0.1') != 2:
            await asyncio.sleep(0.02)
        async with connect(url) as again:
            await say(again, t='ping', c=2)
            assert (await hear(again, 'pong'))['c'] == 2
        for ws in held[1:]:
            await ws.close()
        while relay.open:
            await asyncio.sleep(0.02)

    run(test)


def test_a_message_nested_too_deep_is_ignored_and_the_connection_goes_on():
    async def test(url, relay, port):
        async with connect(url) as ws:
            await ws.send('[' * 30000)
            await say(ws, t='ping', c=7)
            assert (await hear(ws, 'pong'))['c'] == 7

    run(test)


# --- 5.0: built to stay up -----------------------------------------------------


def test_health_answers_for_render():
    async def test(url, relay, port):
        status, headers, body = await asyncio.to_thread(get, port, '/health')
        assert status == 200
        assert json.loads(body) == {'ok': True}
        assert headers['Cache-Control'] == 'no-store'

    run(test)


def test_many_people_behind_one_address_all_get_in():
    # Mobile networks put many users behind one public address.
    async def test(url, relay, port):
        held = [await connect(url) for _ in range(60)]
        for i, ws in enumerate(held):
            await say(ws, t='ping', c=i)
            assert (await hear(ws, 'pong'))['c'] == i
        for ws in held:
            await ws.close()

    run(test)


def test_one_address_opening_connections_too_fast_waits(monkeypatch):
    monkeypatch.setattr(rooms, 'NEW_PER_MINUTE', 3)

    async def test(url, relay, port):
        held = [await connect(url) for _ in range(3)]
        extra = await connect(url)
        with pytest.raises(ConnectionClosed) as closed:
            await extra.recv()
        assert closed.value.rcvd.code == 1013
        for ws in held:
            await ws.close()

    run(test)


def test_a_restart_tells_everyone_to_come_back():
    async def test(url, relay, port):
        async with connect(url) as host:
            await say(host, t='create', name='Dan')
            await hear(host, 'room')
            await relay.shutdown()
            with pytest.raises(ConnectionClosed) as closed:
                await host.recv()
            assert closed.value.rcvd.code == 1012

    run(test)


class _StuckSocket:
    """A connection whose other end never reads: every send waits forever."""

    def __init__(self):
        self.sent = []
        self.closed = None

    async def send(self, text):
        self.sent.append(text)
        await asyncio.Event().wait()

    async def close(self, code=1000, reason=''):
        self.closed = (code, reason)


def test_a_member_who_never_reads_does_not_hold_up_anyone():
    async def go():
        ws = _StuckSocket()
        out = rooms.Outbox(ws, size=4)
        for i in range(4):
            assert out.put({'t': 'typing', 'i': i}, droppable=True) is True
        # Full: what can go is dropped, at once, and the connection stays.
        assert out.put({'t': 'typing', 'i': 99}, droppable=True) is False
        assert ws.closed is None
        # Something that must arrive and cannot: the connection is closed.
        assert out.put({'t': 'state'}, droppable=False) is False
        await asyncio.sleep(0)
        assert ws.closed == (1013, 'too slow')
        out.stop()

    asyncio.run(asyncio.wait_for(go(), 5))


def test_a_slow_member_does_not_delay_the_room():
    async def test(url, relay, port):
        async with connect(url) as host, connect(url) as fast:
            await say(host, t='create', name='Dan')
            code = (await hear(host, 'room'))['code']
            await say(fast, t='join', code=code, name='Amina')
            await hear(fast, 'room')
            room = relay.rooms[code]
            # A third member whose connection is stuck.
            stuck = rooms.Member(id='stuckmem', name='Slow', token='t' * 16, ws=_StuckSocket(), v=2)
            relay.outboxes[stuck.ws] = rooms.Outbox(stuck.ws)
            room.members[stuck.id] = stuck
            started = asyncio.get_running_loop().time()
            await say(host, t='state', state={'track': TRACK, 'playing': True, 'pos': 1, 'at': 1})
            await hear(fast, 'state')
            assert asyncio.get_running_loop().time() - started < 1
            relay.outboxes.pop(stuck.ws).stop()

    run(test)


# --- 5.0: every app's live line, for the owner's switches ------------------------

HELLO = {'t': 'hello', 'v': 3, 'app': {'id': 'a' * 32, 'platform': 'android', 'version': '5.0.0', 'device': 'Galaxy S23'}}
OWNER = 'test-owner-token-' + 'x' * 32
FILE = {'kind': 'control', 'version': 12, 'raw': 'eyJ2ZXJzaW9uIjogMTJ9', 'sig': 'c2ln'}


def test_an_app_says_hello_and_gets_what_is_in_force():
    async def test(url, relay, port):
        relay.latest['control'] = dict(FILE)
        async with connect(url) as app:
            await say(app, **HELLO, have={'control': 3})
            hi = await hear(app, 'hi')
            assert hi['push'] == [FILE]
            assert isinstance(hi['now'], int)
        async with connect(url) as fresh:
            await say(fresh, **HELLO, have={'control': 12})
            assert (await hear(fresh, 'hi'))['push'] == []

    run(test)


def test_the_owner_pushes_and_every_app_has_it_at_once(monkeypatch):
    monkeypatch.setenv('ROOMS_STATS_TOKEN', OWNER)

    async def test(url, relay, port):
        async with connect(url) as one, connect(url) as two, connect(url) as owner:
            for ws in (one, two):
                await say(ws, **HELLO)
                await hear(ws, 'hi')
            await say(owner, t='owner', token=OWNER)
            assert (await hear(owner, 'owner'))['ok'] is True
            await say(owner, t='push', **FILE)
            assert (await hear(owner, 'pushed'))['to'] == 2
            for ws in (one, two):
                got = await hear(ws, 'push', timeout=1)
                assert {k: got[k] for k in FILE} == FILE
            # An older file than the one in force is not passed on.
            await say(owner, t='push', **{**FILE, 'version': 11})
            assert (await hear(owner, 'error'))['code'] == 'older'
            await nothing(one)

    run(test)


def test_pushing_needs_the_owner_token(monkeypatch):
    monkeypatch.setenv('ROOMS_STATS_TOKEN', OWNER)

    async def test(url, relay, port):
        async with connect(url) as app, connect(url) as stranger:
            await say(app, **HELLO)
            await hear(app, 'hi')
            await say(stranger, t='owner', token='wrong')
            assert (await hear(stranger, 'owner'))['ok'] is False
            await say(stranger, t='push', **FILE)
            await nothing(app)
            assert 'control' not in relay.latest

    run(test)


def test_apps_say_what_they_applied_and_the_owner_sees_the_counts(monkeypatch):
    monkeypatch.setenv('ROOMS_STATS_TOKEN', OWNER)

    async def test(url, relay, port):
        async with connect(url) as phone, connect(url) as laptop:
            await say(phone, **HELLO)
            await hear(phone, 'hi')
            await say(laptop, t='hello', v=3, app={'id': 'b' * 32, 'platform': 'windows', 'version': '5.0.0'})
            await hear(laptop, 'hi')
            for ws in (phone, laptop):
                await say(ws, t='applied', kind='control', version=12)
            await say(phone, t='applied', kind='control', version=12)  # once per app
            await asyncio.sleep(0.2)
            status, headers, body = await asyncio.to_thread(get, port, '/stats', {'Authorization': f'Bearer {OWNER}'})
            stats = json.loads(body)
            assert stats['apps']['online'] == 2
            assert stats['apps']['platforms'] == {'android': 1, 'windows': 1}
            assert stats['apps']['versions'] == {'5.0.0': 2}
            assert stats['applied']['control'] == {'12': 2}

    run(test)


def test_an_app_on_the_line_can_still_make_a_room():
    async def test(url, relay, port):
        async with connect(url) as app:
            await say(app, **HELLO)
            await hear(app, 'hi')
            await say(app, t='create', name='Dan')
            assert (await hear(app, 'room'))['code']

    run(test)


# --- 5.0: rooms v3 (roles, what members may do, handoff, a pause too long, chat) ---


async def room_v3(url, *names, v=3):
    """A v3 room with its host and guests: (code, [sockets], [ids])."""

    host = await connect(url)
    await say(host, t='create', name=names[0], v=v)
    made = await hear(host, 'room')
    sockets, ids = [host], [made['you']['id']]
    for name in names[1:]:
        ws = await connect(url)
        await say(ws, t='join', code=made['code'], name=name, v=v)
        welcome = await hear(ws, 'room')
        sockets.append(ws)
        ids.append(welcome['you']['id'])
    return made['code'], sockets, ids


async def roles_of(ws, wanted=None):
    """The roles in the next 'members' (when *wanted*, the first that has it)."""

    while True:
        members = await hear(ws, 'members')
        roles = {m['id']: m['role'] for m in members['members']}
        if wanted is None or wanted.items() <= roles.items():
            return roles, members


def test_a_v3_room_says_who_is_who_and_what_members_may_do():
    async def test(url, relay, port):
        code, (host, guest), (hid, gid) = await room_v3(url, 'Dan', 'Amina')
        roles, members = await roles_of(host, {gid: 'member'})
        assert roles == {hid: 'admin', gid: 'member'}
        assert members['perms'] == rooms.DEFAULT_PERMS
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_a_member_may_control_only_what_the_admin_allows():
    async def test(url, relay, port):
        code, (host, guest), (hid, gid) = await room_v3(url, 'Dan', 'Amina')
        await hear(host, 'members')
        await say(guest, t='cmd', do='pause')
        assert (await hear(guest, 'error'))['code'] == 'not-allowed'
        await nothing(host)
        await say(host, t='perms', perms={'control': 'everyone'})
        while (await hear(guest, 'members'))['perms']['control'] != 'everyone':
            pass
        await say(guest, t='cmd', do='pause')
        cmd = await hear(host, 'cmd')
        assert (cmd['do'], cmd['from']) == ('pause', gid)
        # Queueing a song is its own permission, open to everyone by default.
        await say(guest, t='cmd', do='queue', track=TRACK)
        assert (await hear(host, 'cmd'))['track']['id'] == TRACK['id']
        # A member cannot change what members may do.
        await say(guest, t='perms', perms={'control': 'admin'})
        await nothing(host)
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_a_co_admin_controls_by_default_and_takes_over_before_older_members(monkeypatch):
    monkeypatch.setattr(rooms, 'AWAY_GRACE', 0.3)

    async def test(url, relay, port):
        code, (host, early, later), (hid, eid, lid) = await room_v3(url, 'Dan', 'Amina', 'Juma')
        await say(host, t='role', id=lid, role='co')
        await roles_of(later, {lid: 'co'})
        await say(later, t='cmd', do='next')
        assert (await hear(host, 'cmd'))['do'] == 'next'
        await host.close()
        await asyncio.sleep(0.4)
        await relay.sweep_once()
        changed = await hear(early, 'host')
        assert (changed['host'], changed['why']) == (lid, 'away')
        assert (await hear(later, 'key'))['key']
        for ws in (early, later):
            await ws.close()

    run(test)


def test_music_paused_too_long_is_ended_but_the_room_and_chat_stay(monkeypatch):
    monkeypatch.setattr(rooms, 'IDLE_REMIND', 0.2)
    monkeypatch.setattr(rooms, 'IDLE_END', 0.5)

    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        await say(host, t='state', state={'track': TRACK, 'playing': False, 'pos': 10, 'at': 1})
        await hear(guest, 'state')
        await asyncio.sleep(0.25)
        await relay.sweep_once()
        remind = await hear(guest, 'idle')
        assert remind['stage'] == 'remind' and remind['ends'] > remind['now']
        await asyncio.sleep(0.3)
        await relay.sweep_once()
        assert (await hear(guest, 'idle'))['stage'] == 'ended'
        assert relay.rooms[code].state is None
        await say(guest, t='say', text='still here')
        assert (await hear(host, 'said'))['text'] == 'still here'
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_playing_again_stops_the_idle_clock(monkeypatch):
    monkeypatch.setattr(rooms, 'IDLE_REMIND', 0.2)
    monkeypatch.setattr(rooms, 'IDLE_END', 0.4)

    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        await say(host, t='state', state={'track': TRACK, 'playing': False, 'pos': 10, 'at': 1})
        await hear(guest, 'state')
        await say(host, t='state', state={'track': TRACK, 'playing': True, 'pos': 10, 'at': 2})
        await hear(guest, 'state')
        await asyncio.sleep(0.5)
        await relay.sweep_once()
        assert relay.rooms[code].state['playing'] is True
        for kind in ('idle',):
            try:
                while True:
                    msg = json.loads(await asyncio.wait_for(guest.recv(), 0.3))
                    assert msg['t'] != kind
            except asyncio.TimeoutError:
                pass
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_a_message_can_be_edited_or_unsent_by_its_writer_within_the_window(monkeypatch):
    async def test(url, relay, port):
        code, (host, guest), (hid, gid) = await room_v3(url, 'Dan', 'Amina')
        await say(guest, t='say', text='helo')
        said = await hear(host, 'said')
        await say(host, t='edit', id=said['id'], text='not mine')
        assert (await hear(host, 'error'))['code'] == 'not-yours'
        await say(guest, t='edit', id=said['id'], text='hello')
        edited = await hear(host, 'edited')
        assert (edited['id'], edited['text']) == (said['id'], 'hello')
        monkeypatch.setattr(rooms, 'EDIT_WINDOW', 0.1)
        await asyncio.sleep(0.15)
        await say(guest, t='edit', id=said['id'], text='too late')
        assert (await hear(guest, 'error'))['code'] == 'too-late'
        monkeypatch.setattr(rooms, 'EDIT_WINDOW', 60)
        await say(guest, t='unsend', id=said['id'])
        assert (await hear(host, 'unsent'))['id'] == said['id']
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_replies_and_stickers_pass_on_and_old_devices_get_words_they_show():
    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        old = await connect(url)
        await say(old, t='join', code=code, name='Old')  # a 4.17 device: v1
        await hear(old, 'room')
        await say(host, t='say', text='first')
        first = await hear(guest, 'said')
        await hear(old, 'said')
        await hear(host, 'said')  # its own, as everyone in the room gets it
        await say(guest, t='say', text='an answer', re=first['id'])
        assert (await hear(host, 'said'))['re'] == first['id']
        await hear(old, 'said')
        await asyncio.sleep(1)  # one message each 0.8 s
        await say(guest, t='say', sticker='dannify/heart')
        new = await hear(host, 'said')
        assert (new['sticker'], new['text']) == ('dannify/heart', '')
        legacy = await hear(old, 'said')
        assert 'sticker' not in legacy and legacy['text'] == '(sticker)'
        await say(host, t='perms', perms={'chat': 'co'})
        assert (await hear(old, 'members'))['t'] == 'members'
        for ws in (host, guest, old):
            await ws.close()

    run(test)


def test_coming_back_after_a_drop_brings_the_messages_missed_with_their_edits():
    async def test(url, relay, port):
        host = await connect(url)
        await say(host, t='create', name='Dan', v=3)
        made = await hear(host, 'room')
        guest = await connect(url)
        await say(guest, t='join', code=made['code'], name='Amina', v=3)
        mine = await hear(guest, 'room')
        await say(host, t='say', text='before')
        seen = await hear(guest, 'said')
        await hear(host, 'said')  # its own
        await guest.close()  # a phone put away: the line drops
        await asyncio.sleep(0.9)
        await say(host, t='say', text='while away')
        missed = await hear(host, 'said')
        await asyncio.sleep(0.9)
        await say(host, t='say', text='also missed')
        later = await hear(host, 'said')
        await say(host, t='edit', id=missed['id'], text='while you were away')
        await say(host, t='unsend', id=later['id'])
        await hear(host, 'unsent')
        back = await connect(url)
        await say(back, t='join', code=made['code'], token=mine['token'], v=3, since=seen['at'])
        await hear(back, 'room')
        history = await hear(back, 'history')
        items = {i['id']: i for i in history['items']}
        assert seen['id'] not in items  # seen already
        assert items[missed['id']]['text'] == 'while you were away' and items[missed['id']]['edited']
        assert items[later['id']]['unsent'] and items[later['id']]['text'] == ''
        # A newcomer is not shown what was said before it came.
        new = await connect(url)
        await say(new, t='join', code=made['code'], name='New', v=3, since=0)
        await hear(new, 'room')
        await say(host, t='say', text='hello all')
        assert (await hear(new, 'said'))['text'] == 'hello all'
        for ws in (host, back, new):
            await ws.close()

    run(test)


def test_a_few_messages_at_once_pass_and_more_are_told_to_wait():
    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        for n in range(rooms.SAY_BURST):
            await say(guest, t='say', text=f'quick {n}')
        texts = [(await hear(host, 'said'))['text'] for _ in range(rooms.SAY_BURST)]
        assert texts == [f'quick {n}' for n in range(rooms.SAY_BURST)]
        await say(guest, t='say', text='one too many')
        refused = await hear(guest, 'error')
        assert refused['code'] == 'too-fast' and 0 < refused['wait'] <= rooms.SAY_EVERY
        await asyncio.sleep(refused['wait'] + 0.05)
        await say(guest, t='say', text='after waiting')
        assert (await hear(host, 'said'))['text'] == 'after waiting'
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_asking_again_and_again_while_told_to_wait_earns_nothing():
    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        for n in range(rooms.SAY_BURST):
            await say(guest, t='say', text=f'quick {n}')
        for _ in range(rooms.SAY_BURST):
            await hear(host, 'said')
        refused = 0
        for _ in range(4):  # within one SAY_EVERY: at most one more gets through
            await asyncio.sleep(rooms.SAY_EVERY / 5)
            await say(guest, t='say', text='again')
        got = 0
        while True:
            try:
                await hear(host, 'said', timeout=0.3)
                got += 1
            except asyncio.TimeoutError:
                break
        assert got <= 1
        for ws in (host, guest):
            await ws.close()

    run(test)


LYRICS = {
    't': 'lyrics', 'video_id': 'dQw4w9WgXcQ', 'title': 'A song', 'artist': 'Someone', 'synced': True,
    'lines': [{'t': 1.5, 'text': 'first line'}, {'t': 4.25, 'text': 'second line'}],
}


def test_lyrics_from_an_app_go_to_the_owner_for_a_look(monkeypatch):
    monkeypatch.setenv('ROOMS_STATS_TOKEN', OWNER)
    monkeypatch.setenv('CONTROL_URL', 'https://control.test')
    monkeypatch.setattr(rooms, 'LYRICS_TRIES', (0, 0))
    sent = []
    answers = [503, 202]

    def post(url, body, token):
        sent.append((url, json.loads(body), token))
        return answers.pop(0)

    monkeypatch.setattr(rooms, 'post_json', post)

    async def test(url, relay, port):
        app_id = 'ab' * 16
        async with connect(url) as app:
            await say(app, t='lyrics', **{k: v for k, v in LYRICS.items() if k != 't'})  # before hello: nothing
            await say(app, t='hello', v=3, app={'id': app_id, 'platform': 'android', 'version': '5.0.0'})
            await hear(app, 'hi')
            await say(app, **{**LYRICS, 'lines': [{'t': 5, 'text': 'x'}, {'t': 2, 'text': 'backwards'}]})
            assert (await hear(app, 'error'))['code'] == 'bad-lyrics'
            await say(app, **LYRICS)
            assert (await hear(app, 'lyrics-taken'))['video_id'] == 'dQw4w9WgXcQ'
            await say(app, **LYRICS)
            assert (await hear(app, 'error'))['code'] == 'slow-down'
        assert len(sent) == 2  # asked again while the site woke
        where, item, token = sent[-1]
        assert (where, token) == ('https://control.test/api/lyrics', OWNER)
        assert item['from_app'] == app_id and item['lines'][1] == {'t': 4.25, 'text': 'second line'}
        assert set(item) == {'video_id', 'title', 'artist', 'lines', 'synced', 'from_app', 'submitted_at'}

    run(test)


PNG = b'\x89PNG\r\n\x1a\n' + bytes(range(256)) * 400  # about 100 KB, three parts


async def send_media(ws, data, kind='image', mime='image/png', name='photo.png', **extra):
    """Send *data* to the room as the app does: start, then each part as
    the last is taken. The id."""

    import base64

    await say(ws, t='media-start', kind=kind, mime=mime, name=name, size=len(data), **extra)
    go = await hear(ws, 'media-go')
    part = go['part']
    for n, at in enumerate(range(0, len(data), part)):
        await say(ws, t='media-part', id=go['id'], n=n, data=base64.b64encode(data[at:at + part]).decode('ascii'))
        await hear(ws, 'media-ok')
    return go['id']


def test_a_picture_goes_to_the_room_in_parts_and_is_fetched_by_its_link():
    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        old = await connect(url)
        await say(old, t='join', code=code, name='Old')  # a 4.17 device
        await hear(old, 'room')
        mid = await send_media(host, PNG, w=640, h=480, preview='data:image/jpeg;base64,AAAA')
        said = await hear(guest, 'said')
        assert said['media'] == {'id': mid, 'kind': 'image', 'name': 'photo.png', 'mime': 'image/png',
                                 'size': len(PNG), 'w': 640, 'h': 480, 'preview': 'data:image/jpeg;base64,AAAA'}
        legacy = await hear(old, 'said')
        assert 'media' not in legacy and legacy['text'] == '(picture)'
        status, headers, body = await asyncio.to_thread(get, port, f'/m/{mid}')
        assert status == 200 and body == PNG
        assert headers['Content-Type'] == 'image/png' and headers['X-Content-Type-Options'] == 'nosniff'
        assert (await asyncio.to_thread(get, port, '/m/' + 'x' * 24))[0] == 404
        # Unsent: gone for everyone, the link too.
        await say(host, t='unsend', id=said['id'])
        await hear(guest, 'unsent')
        assert (await asyncio.to_thread(get, port, f'/m/{mid}'))[0] == 404
        for ws in (host, guest, old):
            await ws.close()

    run(test)


def test_a_file_is_fetched_as_a_download_whatever_it_claims_to_be():
    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        doc = b'<html><script>alert(1)</script></html>'
        mid = await send_media(guest, doc, kind='file', mime='text/html', name='../../notes<1>.html')
        said = await hear(host, 'said')
        assert said['media']['name'] == 'notes1.html' and said['media']['kind'] == 'file'
        status, headers, body = await asyncio.to_thread(get, port, f'/m/{mid}')
        assert status == 200 and body == doc
        assert headers['Content-Type'] == 'application/octet-stream'
        assert headers['Content-Disposition'].startswith('attachment;')
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_what_is_too_big_not_a_picture_or_not_allowed_is_refused():
    import base64

    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        await say(guest, t='media-start', kind='image', mime='image/png', name='big.png', size=rooms.IMAGE_MAX + 1)
        refused = await hear(guest, 'error')
        assert (refused['code'], refused['most']) == ('too-big', rooms.IMAGE_MAX)
        await say(guest, t='media-start', kind='image', mime='image/svg+xml', name='x.svg', size=10)
        assert (await hear(guest, 'error'))['code'] == 'bad-media'
        # Says it is a PNG and is not one: dropped at the end.
        await asyncio.sleep(rooms.SAY_EVERY)
        await say(guest, t='media-start', kind='image', mime='image/png', name='fake.png', size=10)
        go = await hear(guest, 'media-go')
        await say(guest, t='media-part', id=go['id'], n=0, data=base64.b64encode(b'0123456789').decode('ascii'))
        assert (await hear(guest, 'error'))['code'] == 'bad-media'
        assert go['id'] not in relay.media and relay.media_bytes == 0
        # The admin keeps pictures to themselves.
        await say(host, t='perms', perms={'media': 'admin'})
        await hear(guest, 'members')
        await say(guest, t='media-start', kind='image', mime='image/png', name='p.png', size=len(PNG))
        assert (await hear(guest, 'error'))['code'] == 'not-allowed'
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_pictures_are_let_go_when_their_time_is_up_or_the_room_closes(monkeypatch):
    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        mid = await send_media(host, PNG)
        assert relay.media_bytes == len(PNG)
        monkeypatch.setattr(rooms, 'MEDIA_KEPT', 0)
        await relay.sweep_once()
        assert mid not in relay.media and relay.media_bytes == 0
        assert (await asyncio.to_thread(get, port, f'/m/{mid}'))[0] == 404
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_after_a_restart_coming_back_to_rooms_now_gone_is_not_guessing(monkeypatch):
    async def test(url, relay, port):
        for _ in range(12):  # a household's devices, all at once, more than the limit
            async with connect(url) as ws:
                await say(ws, t='join', code='ABC234', token='kept-token-' + 'x' * 10, name='Back')
                assert (await hear(ws, 'error'))['code'] == 'no-room'
        async with connect(url) as fresh:
            await say(fresh, t='join', code='ABC235', name='Someone')
            assert (await hear(fresh, 'error'))['code'] == 'no-room'  # not slow-down
        # Once that grace is over, a token is no way round the count.
        monkeypatch.setattr(relay, 'started', 0.0)
        for _ in range(12):
            async with connect(url) as ws:
                await say(ws, t='join', code='ABC234', token='kept-token-' + 'x' * 10, name='Back')
                found = await hear(ws, 'error')
        assert found['code'] == 'slow-down'

    run(test)


# --- 5.0: device control (a household's route, and mailboxes for pairing) ---------

R1, R2 = '1f' * 16, '2e' * 16  # route proofs of two households
P1, P2 = 'a1' * 16, 'b2' * 16  # pairing mailboxes


def app_hello(n, platform='windows'):
    return {'t': 'hello', 'v': 3, 'app': {'id': f'{n:032x}', 'platform': platform, 'version': '5.0.0'}}


async def on_line(url, n):
    """An app on its line, after hello."""

    ws = await connect(url)
    await say(ws, **app_hello(n))
    await hear(ws, 'hi')
    return ws


async def device(url, n, r=R1):
    """An app on its household's route: (socket, its dev-subbed)."""

    ws = await on_line(url, n)
    await say(ws, t='dev-sub', v=1, r=r)
    return ws, await hear(ws, 'dev-subbed')


async def close_all(*sockets):
    for ws in sockets:
        await ws.close()


def test_hi_names_dev_and_pair():
    async def test(url, relay, port):
        async with connect(url) as app:
            await say(app, **app_hello(1))
            assert {'dev', 'pair'} <= set((await hear(app, 'hi'))['features'])

    run(test)


def test_devices_on_one_route_hear_each_other_and_no_one_else():
    import hashlib
    import re

    async def test(url, relay, port):
        (a, sa), (b, sb), (other, so) = await device(url, 1), await device(url, 2), await device(url, 3, R2)
        assert (sa['n'], sb['n'], so['n']) == (0, 1, 0)
        assert sa['c'] != sb['c'] and all(re.fullmatch('[0-9a-f]{8}', s['c']) for s in (sa, sb, so))
        # Known here by a hash of the proof, never by the proof itself.
        assert set(relay.routes) == {hashlib.sha256(bytes.fromhex(r)).hexdigest()[:32] for r in (R1, R2)}
        await say(a, t='dev', b='c2VhbGVk')
        assert await hear(b, 'dev') == {'t': 'dev', 'c': sa['c'], 'b': 'c2VhbGVk'}
        await say(b, t='dev', b='YW5zd2Vy')
        assert await hear(a, 'dev') == {'t': 'dev', 'c': sb['c'], 'b': 'YW5zd2Vy'}
        await nothing(a)  # never its own back
        await nothing(other)
        await close_all(a, b, other)

    run(test)


def test_dev_sub_needs_hello_first():
    async def test(url, relay, port):
        async with connect(url) as ws:
            await say(ws, t='dev-sub', v=1, r=R1)
            await say(ws, t='pair-open', p=P1)
            await nothing(ws)
            assert not relay.routes and not relay.pairs
            await say(ws, **app_hello(1))
            await hear(ws, 'hi')
            await say(ws, t='dev-sub', v=1, r=R1)
            assert (await hear(ws, 'dev-subbed'))['n'] == 0
            # A proof that is not one is refused.
            await say(ws, t='dev-sub', v=1, r=R1.upper())
            assert (await hear(ws, 'error'))['code'] == 'bad-dev'
            await say(ws, t='dev-sub', v=1, r=R1 + '\n')
            assert (await hear(ws, 'error'))['code'] == 'bad-dev'

    run(test)


def test_a_device_leaving_is_told_to_the_rest():
    async def test(url, relay, port):
        (a, sa), (b, sb), (c, sc) = await device(url, 1), await device(url, 2), await device(url, 3)
        await a.close()
        assert await hear(b, 'dev-left') == {'t': 'dev-left', 'c': sa['c']}
        assert (await hear(c, 'dev-left'))['c'] == sa['c']
        await say(b, t='dev-unsub')
        assert (await hear(c, 'dev-left'))['c'] == sb['c']
        await say(c, t='dev', b='eA')
        await nothing(b)  # off the route: hears nothing on it
        # Moving to another household's route is leaving this one.
        await say(b, t='dev-sub', v=1, r=R1)
        sb = await hear(b, 'dev-subbed')
        await say(b, t='dev-sub', v=1, r=R2)
        assert (await hear(b, 'dev-subbed'))['n'] == 0
        assert (await hear(c, 'dev-left'))['c'] == sb['c']
        await close_all(b, c)
        await asyncio.sleep(0.2)
        assert not relay.routes and not relay.on_route

    run(test)


def test_a_route_holds_twelve():
    async def test(url, relay, port):
        held = [await device(url, n) for n in range(rooms.DEV_PER_ROUTE)]
        assert held[-1][1]['n'] == rooms.DEV_PER_ROUTE - 1
        extra = await on_line(url, 99)
        await say(extra, t='dev-sub', v=1, r=R1)
        assert (await hear(extra, 'error'))['code'] == 'route-full'
        await say(extra, t='dev-sub', v=1, r=R2)  # another household is its own
        assert (await hear(extra, 'dev-subbed'))['n'] == 0
        await held[0][0].close()
        await hear(held[1][0], 'dev-left')
        await say(extra, t='dev-sub', v=1, r=R1)
        assert (await hear(extra, 'dev-subbed'))['n'] == rooms.DEV_PER_ROUTE - 1
        await close_all(extra, *(ws for ws, _ in held[1:]))

    run(test)


def test_big_or_fast_boxes_are_refused_and_the_line_stays_open():
    async def test(url, relay, port):
        (a, _), (b, _) = await device(url, 1), await device(url, 2)
        await say(a, t='dev', b='A' * (rooms.DEV_BOX + 1))
        assert (await hear(a, 'error'))['code'] == 'too-big'
        await nothing(b)
        for n in range(20):
            await say(a, t='dev', b=f'x{n}')
        got = []
        while True:
            try:
                got.append((await hear(b, 'dev', timeout=0.5))['b'])
            except asyncio.TimeoutError:
                break
        refused = 0
        while True:
            try:
                told = await hear(a, 'error', timeout=0.5)
            except asyncio.TimeoutError:
                break
            assert (told['code'], told['do']) == ('slow-down', 'dev')
            refused += 1
        # A burst passes, the rest are refused, and nothing is closed.
        assert got == [f'x{n}' for n in range(len(got))] and len(got) + refused == 20 and refused >= 5
        await say(a, t='ping', c=7)
        assert (await hear(a, 'pong'))['c'] == 7
        await asyncio.sleep(0.3)
        await say(a, t='dev', b='later')
        assert (await hear(b, 'dev'))['b'] == 'later'
        await close_all(a, b)

    run(test)


def test_a_pairing_carries_six_frames_between_door_and_first_visitor():
    async def test(url, relay, port):
        door, visitor, second = await on_line(url, 1), await on_line(url, 2), await on_line(url, 3)
        await say(door, t='pair-open', p=P1)
        assert await hear(door, 'pair-open') == {'t': 'pair-open', 'p': P1, 'ok': True, 'life': rooms.PAIR_LIFE}
        await say(visitor, t='pair', p=P1, b='am9pbg')
        assert await hear(door, 'pair') == {'t': 'pair', 'p': P1, 'b': 'am9pbg'}
        await say(second, t='pair', p=P1, b='bWU')
        told = await hear(second, 'error')
        assert (told['code'], told['p']) == ('pair-used', P1)
        await nothing(door)
        for n in range(1, rooms.PAIR_FRAMES):
            sender, receiver = (door, visitor) if n % 2 else (visitor, door)
            await say(sender, t='pair', p=P1, b=f'f{n}')
            assert (await hear(receiver, 'pair'))['b'] == f'f{n}'
        await say(door, t='pair', p=P1, b='seventh')
        assert (await hear(door, 'error'))['code'] == 'pair-used'
        await nothing(visitor)
        # The door closes a pairing: the visitor is told, and the code is spent.
        await say(door, t='pair-open', p=P2)
        await hear(door, 'pair-open')
        await say(visitor, t='pair', p=P2, b='aGk')
        await hear(door, 'pair')
        await say(door, t='pair-close', p=P2)
        assert await hear(visitor, 'pair-close') == {'t': 'pair-close', 'p': P2}
        await say(second, t='pair', p=P2, b='aGk')
        assert (await hear(second, 'error'))['code'] == 'pair-used'
        # One nobody came to is gone when its life is.
        p3 = 'c3' * 16
        await say(door, t='pair-open', p=p3)
        await hear(door, 'pair-open')
        relay.pairs[p3].at -= rooms.PAIR_LIFE + 1
        await relay.sweep_once()
        assert await hear(door, 'pair-close') == {'t': 'pair-close', 'p': p3, 'why': 'ended'}
        assert p3 not in relay.pairs
        await say(visitor, t='pair', p=p3, b='bGF0ZQ')
        assert (await hear(visitor, 'error'))['code'] == 'pair-gone'
        await close_all(door, visitor, second)

    run(test)


def test_a_door_going_away_closes_its_pairing_and_another_cannot_take_it():
    async def test(url, relay, port):
        door, visitor, other = await on_line(url, 1), await on_line(url, 2), await on_line(url, 3)
        await say(door, t='pair-open', p=P1)
        await hear(door, 'pair-open')
        await say(other, t='pair-open', p=P1)
        assert await hear(other, 'pair-open') == {'t': 'pair-open', 'p': P1, 'ok': False, 'why': 'taken'}
        await say(visitor, t='pair', p=P1, b='am9pbg')
        await hear(door, 'pair')
        await door.close()
        assert await hear(visitor, 'pair-close') == {'t': 'pair-close', 'p': P1}
        await close_all(visitor, other)

    run(test)


def test_one_address_opens_ten_pairings_in_ten_minutes():
    async def test(url, relay, port):
        door = await on_line(url, 1)
        for n in range(rooms.PAIR_OPENS):
            await say(door, t='pair-open', p=f'{n:032x}')
            assert (await hear(door, 'pair-open'))['ok'] is True
        await say(door, t='pair-open', p='f' * 32)
        refused = await hear(door, 'pair-open')
        assert (refused['ok'], refused['why']) == (False, 'slow-down') and refused['wait'] > 0
        await door.close()

    run(test)


def test_stats_count_households_and_never_name_them(monkeypatch):
    import hashlib

    monkeypatch.setenv('ROOMS_STATS_TOKEN', OWNER)

    async def test(url, relay, port):
        (a, sa), (b, sb), (c, sc) = await device(url, 1), await device(url, 2), await device(url, 3, R2)
        door = await on_line(url, 4)
        await say(door, t='pair-open', p=P1)
        await hear(door, 'pair-open')
        status, _, body = await asyncio.to_thread(get, port, '/stats', {'Authorization': f'Bearer {OWNER}'})
        stats = json.loads(body)
        assert (stats['households'], stats['devices'], stats['pairs']) == (2, 3, 1)
        routes = [hashlib.sha256(bytes.fromhex(r)).hexdigest()[:32] for r in (R1, R2)]
        for secret in (R1, R2, *routes, sa['c'], sb['c'], sc['c'], P1):
            assert secret.encode() not in body
        await close_all(a, b, c, door)

    run(test)


def test_an_app_without_dev_sub_never_hears_dev_frames():
    async def test(url, relay, port):
        (a, _), (b, _) = await device(url, 1), await device(url, 2)
        plain = await on_line(url, 3)
        await say(a, t='dev', b='eA')
        await hear(b, 'dev')
        await nothing(plain)
        await say(plain, t='dev', b='eQ')  # no route: goes nowhere
        await nothing(a)
        await nothing(b)
        await close_all(a, b, plain)

    run(test)


def test_errors_apps_meet_are_counted_for_the_owner_without_anyone_named(monkeypatch):
    token = 'test-stats-token-' + 'x' * 32
    monkeypatch.setenv('ROOMS_STATS_TOKEN', token)

    async def test(url, relay, port):
        fault = {'t': 'fault', 'k': 'py', 'sig': 'ab' * 8, 'msg': 'KeyError: <id>', 'at': 'lyrics:find'}
        for n, (platform, version) in enumerate([('android', '5.0.0'), ('windows', '5.0.0'), ('android', '5.0.1')]):
            async with connect(url) as app:
                await say(app, t='hello', v=3, app={'id': f'{n:x}' * 32, 'platform': platform, 'version': version})
                await hear(app, 'hi')
                await say(app, **fault)
                await say(app, **fault)  # the same copy again: one more time, still one copy
                await say(app, t='fault', k='py', sig='not-a-sig', msg='x', at='y')  # not taken
                await asyncio.sleep(0.05)
        status, _, body = await asyncio.to_thread(get, port, '/stats', {'Authorization': f'Bearer {token}'})
        rows = json.loads(body)['faults']
        assert len(rows) == 1
        row = rows[0]
        assert (row['count'], row['apps'], row['msg'], row['at']) == (6, 3, 'KeyError: <id>', 'lyrics:find')
        assert row['versions'] == {'5.0.0': 4, '5.0.1': 2} and row['platforms'] == {'android': 4, 'windows': 2}
        assert 'a' * 32 not in body.decode()

    run(test)


def test_a_beat_says_where_the_song_is_and_older_devices_still_get_it_all():
    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        old = await connect(url)
        await say(old, t='join', code=code, name='Old', v=2)
        await hear(old, 'room')
        track = {'id': 'dQw4w9WgXcQ', 'title': 'A song', 'artist': 'Someone', 'duration': 200}
        queue = [{'id': f'abcdefghij{n}', 'title': f'Next {n}', 'artist': 'X'} for n in range(5)]
        await say(host, t='state', state={'track': track, 'playing': True, 'pos': 10, 'at': 1000, 'rate': 1, 'queue': queue, 'rev': 4})
        assert (await hear(guest, 'state'))['state']['pos'] == 10
        await hear(old, 'state')
        await say(host, t='beat', pos=15.5, at=6000, playing=True, rate=1, rev=4)
        beat = await hear(guest, 'beat')
        assert (beat['pos'], beat['playing'], beat['rev']) == (15.5, True, 4) and 'queue' not in beat
        whole = (await hear(old, 'state'))['state']
        assert whole['pos'] == 15.5 and whole['track']['title'] == 'A song' and len(whole['queue']) == 5
        late = await connect(url)
        await say(late, t='join', code=code, name='Late', v=3)
        assert (await hear(late, 'room'))['state']['pos'] == 15.5
        await say(guest, t='beat', pos=99, at=7000, playing=False)  # only the admin's beat counts
        await asyncio.sleep(0.2)
        assert relay.rooms[code].state['pos'] == 15.5
        for ws in (host, guest, old, late):
            await ws.close()

    run(test)


def test_a_head_probe_is_not_logged_as_an_error_but_a_real_failure_is():
    import logging

    from websockets.exceptions import InvalidMessage

    def record(cause):
        try:
            try:
                raise cause
            except Exception as inner:
                raise InvalidMessage('did not receive a valid HTTP request') from inner
        except InvalidMessage as exc:
            info = (type(exc), exc, exc.__traceback__)
        return logging.LogRecord('websockets.server', logging.ERROR, __file__, 1, 'opening handshake failed', None, info)

    quiet = rooms._QuietProbes()
    assert not quiet.filter(record(ValueError('unsupported HTTP method; expected GET; got HEAD')))
    assert not quiet.filter(record(EOFError('connection closed')))
    assert quiet.filter(record(ValueError('something else went wrong')))


# --- Words for one person ---------------------------------------------------------

CAN = ['private']


async def private_room(url, *names, v=3):
    """A room of *names*, each saying it can show private messages: the code,
    the connections and each one's id."""

    socks, ids = [], {}
    code = ''
    for i, name in enumerate(names):
        ws = await connect(url)
        socks.append(ws)
        if i == 0:
            await say(ws, t='create', name=name, v=v, caps=CAN)
        else:
            await say(ws, t='join', code=code, name=name, v=v, caps=CAN)
        got = await hear(ws, 'room')
        code = got['code']
        ids[name] = got['you']['id']
    await settle(*socks)
    return code, socks, ids


def test_a_private_message_reaches_its_person_and_the_sender_and_a_third_member_receives_nothing(caplog, monkeypatch):
    monkeypatch.setenv('ROOMS_STATS_TOKEN', OWNER)

    async def test(url, relay, port):
        caplog.set_level('DEBUG')
        code, (dan, amina, juma), ids = await private_room(url, 'Dan', 'Amina', 'Juma')
        owner = await connect(url)
        await say(owner, t='owner', token=OWNER)
        await hear(owner, 'owner')
        await settle(owner)
        words = 'meet me after this song'
        await say(amina, t='private', to=ids['Juma'], text=words, ref='p1')

        got = await hear(juma, 'private')
        assert got['text'] == words and got['from'] == ids['Amina'] and got['name'] == 'Amina' and got['to'] == ids['Juma']
        assert 'ref' not in got  # the sender's own mark is the sender's
        echo = await hear(amina, 'private')
        assert echo['id'] == got['id'] and echo['text'] == words and echo['ref'] == 'p1'
        # Nobody else: not the host (the third member here), not the owner's line.
        await nothing(dan)
        await nothing(owner)
        await nothing(juma, 0.1)
        await nothing(amina, 0.1)

        # Not kept: not in the room's log, not among messages to change or
        # answer, and never written down.
        room = relay.rooms[code]
        assert not room.log and got['id'] not in room.said
        assert words not in caplog.text
        _, _, body = await asyncio.to_thread(get, port, '/stats', {'Authorization': f'Bearer {OWNER}'})
        assert words.encode() not in body
        await say(juma, t='edit', id=got['id'], text='changed')
        assert (await hear(juma, 'error'))['code'] == 'gone'
        await say(juma, t='say', text='in the open', re=got['id'])
        assert 're' not in await hear(dan, 'said')
        for ws in (dan, amina, juma, owner):
            await ws.close()

    run(test)


def test_coming_back_never_brings_a_private_message_with_it():
    async def test(url, relay, port):
        code, (dan, amina, juma), ids = await private_room(url, 'Dan', 'Amina', 'Juma')
        again = await connect(url)
        await say(amina, t='private', to=ids['Juma'], text='between us', ref='p1')
        await hear(juma, 'private')
        await say(dan, t='say', text='for everyone')
        await hear(juma, 'said')
        token = relay.rooms[code].members[ids['Juma']].token
        await juma.close()
        await say(again, t='join', code=code, name='Juma', v=3, caps=CAN, token=token, since=1)
        await hear(again, 'room')
        history = await hear(again, 'history')
        assert [item['text'] for item in history['items']] == ['for everyone']
        for ws in (dan, amina, again):
            await ws.close()

    run(test)


def test_a_private_message_to_someone_not_there_is_refused_with_a_reason():
    async def test(url, relay, port):
        code, (dan, amina, juma), ids = await private_room(url, 'Dan', 'Amina', 'Juma')
        # Gone from the room.
        await say(juma, t='leave')
        await juma.close()
        await settle(dan, amina)
        await say(amina, t='private', to=ids['Juma'], text='still there?', ref='p1')
        refused = await hear(amina, 'error')
        assert refused == {'t': 'error', 'code': 'private-gone', 'do': 'private', 'ref': 'p1', 'to': ids['Juma']}
        # Nobody by that name, or this person themselves.
        await say(amina, t='private', to='nobody', text='hello', ref='p2')
        assert (await hear(amina, 'error'))['code'] == 'private-gone'
        await say(amina, t='private', to=ids['Amina'], text='me', ref='p3')
        assert (await hear(amina, 'error'))['code'] == 'private-gone'
        # Lost connection, the place still kept: nothing is held for them.
        await dan.close()
        await settle(amina)
        await say(amina, t='private', to=ids['Dan'], text='wait', ref='p4')
        assert (await hear(amina, 'error'))['code'] == 'private-away'
        assert not relay.rooms[code].log
        await amina.close()

    run(test)


def test_a_device_that_cannot_show_private_messages_is_not_sent_any():
    async def test(url, relay, port):
        code, (dan, amina), ids = await private_room(url, 'Dan', 'Amina')
        old = await connect(url)
        await say(old, t='join', code=code, name='Old', v=3)  # 5.0.0
        welcome = await hear(old, 'room')
        assert 'private' in welcome['features']
        assert next(m for m in welcome['members'] if m['name'] == 'Dan')['private'] is True
        assert 'private' not in next(m for m in welcome['members'] if m['name'] == 'Old')
        await settle(dan, amina, old)
        await say(amina, t='private', to=welcome['you']['id'], text='hello', ref='p1')
        assert (await hear(amina, 'error'))['code'] == 'private-old'
        await nothing(old)
        # And one that never said it can does not send any.
        await say(old, t='private', to=ids['Dan'], text='hello')
        await nothing(dan)
        for ws in (dan, amina, old):
            await ws.close()

    run(test)


def test_a_private_message_keeps_the_chats_rules_and_limits():
    async def test(url, relay, port):
        code, (dan, amina, juma), ids = await private_room(url, 'Dan', 'Amina', 'Juma')
        # Waiting at a door hears nothing and says nothing.
        await say(dan, t='ask', on=True)
        await settle(dan, amina, juma)
        door = await connect(url)
        await say(door, t='join', code=code, name='Door', v=3, caps=CAN)
        await hear(door, 'waiting')
        knock = await hear(dan, 'knock')
        await say(amina, t='private', to=knock['id'], text='hi', ref='p1')
        assert (await hear(amina, 'error'))['code'] == 'private-gone'
        await nothing(door)
        await say(door, t='private', to=ids['Dan'], text='let me in')
        await settle(dan)
        await door.close()
        await settle(dan)
        # Chat off: guests are told; the host still can.
        await say(dan, t='chat', on=False)
        await settle(dan, amina, juma)
        await say(amina, t='private', to=ids['Juma'], text='hi', ref='p2')
        assert (await hear(amina, 'error'))['code'] == 'chat-off'
        await nothing(juma)
        await say(dan, t='private', to=ids['Juma'], text='from the host', ref='p3')
        assert (await hear(juma, 'private'))['text'] == 'from the host'
        await hear(dan, 'private')
        await say(dan, t='chat', on=True)
        await settle(dan, amina, juma)
        # Too fast: told how long to wait, with the same credit as the chat.
        told = None
        for n in range(rooms.SAY_BURST + 2):
            await say(amina, t='private', to=ids['Juma'], text=f'm{n}', ref=f'q{n}')
        got = []
        while told is None:
            msg = await hear(amina)
            if msg['t'] == 'error':
                told = msg
            else:
                got.append(msg)
        assert told['code'] == 'too-fast' and told['do'] == 'private' and told['wait'] > 0 and told['ref'].startswith('q')
        assert len(got) == rooms.SAY_BURST
        for ws in (dan, amina, juma):
            await ws.close()

    run(test)


def test_the_line_says_it_offers_private_messages():
    async def test(url, relay, port):
        async with connect(url) as app:
            await say(app, **HELLO)
            assert 'private' in (await hear(app, 'hi'))['features']

    run(test)


def test_a_picture_carries_its_caption_and_description():
    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        old = await connect(url)
        await say(old, t='join', code=code, name='Old')  # a 4.17 device
        await hear(old, 'room')
        await settle(guest, host)
        mid = await send_media(host, PNG, caption='  the stage‮  ', alt='A band on a small stage ' + 'x' * 300)
        said = await hear(guest, 'said')
        assert said['text'] == 'the stage'
        assert said['media']['id'] == mid and said['media']['alt'].startswith('A band') and len(said['media']['alt']) == rooms.MAX_ALT
        assert (await hear(old, 'said'))['text'] == '(picture) the stage'
        assert [item['text'] for item in relay.rooms[code].log] == ['the stage']
        for ws in (host, guest, old):
            await ws.close()

    run(test)


def test_a_line_that_said_it_is_alive_and_stopped_is_closed_and_its_devices_told():
    async def test(url, relay, port):
        proof = 'ab' * 16
        async with connect(url) as other:
            await say(other, **HELLO)
            await hear(other, 'hi')
            await say(other, t='dev-sub', v=1, r=proof)
            await hear(other, 'dev-subbed')
            async with connect(url) as frozen:
                await say(frozen, t='hello', v=3, app={'id': 'f' * 32, 'platform': 'android', 'version': '5.1.0'})
                assert 'alive' in (await hear(frozen, 'hi'))['features']
                await say(frozen, t='dev-sub', v=1, r=proof)
                await hear(frozen, 'dev-subbed')
                await say(frozen, t='alive')
                await asyncio.sleep(0.05)
                assert len(relay.alive) == 1
                relay.line_sweep(time.time() + 10)
                assert len(relay.on_route) == 2, 'not yet'
                relay.line_sweep(time.time() + rooms.ALIVE_WAIT + 1)
                assert (await hear(other, 'dev-left'))['c']
                await asyncio.sleep(0.05)
                assert relay.alive == {}

    run(test)


def test_a_line_that_never_said_so_is_not_closed_for_it():
    async def test(url, relay, port):
        async with connect(url) as app:
            await say(app, **HELLO)
            await hear(app, 'hi')
            relay.line_sweep(time.time() + rooms.ALIVE_WAIT + 1)
            await say(app, t='ping', c=1)
            assert (await hear(app, 'pong'))['c'] == 1

    run(test)


def test_a_500_line_gets_a_word_every_so_often_and_others_do_not():
    async def test(url, relay, port):
        async with connect(url) as old, connect(url) as new:
            await say(old, t='hello', v=3, app={'id': 'a' * 32, 'platform': 'windows', 'version': '5.0.0'})
            await hear(old, 'hi')
            await say(new, t='hello', v=3, app={'id': 'b' * 32, 'platform': 'windows', 'version': '5.1.0'})
            await hear(new, 'hi')
            relay.line_sweep(time.time() + rooms.TICK_EVERY + 1)
            assert (await hear(old, 'tick'))['t'] == 'tick'
            with pytest.raises((asyncio.TimeoutError, TimeoutError)):
                await hear(new, 'tick', timeout=0.2)

    run(test)


# --- Word that it arrived, and the same message once ------------------------------

GOT = ['private', 'receipts']  # what this release says
OLD = ['private']  # what 5.0.0 says


async def room_with(url, *people, v=3):
    """A room of (name, caps) pairs: the code, the connections, the ids."""

    socks, ids = [], {}
    code = ''
    for i, (name, caps) in enumerate(people):
        ws = await connect(url)
        socks.append(ws)
        if i == 0:
            await say(ws, t='create', name=name, v=v, caps=caps)
        else:
            await say(ws, t='join', code=code, name=name, v=v, caps=caps)
        got = await hear(ws, 'room')
        code = got['code']
        ids[name] = got['you']['id']
    await settle(*socks)
    return code, socks, ids


def test_the_device_a_private_message_reaches_says_so_to_the_sender_and_nobody_else(caplog):
    async def test(url, relay, port):
        caplog.set_level('DEBUG')
        code, (dan, amina, juma), ids = await room_with(url, ('Dan', GOT), ('Amina', GOT), ('Juma', GOT))
        welcome_members = relay.rooms[code].members
        assert all(m.public(relay.rooms[code].host, ())['receipts'] is True for m in welcome_members.values())
        words = 'see this only you'
        await say(amina, t='private', to=ids['Juma'], text=words, ref='p1')
        got = await hear(juma, 'private')
        assert 'ref' not in got
        echo = await hear(amina, 'private')
        assert echo['id'] == got['id']
        await say(juma, t='private-got', to=ids['Amina'], id=got['id'])
        assert await hear(amina, 'private-got') == {'t': 'private-got', 'id': got['id'], 'from': ids['Juma']}
        await nothing(dan)
        # Only an id, for someone in the room, and not to oneself.
        await say(juma, t='private-got', to=ids['Amina'], id='not an id')
        await say(juma, t='private-got', to='nobody', id=got['id'])
        await say(juma, t='private-got', to=ids['Juma'], id=got['id'])
        await nothing(amina)
        await nothing(juma)
        assert words not in caplog.text
        for ws in (dan, amina, juma):
            await ws.close()

    run(test)


def test_a_private_message_sent_again_keeps_its_id():
    async def test(url, relay, port):
        code, (dan, amina), ids = await room_with(url, ('Dan', GOT), ('Amina', GOT))
        await say(dan, t='private', to=ids['Amina'], text='one', ref='p1')
        first = await hear(amina, 'private')
        await hear(dan, 'private')
        await say(dan, t='private', to=ids['Amina'], text='one', ref='p1')
        again = await hear(amina, 'private')  # told again: the device shows it once
        assert again['id'] == first['id'] and (await hear(dan, 'private'))['id'] == first['id']
        await say(dan, t='private', to=ids['Amina'], text='two', ref='p2')
        assert (await hear(amina, 'private'))['id'] != first['id']
        # With no mark of its own, each is a message of its own.
        await say(dan, t='private', to=ids['Amina'], text='three')
        await say(dan, t='private', to=ids['Amina'], text='three')
        ids_heard = {(await hear(amina, 'private'))['id'] for _ in range(2)}
        assert len(ids_heard) == 2
        for ws in (dan, amina):
            await ws.close()

    run(test)


def test_a_device_from_5_0_0_is_passed_exactly_what_it_was_and_never_twice():
    async def test(url, relay, port):
        code, (new, old, other), ids = await room_with(url, ('New', GOT), ('Old', OLD), ('Other', OLD))
        # Nobody calls it a device that says it arrives.
        members = (await settle_members(url, code))
        assert 'receipts' in next(m for m in members if m['name'] == 'New')
        assert 'receipts' not in next(m for m in members if m['name'] == 'Old')
        await settle(new, old, other)
        await say(new, t='private', to=ids['Old'], text='hello', ref='p1')
        got = await hear(old, 'private')
        assert set(got) == {'t', 'id', 'from', 'name', 'to', 'text', 'at'}
        assert (await hear(new, 'private'))['ref'] == 'p1'
        # Sent again: this device could not tell, so it is not passed it. The
        # sender still hears it went.
        await say(new, t='private', to=ids['Old'], text='hello', ref='p1')
        assert (await hear(new, 'private'))['id'] == got['id']
        await nothing(old)
        # 5.0.0 sends again with the same mark too, to 5.0.0.
        await say(other, t='private', to=ids['Old'], text='from another', ref='z1')
        first = await hear(old, 'private')
        await hear(other, 'private')
        await say(other, t='private', to=ids['Old'], text='from another', ref='z1')
        assert (await hear(other, 'private'))['id'] == first['id']
        await nothing(old)
        # Word back goes to a device that understands it, and to no other.
        await say(new, t='private-got', to=ids['Old'], id=got['id'])
        await nothing(old)
        # A new device hearing from 5.0.0 hears what it always did.
        await say(old, t='private', to=ids['New'], text='back to you', ref='o1')
        assert set(await hear(new, 'private')) == {'t', 'id', 'from', 'name', 'to', 'text', 'at'}
        for ws in (new, old, other):
            await ws.close()

    run(test)


async def settle_members(url, code):
    """Who a newcomer is told is in the room."""

    async with connect(url) as look:
        await say(look, t='join', code=code, name='Look', v=3)
        members = (await hear(look, 'room'))['members']
        await say(look, t='leave')
    return members


def test_a_message_sent_again_with_its_mark_reaches_the_room_once():
    async def test(url, relay, port):
        code, (dan, amina), ids = await room_with(url, ('Dan', GOT), ('Amina', OLD))
        await say(dan, t='say', text='from the notification', ref='r1')
        echo = await hear(dan, 'said')
        assert echo['ref'] == 'r1' and echo['text'] == 'from the notification'
        heard = await hear(amina, 'said')
        assert 'ref' not in heard and heard['id'] == echo['id']
        # Stopped before it heard that, and sent again: only it hears, only that.
        await say(dan, t='say', text='from the notification', ref='r1')
        assert await hear(dan, 'said-ok') == {'t': 'said-ok', 'ref': 'r1', 'id': echo['id']}
        await nothing(amina)
        assert len([item for item in relay.rooms[code].log if item['text'] == 'from the notification']) == 1
        # Someone else's mark is theirs.
        await say(amina, t='say', text='mine', ref='r1')
        assert (await hear(dan, 'said'))['text'] == 'mine'
        # No mark: each one is said, as ever.
        await say(dan, t='say', text='twice')
        await say(dan, t='say', text='twice')
        assert [(await hear(amina, 'said'))['text'] for _ in range(3)][-2:] == ['twice', 'twice']
        for ws in (dan, amina):
            await ws.close()

    run(test)


# --- A restart: everyone comes back as themselves ---------------------------------

SECRET = 'a-lasting-secret-' + 'x' * 24


def restarted(test, *, secret=SECRET):
    """*test(start)*, where start() is a relay on a port that stays the same:
    called again, a new one, knowing nothing, as after a restart or a deploy."""

    async def go():
        servers = []

        async def start():
            if servers:
                servers[-1].close()
                await servers[-1].wait_closed()
            relay = rooms.Relay()
            port = start.port or 0
            server = await serve(relay.handle, '127.0.0.1', port, process_request=relay.process_request, max_size=rooms.MAX_MESSAGE)
            start.port = server.sockets[0].getsockname()[1]
            servers.append(server)
            return f'ws://127.0.0.1:{start.port}/ws', relay

        start.port = 0
        try:
            await asyncio.wait_for(test(start), 20)
        finally:
            servers[-1].close()
            await servers[-1].wait_closed()

    asyncio.run(go())


def came_back(ws):
    return hear(ws, 'room')


def test_after_a_restart_everyone_comes_back_under_their_own_id_and_private_messages_carry_on(monkeypatch):
    monkeypatch.setenv('ROOMS_SECRET', SECRET)

    async def test(start):
        url, relay = await start()
        code, (dan, amina, juma), ids = await room_with(url, ('Dan', GOT), ('Amina', GOT), ('Juma', OLD))
        room = relay.rooms[code]
        key = relay.key_for(room)
        tokens = {name: room.members[ids[name]].token for name in ids}
        for ws in (dan, amina, juma):
            await ws.close()

        url, relay = await start()
        assert not relay.rooms
        # A guest ahead of the host is told to wait, as before.
        async with connect(url) as early:
            await say(early, t='join', code=code, name='Amina', v=3, caps=GOT, token=tokens['Amina'])
            assert (await hear(early, 'error'))['code'] == 'no-room'
        dan = await connect(url)
        await say(dan, t='create', name='Dan', v=3, caps=GOT, code=code, key=key, token=tokens['Dan'], ask=True)
        back = await came_back(dan)
        assert back['code'] == code and back['you']['id'] == ids['Dan'] and back['token'] == tokens['Dan'] and back['restored'] is True
        amina = await connect(url)
        await say(amina, t='join', code=code, name='Amina', v=3, caps=GOT, token=tokens['Amina'])
        back = await came_back(amina)
        # In straight away, though the room asks at its door: this is one of its own.
        assert back['you']['id'] == ids['Amina'] and back['token'] == tokens['Amina'] and back['restored'] is True
        await hear(dan, 'members')
        juma = await connect(url)
        await say(juma, t='join', code=code, name='Juma', v=3, caps=OLD, token=tokens['Juma'])
        assert (await came_back(juma))['you']['id'] == ids['Juma']
        await settle(dan, amina, juma)
        # The conversation carries on, between the same two, with word back.
        await say(amina, t='private', to=ids['Dan'], text='still here?', ref='p1')
        got = await hear(dan, 'private')
        assert got['from'] == ids['Amina'] and got['name'] == 'Amina'
        await hear(amina, 'private')
        await say(dan, t='private-got', to=ids['Amina'], id=got['id'])
        assert (await hear(amina, 'private-got'))['id'] == got['id']
        for ws in (dan, amina, juma):
            await ws.close()

    restarted(test)


def test_the_admin_says_again_who_is_a_co_admin_before_and_after_they_are_back(monkeypatch):
    monkeypatch.setenv('ROOMS_SECRET', SECRET)

    async def test(start):
        url, relay = await start()
        code, (dan, amina, juma), ids = await room_with(url, ('Dan', GOT), ('Amina', GOT), ('Juma', GOT))
        await say(dan, t='role', id=ids['Amina'], role='co')
        await settle(dan, amina, juma)
        room = relay.rooms[code]
        key = relay.key_for(room)
        tokens = {name: room.members[ids[name]].token for name in ids}
        for ws in (dan, amina, juma):
            await ws.close()

        url, relay = await start()
        dan = await connect(url)
        await say(dan, t='create', name='Dan', v=3, caps=GOT, code=code, key=key, token=tokens['Dan'])
        await came_back(dan)
        await say(dan, t='restore', cos=[ids['Amina'], 'not an id', 7], out=[])
        told = await hear(dan, 'members')
        assert [m['name'] for m in told['members']] == ['Dan']  # not back yet
        juma = await connect(url)
        await say(juma, t='join', code=code, name='Juma', v=3, caps=GOT, token=tokens['Juma'])
        await came_back(juma)
        amina = await connect(url)
        await say(amina, t='join', code=code, name='Amina', v=3, caps=GOT, token=tokens['Amina'])
        back = await came_back(amina)
        roles = {m['name']: m['role'] for m in back['members']}
        assert roles == {'Dan': 'admin', 'Juma': 'member', 'Amina': 'co'}
        await settle(dan, amina, juma)
        # And it means what it did: the co-admin does what co-admins may.
        await say(amina, t='cmd', do='pause')
        assert (await hear(dan, 'cmd'))['do'] == 'pause'
        await say(juma, t='cmd', do='pause')
        assert (await hear(juma, 'error'))['code'] == 'not-allowed'
        # Only the admin can say it.
        await say(juma, t='restore', cos=[ids['Juma']])
        await nothing(dan)
        for ws in (dan, amina, juma):
            await ws.close()

    restarted(test)


def test_a_token_proves_who_and_where_and_nothing_more(monkeypatch):
    monkeypatch.setenv('ROOMS_SECRET', SECRET)

    async def test(start):
        url, relay = await start()
        code, (dan, amina, juma), ids = await room_with(url, ('Dan', GOT), ('Amina', GOT), ('Juma', GOT))
        other_code, (zed,), other_ids = await room_with(url, ('Zed', GOT))
        room = relay.rooms[code]
        key = relay.key_for(room)
        tokens = {name: room.members[ids[name]].token for name in ids}
        other_token = relay.rooms[other_code].members[other_ids['Zed']].token
        await say(dan, t='kick', id=ids['Juma'])
        await settle(dan, amina)
        for ws in (dan, amina, juma, zed):
            await ws.close()

        url, relay = await start()
        dan = await connect(url)
        await say(dan, t='create', name='Dan', v=3, caps=GOT, code=code, key=key, token=tokens['Dan'])
        await came_back(dan)
        # Removed before the restart, and said again by the admin: the device
        # coming back on its token is told it was removed (it is not let back
        # in by itself); joining again with the code, the person is as anyone
        # else, at the door when the room asks, and under a new id.
        await say(dan, t='restore', cos=[], out=[ids['Juma']])
        await hear(dan, 'members')
        await say(dan, t='ask', on=True)
        await hear(dan, 'members')
        async with connect(url) as juma:
            await say(juma, t='join', code=code, name='Juma', v=3, token=tokens['Juma'])
            assert (await hear(juma))['t'] == 'kicked'
        async with connect(url) as juma:
            await say(juma, t='join', code=code, name='Juma', v=3)
            assert (await hear(juma))['t'] == 'waiting'
            assert (await hear(dan, 'knock'))['id'] != ids['Juma']
            await juma.close()
        await hear(dan, 'knock-gone')
        # A token for somebody in another room: no way into this one.
        async with connect(url) as wrong:
            await say(wrong, t='join', code=code, name='Zed', v=3, token=other_token)
            assert (await hear(wrong))['t'] == 'waiting'
        await hear(dan, 'knock')
        # Nor does a changed signature prove anything.
        forged = tokens['Amina'][:-1] + ('0' if tokens['Amina'][-1] != '0' else '1')
        async with connect(url) as fake:
            await say(fake, t='join', code=code, name='Amina', v=3, token=forged)
            assert (await hear(fake))['t'] == 'waiting'
        # Someone else's room is not brought back by a key for this one.
        async with connect(url) as thief:
            await say(thief, t='create', name='X', v=3, code=other_code, key=key, token=other_token)
            made = await hear(thief, 'room')
            assert made['code'] != other_code and 'restored' not in made
        # The room's own, while it has only just come back; not long after.
        monkeypatch.setattr(relay.rooms[code], 'back_at', time.time() - rooms.RESTART_GRACE - 1)
        async with connect(url) as late:
            await say(late, t='join', code=code, name='Amina', v=3, token=tokens['Amina'])
            assert (await hear(late))['t'] == 'waiting'
        await dan.close()

    restarted(test)


def test_someone_who_left_after_the_room_came_back_does_not_come_back_on_their_token(monkeypatch):
    monkeypatch.setenv('ROOMS_SECRET', SECRET)

    async def test(start):
        url, relay = await start()
        code, (dan, amina), ids = await room_with(url, ('Dan', GOT), ('Amina', GOT))
        room = relay.rooms[code]
        key, tokens = relay.key_for(room), {name: room.members[ids[name]].token for name in ids}
        for ws in (dan, amina):
            await ws.close()
        url, relay = await start()
        dan = await connect(url)
        await say(dan, t='create', name='Dan', v=3, caps=GOT, code=code, key=key, token=tokens['Dan'])
        await came_back(dan)
        amina = await connect(url)
        await say(amina, t='join', code=code, name='Amina', v=3, caps=GOT, token=tokens['Amina'])
        await came_back(amina)
        await say(amina, t='leave')
        await hear(dan, 'members')
        await amina.close()
        again = await connect(url)
        await say(again, t='join', code=code, name='Amina', v=3, caps=GOT, token=tokens['Amina'])
        assert (await came_back(again))['you']['id'] != ids['Amina']
        for ws in (dan, again):
            await ws.close()

    restarted(test)


def test_with_no_lasting_secret_everyone_comes_back_as_new_people_as_before(monkeypatch):
    monkeypatch.delenv('ROOMS_SECRET', raising=False)
    monkeypatch.delenv('ROOMS_STATS_TOKEN', raising=False)

    async def test(start):
        url, relay = await start()
        code, (dan, amina), ids = await room_with(url, ('Dan', GOT), ('Amina', GOT))
        room = relay.rooms[code]
        token = room.members[ids['Amina']].token
        key = relay.key_for(room)
        for ws in (dan, amina):
            await ws.close()
        url, relay = await start()
        dan = await connect(url)
        await say(dan, t='create', name='Dan', v=3, caps=GOT, code=code, key=key, token='whatever')
        made = await came_back(dan)  # the key is no good either: a new code
        assert made['code'] != code and 'restored' not in made
        amina = await connect(url)
        await say(amina, t='join', code=made['code'], name='Amina', v=3, caps=GOT, token=token)
        assert (await came_back(amina))['you']['id'] != ids['Amina']
        for ws in (dan, amina):
            await ws.close()

    restarted(test)


def test_devices_from_before_this_relay_come_through_a_restart_as_they_always_did(monkeypatch):
    # A token from before tokens were signed: the new relay was just deployed.
    monkeypatch.setenv('ROOMS_SECRET', SECRET)

    async def test(start):
        url, relay = await start()
        made_for = await connect(url)
        await say(made_for, t='create', name='Dan', v=3, caps=OLD)
        code = (await hear(made_for, 'room'))['code']
        key = relay.key_for(relay.rooms[code])
        await made_for.close()
        url, relay = await start()
        host = await connect(url)
        await say(host, t='create', name='Dan', v=3, caps=OLD, code=code, key=key, token='a-token-from-before-this-relay')
        back = await came_back(host)
        assert back['code'] == code and 'restored' not in back and back['token'].startswith('m1.')
        guest = await connect(url)
        await say(guest, t='join', code=code, name='Amina', v=3, caps=OLD, token='another-token-from-before-this')
        welcome = await came_back(guest)
        assert welcome['you']['name'] == 'Amina' and welcome['token'].startswith('m1.')
        await hear(host, 'members')
        await say(host, t='private', to=welcome['you']['id'], text='hi', ref='p1')
        assert set(await hear(guest, 'private')) == {'t', 'id', 'from', 'name', 'to', 'text', 'at'}
        for ws in (host, guest):
            await ws.close()

    restarted(test)


@pytest.mark.parametrize('v,caps', [(1, None), (2, None), (3, None), (3, OLD)])
def test_every_released_device_goes_on_working_through_a_restart(monkeypatch, v, caps):
    # 4.17 said no version; 4.18 said 2; 5.0 says 3; 5.0.0 with private chats says "private".
    monkeypatch.setenv('ROOMS_SECRET', SECRET)
    said = {'v': v} if v > 1 else {}
    if caps:
        said['caps'] = caps

    async def test(start):
        url, relay = await start()
        host = await connect(url)
        await say(host, t='create', name='Dan', **said)
        made = await hear(host, 'room')
        guest = await connect(url)
        await say(guest, t='join', code=made['code'], name='Amina', **said)
        first = await hear(guest, 'room')
        await settle(host, guest)
        # What they keep is a token, whatever is in it, and it is not read.
        assert first['token'] and made['key']
        await say(host, t='state', state={'track': TRACK, 'playing': True, 'pos': 1, 'at': 1000})
        assert (await hear(guest, 'state'))['state']['track']['id'] == TRACK['id']
        await say(guest, t='say', text='in the open')
        assert (await hear(host, 'said'))['text'] == 'in the open'
        await host.close()
        await guest.close()

        url, relay = await start()
        host = await connect(url)
        await say(host, t='create', name='Dan', code=made['code'], key=made['key'], token=made['token'], **said)
        back = await hear(host, 'room')
        assert back['code'] == made['code'] and back['you']['id'] == made['you']['id'] and back['host'] == made['you']['id']
        guest = await connect(url)
        await say(guest, t='join', code=made['code'], name='Amina', token=first['token'], **said)
        again = await hear(guest, 'room')
        assert again['you']['id'] == first['you']['id']
        await hear(host, 'members')
        await say(host, t='state', state={'track': TRACK, 'playing': True, 'pos': 2, 'at': 2000})
        assert (await hear(guest, 'state'))['state']['pos'] == 2
        await say(guest, t='say', text='still here')
        assert (await hear(host, 'said'))['text'] == 'still here'
        for ws in (host, guest):
            await ws.close()

    restarted(test)


def test_a_private_message_after_a_restart_is_never_brought_back_by_the_relay(monkeypatch):
    monkeypatch.setenv('ROOMS_SECRET', SECRET)

    async def test(start):
        url, relay = await start()
        code, (dan, amina), ids = await room_with(url, ('Dan', GOT), ('Amina', GOT))
        room = relay.rooms[code]
        key, tokens = relay.key_for(room), {name: room.members[ids[name]].token for name in ids}
        await say(dan, t='private', to=ids['Amina'], text='between us', ref='p1')
        await hear(amina, 'private')
        for ws in (dan, amina):
            await ws.close()
        url, relay = await start()
        dan = await connect(url)
        await say(dan, t='create', name='Dan', v=3, caps=GOT, code=code, key=key, token=tokens['Dan'], since=1)
        await came_back(dan)
        amina = await connect(url)
        await say(amina, t='join', code=code, name='Amina', v=3, caps=GOT, token=tokens['Amina'], since=1)
        await came_back(amina)
        heard = []
        try:
            while True:
                heard.append(await hear(amina, timeout=0.4))
        except asyncio.TimeoutError:
            pass
        assert not [m for m in heard if m['t'] in ('private', 'history')]
        assert not relay.rooms[code].log
        for ws in (dan, amina):
            await ws.close()

    restarted(test)


# --- Scenarios found walking rooms through as people meet them (2026-11) -----


def test_a_file_of_several_megabytes_goes_and_the_senders_line_stays_open():
    # Its parts were counted with every other message: about 2.6 MB in, the
    # sender's line was closed for sending too much, and the file never went.
    async def test(url, relay, port):
        code, (host, guest), _ = await room_v3(url, 'Dan', 'Amina')
        data = bytes(range(256)) * (4_000_000 // 256)  # 4 MB, about 90 parts
        mid = await send_media(host, data, kind='file', mime='application/zip', name='album.zip')
        said = await hear(guest, 'said', timeout=10)
        assert said['media']['id'] == mid and said['media']['size'] == len(data)
        await say(host, t='say', text='did it come?')
        assert (await hear(guest, 'said'))['text'] == 'did it come?'
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_parts_of_no_upload_are_counted_as_any_message():
    async def test(url, relay, port):
        code, (host, guest), ids = await room_v3(url, 'Dan', 'Amina')
        for n in range(rooms.RATE_LIMIT + 5):
            try:
                await say(host, t='media-part', id='x' * 24, n=n, data='AAAA')
            except ConnectionClosed:
                break
        # Its line is closed for sending too much, as for any other message.
        for _ in range(60):
            if host.protocol.close_rcvd is not None:
                break
            await asyncio.sleep(0.05)
        assert host.protocol.close_rcvd is not None and host.protocol.close_rcvd.code == 4008
        await guest.close()

    run(test)


def test_half_an_emoji_in_a_name_or_a_message_breaks_nobodys_line():
    # JSON can carry half of an emoji (a lone surrogate), as a reply cut at 300
    # characters or a long device name cut at 32 did. Passed on as it came, it
    # closed the line of everyone in the room, and of each coming back.
    async def test(url, relay, port):
        code, (host, guest), ids = await room_v3(url, 'Dan', 'Amina')
        await host.send('{"t":"say","text":"cut \\ud83d"}')
        said = await hear(guest, 'said')
        assert said['text'] == 'cut \ufffd'
        await guest.send('{"t":"rename","name":"Ami \\udc00"}')
        renamed = await hear(host, 'members')
        while 'Amina' in {m['name'] for m in renamed['members']}:
            renamed = await hear(host, 'members')
        assert {m['name'] for m in renamed['members']} == {'Dan', 'Ami \ufffd'}
        late = await connect(url)
        await late.send('{"t":"join","v":3,"code":"%s","name":"Zed \\ud800"}' % code)
        assert (await hear(late, 'room'))['you']['name'] == 'Zed \ufffd'
        # A whole emoji written as its two halves stays the emoji.
        await host.send('{"t":"say","text":"\\ud83c\\udfb6"}')
        assert (await hear(guest, 'said'))['text'] == '\U0001f3b6'
        await say(host, t='say', text='still all here')
        for ws in (guest, late):
            got = await hear(ws, 'said')
            while got['text'] != 'still all here':
                got = await hear(ws, 'said')
        for ws in (host, guest, late):
            await ws.close()

    run(test)


def test_removed_while_away_is_told_so_coming_back_and_not_let_back_in_by_itself():
    async def test(url, relay, port):
        code, (host, guest), ids = await room_v3(url, 'Dan', 'Amina')
        token = relay.rooms[code].members[ids[1]].token
        await guest.close()  # a phone put away
        await settle(host)
        await say(host, t='kick', id=ids[1])
        await hear(host, 'members')
        back = await connect(url)
        await say(back, t='join', code=code, name='Amina', v=3, token=token, since=1)
        assert (await hear(back))['t'] == 'kicked'
        assert [m.name for m in relay.rooms[code].members.values()] == ['Dan']
        await back.close()
        # Joining again with the code is the person's own choice, as before.
        again = await connect(url)
        await say(again, t='join', code=code, name='Amina', v=3)
        welcome = await hear(again, 'room')
        assert welcome['you']['id'] != ids[1]
        for ws in (host, again):
            await ws.close()

    run(test)


def test_coming_back_to_a_room_its_admin_ended_says_it_ended():
    async def test(url, relay, port):
        code, (host, guest, other), ids = await room_v3(url, 'Dan', 'Amina', 'Juma')
        tokens = [relay.rooms[code].members[i].token for i in ids]
        await say(host, t='renew')
        new_code = (await hear(host, 'code'))['code']
        await guest.close()
        await other.close()
        await settle(host)
        await say(host, t='end')
        await asyncio.sleep(0.2)
        # By the new code or the old one it had when it went: told it ended.
        for use in (new_code, code):
            back = await connect(url)
            await say(back, t='join', code=use, name='Amina', v=3, token=tokens[1], since=1)
            assert (await hear(back))['t'] == 'ended'
            await back.close()
        # Without a token of that room: no such room, as ever.
        stranger = await connect(url)
        forged = 'm1.' + 'a' * 12 + '.' + 'b' * 8 + '.' + 'c' * 32
        await say(stranger, t='join', code=new_code, name='Who', v=3, token=forged)
        assert (await hear(stranger))['code'] == 'no-room'
        old = await connect(url)  # Dannify 4.17 understands "ended" too
        await say(old, t='join', code=new_code, name='Juma', token=tokens[2])
        assert (await hear(old))['t'] == 'ended'
        assert new_code not in relay.rooms
        for ws in (host, stranger, old):
            await ws.close()

    run(test)


def test_a_knock_taken_back_leaves_the_door_and_cannot_be_let_in():
    # Cancel while waiting said "leave": the host kept seeing the knock, and
    # letting it in made a member of a line already gone, present for good.
    async def test(url, relay, port):
        host = await connect(url)
        await say(host, t='create', name='Dan', v=3, ask=True)
        code = (await hear(host, 'room'))['code']
        guest = await connect(url)
        await say(guest, t='join', code=code, name='Amina', v=3)
        assert (await hear(guest))['t'] == 'waiting'
        knock = await hear(host, 'knock')
        await say(guest, t='leave')
        assert (await hear(host, 'knock-gone'))['id'] == knock['id']
        await guest.close()
        await say(host, t='let', id=knock['id'], yes=True)
        await nothing(host)
        assert [m.name for m in relay.rooms[code].members.values()] == ['Dan']
        await host.close()

    run(test)


def test_end_from_a_device_that_just_handed_the_room_on_leaves_and_the_room_goes_on():
    # Its connection was let go while its member stayed in the room, looking
    # present for good (and next in line to be the admin).
    async def test(url, relay, port):
        code, (host, guest), ids = await room_v3(url, 'Dan', 'Amina')
        await say(host, t='promote', id=ids[1])
        await hear(host, 'members')
        await say(host, t='end')  # pressed a moment too late
        members = await hear(guest, 'members')
        while len(members['members']) != 1:
            members = await hear(guest, 'members')
        assert members['host'] == ids[1] and code in relay.rooms
        await host.close()
        await say(guest, t='say', text='still on')
        assert (await hear(guest, 'said'))['text'] == 'still on'
        await guest.close()

    run(test)


def test_a_picture_cut_off_with_its_line_does_not_hold_up_the_next():
    async def test(url, relay, port):
        import base64

        code, (host, guest), ids = await room_v3(url, 'Dan', 'Amina')
        token = relay.rooms[code].members[ids[1]].token
        await say(guest, t='media-start', kind='image', mime='image/png', name='a.png', size=len(PNG))
        go = await hear(guest, 'media-go')
        await say(guest, t='media-part', id=go['id'], n=0, data=base64.b64encode(PNG[:go['part']]).decode('ascii'))
        await hear(guest, 'media-ok')
        await guest.close()  # the app was stopped half way: nothing tells the relay
        await asyncio.sleep(0.2)
        back = await connect(url)
        await say(back, t='join', code=code, name='Amina', v=3, token=token)
        await hear(back, 'room')
        mid = await send_media(back, PNG)
        assert (await hear(host, 'said'))['media']['id'] == mid
        # Replaced by a new line while one was on its way: the same.
        await asyncio.sleep(rooms.SAY_EVERY)
        await say(back, t='media-start', kind='image', mime='image/png', name='b.png', size=len(PNG))
        await hear(back, 'media-go')
        again = await connect(url)
        await say(again, t='join', code=code, name='Amina', v=3, token=token)
        await hear(again, 'room')
        await send_media(again, PNG)
        for ws in (host, back, again):
            await ws.close()

    run(test)


def test_coming_back_brings_the_edits_and_unsends_of_messages_seen_before_to_devices_that_take_them():
    async def test(url, relay, port):
        code, (host, guest, old), ids = await room_v3(url, 'Dan', 'Amina', 'Juma')
        tokens = [relay.rooms[code].members[i].token for i in ids]
        await say(host, t='say', text='first')
        first = await hear(guest, 'said')
        await hear(old, 'said')
        await asyncio.sleep(0.05)
        await say(host, t='say', text='second')
        second = await hear(guest, 'said')
        await hear(old, 'said')
        await guest.close()
        await old.close()
        await settle(host)
        await asyncio.sleep(0.01)
        await say(host, t='edit', id=first['id'], text='first, put right')
        await say(host, t='unsend', id=second['id'])
        await hear(host, 'unsent')
        back = await connect(url)
        await say(back, t='join', code=code, name='Amina', v=3, caps=['private', 'receipts', 'changes'], token=tokens[1], since=second['at'])
        await hear(back, 'room')
        items = {i['id']: i for i in (await hear(back, 'history'))['items']}
        assert items[first['id']]['text'] == 'first, put right' and items[first['id']]['edited']
        assert items[second['id']]['unsent'] and 'changed' not in items[second['id']]
        # 5.0 and 5.1 would show such a message as new: they get what they always did.
        before = await connect(url)
        await say(before, t='join', code=code, name='Juma', v=3, caps=GOT, token=tokens[2], since=second['at'])
        await hear(before, 'room')
        try:
            while True:
                assert (await hear(before, timeout=0.4))['t'] != 'history'
        except asyncio.TimeoutError:
            pass
        for ws in (host, back, before):
            await ws.close()

    run(test)


def test_a_picture_that_finishes_after_pictures_were_turned_off_does_not_appear():
    async def test(url, relay, port):
        import base64

        code, (host, guest), ids = await room_v3(url, 'Dan', 'Amina')
        await say(guest, t='media-start', kind='image', mime='image/png', name='a.png', size=len(PNG))
        go = await hear(guest, 'media-go')
        await say(host, t='perms', perms={'media': 'admin'})
        await hear(guest, 'members')
        for n, at in enumerate(range(0, len(PNG), go['part'])):
            await say(guest, t='media-part', id=go['id'], n=n, data=base64.b64encode(PNG[at:at + go['part']]).decode('ascii'))
            got = await hear(guest)
            while got['t'] not in ('media-ok', 'error'):
                got = await hear(guest)
        assert got == {'t': 'error', 'code': 'not-allowed', 'do': 'media'}
        try:
            while True:
                assert (await hear(host, timeout=0.4))['t'] != 'said'
        except asyncio.TimeoutError:
            pass
        assert go['id'] not in relay.media
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_someone_no_longer_allowed_to_write_is_no_longer_shown_typing():
    async def test(url, relay, port):
        code, (host, guest), ids = await room_v3(url, 'Dan', 'Amina')
        await say(guest, t='typing', on=True)
        assert (await hear(host, 'typing'))['on'] is True
        await say(host, t='perms', perms={'chat': 'admin'})
        stopped = await hear(host, 'typing')
        assert stopped['from'] == ids[1] and stopped['on'] is False
        # And when the admin turns the chat off.
        await say(host, t='perms', perms={'chat': 'everyone'})
        await hear(guest, 'members')
        await say(guest, t='typing', on=True)
        assert (await hear(host, 'typing'))['on'] is True
        await say(host, t='chat', on=False)
        assert (await hear(host, 'typing'))['on'] is False
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_a_refused_message_is_named_by_its_mark():
    async def test(url, relay, port):
        code, (host, guest), ids = await room_v3(url, 'Dan', 'Amina')
        await say(host, t='chat', on=False)
        await hear(guest, 'members')
        await say(guest, t='say', text='hello?', ref='c1')
        assert await hear(guest, 'error') == {'t': 'error', 'code': 'chat-off', 'ref': 'c1'}
        await say(host, t='chat', on=True)
        await hear(guest, 'members')
        await asyncio.sleep(rooms.SAY_EVERY * rooms.SAY_BURST)
        for n in range(rooms.SAY_BURST):
            await say(guest, t='say', text=f'quick {n}', ref=f'q{n}')
        await say(guest, t='say', text='one too many', ref='q9')
        refused = await hear(guest, 'error')
        assert refused['code'] == 'too-fast' and refused['ref'] == 'q9'
        for ws in (host, guest):
            await ws.close()

    run(test)


def test_a_full_room_says_so_and_its_own_still_come_back(monkeypatch):
    monkeypatch.setattr(rooms, 'MAX_MEMBERS', 2)

    async def test(url, relay, port):
        code, (host, guest), ids = await room_v3(url, 'Dan', 'Amina')
        token = relay.rooms[code].members[ids[1]].token
        third = await connect(url)
        await say(third, t='join', code=code, name='Juma', v=3)
        assert (await hear(third))['code'] == 'room-full'
        await guest.close()  # away, and its place kept
        await asyncio.sleep(0.2)
        await say(third, t='join', code=code, name='Juma', v=3)
        assert (await hear(third))['code'] == 'room-full'
        back = await connect(url)
        await say(back, t='join', code=code, name='Amina', v=3, token=token)
        assert (await hear(back, 'room'))['you']['id'] == ids[1]
        for ws in (host, third, back):
            await ws.close()

    run(test)
