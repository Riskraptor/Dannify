"""Lyrics people send: the hub posts them with the shared token, in one
exact shape, checked strictly; they wait, sealed in the state repository,
until the owner approves or rejects them with a fresh code."""

from __future__ import annotations

import json

import pytest

from control import lyrics
from control.conftest import START, Owner
from control.statestore import MemoryBackend

TOKEN = 'test-stats-token-' + 'x' * 32
APP = 'c0ffee' + 'a' * 26


def submission(**changes):
    body = {
        'video_id': 'dQw4w9WgXcQ', 'title': 'A song', 'artist': 'Someone',
        'lines': [{'t': 0, 'text': 'First line'}, {'t': 12.5, 'text': 'Second line'}, {'t': 14, 'text': ''}],
        'synced': True, 'from_app': APP, 'submitted_at': int(START - 60),
    }
    body.update(changes)
    return body


def send(t: Owner, body, *, token: str = TOKEN, kind: str = 'application/json', raw: bytes = b''):
    return t.new_client().post('/api/lyrics', content=raw or json.dumps(body).encode(),
                               headers={'authorization': f'Bearer {token}', 'content-type': kind})


def test_a_submission_is_taken_only_in_its_exact_shape():
    entry = lyrics.parse(submission(from_app=APP.upper(), title='  A‮ song\n'), START)
    assert entry['from_app'] == APP and entry['title'] == 'A song' and entry['status'] == 'waiting'
    assert entry['lines'][1] == {'t': 12.5, 'text': 'Second line'} and entry['received_at'] == int(START)
    plain = lyrics.parse(submission(synced=False, lines=[{'text': 'One'}, {'t': None, 'text': 'Two'}]), START)
    assert plain['lines'] == [{'t': None, 'text': 'One'}, {'t': None, 'text': 'Two'}]
    for change, field in (
        ({'extra': 1}, 'extra'), ({'video_id': 'short'}, 'video_id'), ({'video_id': 'dQw4w9WgXc<'}, 'video_id'),
        ({'title': ''}, 'title'), ({'title': 7}, 'title'), ({'title': 'x' * 201}, 'title'), ({'synced': 'yes'}, 'synced'),
        ({'from_app': 'abc'}, 'from_app'), ({'submitted_at': int(START + 2 * 86400)}, 'submitted_at'),
        ({'submitted_at': True}, 'submitted_at'), ({'lines': []}, 'lines'), ({'lines': [{'t': 0, 'text': ''}]}, 'lines'),
        ({'lines': [{'t': 5, 'text': 'a'}, {'t': 2, 'text': 'b'}]}, 'lines[1].t'),
        ({'lines': [{'text': 'no time'}]}, 'lines[0].t'), ({'lines': [{'t': -1, 'text': 'a'}]}, 'lines[0].t'),
        ({'lines': [{'t': float('inf'), 'text': 'a'}]}, 'lines[0].t'), ({'lines': [{'t': 1, 'text': 'a', 'x': 1}]}, 'lines[0]'),
        ({'lines': [{'t': 1, 'text': 'a' * 301}]}, 'lines[0].text'), ({'lines': [{'t': 1}] * 401}, 'lines'),
    ):
        with pytest.raises(lyrics.LyricsError) as caught:
            lyrics.parse(submission(**change), START)
        assert caught.value.field == field, (change, caught.value.field)
    without = submission()
    del without['artist']
    with pytest.raises(lyrics.LyricsError):
        lyrics.parse(without, START)


def test_the_hub_posts_with_the_shared_token_and_it_is_kept_sealed():
    t = Owner(state=True)
    assert send(t, submission(), token='wrong-' + 'x' * 40).status_code == 401
    assert send(t, submission(), kind='text/plain').status_code == 415
    assert send(t, None, raw=b'{not json').json()['error'] == 'body'
    assert send(t, None, raw=b'x' * (lyrics.MAX_BODY + 1)).status_code == 413
    bad = send(t, submission(video_id='nope'))
    assert bad.status_code == 400 and bad.json() == {'ok': False, 'error': 'video_id', 'why': "YouTube's 11-character id"}
    done = send(t, submission())
    assert done.status_code == 202 and done.json()['ok']
    lid = done.json()['id']
    assert [e['id'] for e in t.site.lyrics.waiting()] == [lid]
    assert 'lyrics.json' not in t.backend.files, 'in memory first, saved with the next batch'
    assert t.site.lyrics.flush()
    sealed = t.backend.files['lyrics.json']
    assert b'First line' not in sealed and b'"sealed"' in sealed, 'sealed like the rest of the owner’s state'
    # A session cookie is no way in, and the page itself is only the owner's.
    t.sign_in()
    assert t.client.post('/api/lyrics', json=submission()).status_code == 401
    assert t.new_client().get('/lyrics').status_code == 303


def test_one_per_app_per_song_and_a_few_per_app():
    t = Owner(state=True)
    first = send(t, submission()).json()['id']
    second = send(t, submission(title='A song, fixed')).json()['id']
    waiting = t.site.lyrics.waiting()
    assert [e['id'] for e in waiting] == [second] and waiting[0]['title'] == 'A song, fixed' and first != second
    for i in range(lyrics.MAX_PER_APP - 1):
        assert send(t, submission(video_id=f'video{i:06d}')).status_code == 202
    full = send(t, submission(video_id='onemoreXXXX'))
    assert full.status_code == 503 and full.json()['error'] == 'full'
    other = send(t, submission(video_id='onemoreXXXX', from_app='b' * 32))
    assert other.status_code == 202


def test_without_the_state_repository_nothing_is_taken():
    t = Owner()
    done = send(t, submission())
    assert done.status_code == 503 and done.json()['error'] == 'state'


def test_too_many_at_once_are_slowed_down():
    t = Owner(state=True)
    t.site.api_limit.limit = 2
    send(t, submission(video_id='aaaaaaaaaaa'))
    send(t, submission(video_id='bbbbbbbbbbb'))
    assert send(t, submission(video_id='ccccccccccc')).status_code == 429


def decide(t: Owner, ids, decision, *, code=None, tab='waiting'):
    page = t.client.get(f'/lyrics?tab={tab}')
    data = {'csrf': t.csrf(page.text), 'id': ids, 'decision': decision, 'tab': tab}
    if code is not None:
        data['code'] = code
    return t.client.post('/lyrics/decide', data=data)


def test_the_owner_approves_or_rejects_with_a_fresh_code():
    backend = MemoryBackend()
    t = Owner(state=True, backend=backend)
    a = send(t, submission()).json()['id']
    b = send(t, submission(video_id='bbbbbbbbbbb', title='Another', synced=False, lines=[{'text': 'Plain words'}])).json()['id']
    c = send(t, submission(video_id='ccccccccccc', title='Third')).json()['id']
    t.sign_in()
    html = t.client.get('/lyrics').text
    assert 'aria-current="page"' in html and '>Waiting<' in html and 'A song' in html and 'Another' in html
    assert f'name="id" value="{a}"' in html and 'Approve the ticked' in html and 'name="code"' in html
    assert 'href="https://www.youtube.com/watch?v=dQw4w9WgXcQ"' in html and 'rel="noopener noreferrer"' in html
    review = t.client.get(f'/lyrics/{a}').text
    assert '<span class="ly-t">0:12</span><span>Second line</span>' in review and 'value="approve"' in review
    assert t.client.get('/lyrics/zzzzzzzzzzzz').status_code == 303
    wrong = decide(t, [a, b], 'approve', code='000000')
    assert wrong.status_code == 401 and len(t.site.lyrics.waiting()) == 3, 'nothing without the right code'
    assert decide(t, [a, b], 'approve').status_code == 401
    page = t.client.get('/lyrics')
    assert t.client.post('/lyrics/decide', data={'id': a, 'decision': 'approve', 'code': t.next_code()}).status_code == 403
    done = decide(t, [a, b], 'approve', code=t.next_code())
    assert done.status_code == 303 and done.headers['location'] == '/lyrics?tab=waiting'
    approved = t.site.lyrics.approved()
    assert {e['id'] for e in approved} == {a, b} and all(e['status'] == 'approved' for e in approved)
    assert approved[0]['lines'] and 'approved_at' in approved[0]
    assert [e['id'] for e in t.site.lyrics.waiting()] == [c]
    assert b'Plain words' not in backend.files['approved.json']
    done = decide(t, [c], 'reject', code=t.next_code())
    rejected = t.site.lyrics.rejected()
    assert [e['id'] for e in rejected] == [c] and 'lines' not in rejected[0] and rejected[0]['lines_count'] == 3
    back = decide(t, [b], 'withdraw', code=t.next_code(), tab='approved')
    assert back.headers['location'] == '/lyrics?tab=approved'
    assert [e['id'] for e in t.site.lyrics.approved()] == [a]
    assert {e['why'] for e in t.site.lyrics.rejected()} == {'rejected', 'taken back'}
    audit = [e['w'] for e in t.site.account.audit]
    assert 'Lyrics approved: A song (Someone), Another (Someone)' in audit and 'Lyrics rejected: Third (Someone)' in audit
    for tab in ('approved', 'rejected'):
        assert t.client.get(f'/lyrics?tab={tab}').status_code == 200
    # Kept between restarts: a new site reads them back.
    again = Owner(state=True, backend=backend)
    again.site.account.load()
    assert again.site.lyrics.load()
    assert [e['id'] for e in again.site.lyrics.approved()] == [a]
    assert {e['id'] for e in again.site.lyrics.rejected()} == {b, c}


def test_the_queue_has_a_size_it_keeps_to():
    t = Owner(state=True)
    t.site.account.load()
    box = t.site.lyrics
    assert box.load()
    huge = lyrics.parse(submission(lines=[{'t': i, 'text': 'x' * 300} for i in range(400)]), START)
    for i in range(12):
        entry = dict(huge, id=f'{i:012x}', video_id=f'vid{i:08d}', from_app=f'{i:032x}')
        try:
            box.submit(entry)
        except lyrics.Full:
            break
    else:
        pytest.fail('the queue never filled')
    assert len(box.waiting()) < 12


# ---------------------------------------------------------------------------
# After the security review
# ---------------------------------------------------------------------------


def test_requests_without_the_token_cannot_use_up_the_limit_for_everyone():
    t = Owner(state=True)
    t.site.api_all.limit = 3
    for i in range(10):
        wrong = t.new_client().post('/api/lyrics', content=json.dumps(submission()).encode(),
                                    headers={'authorization': 'Bearer nope-' + 'x' * 40, 'content-type': 'application/json',
                                             'x-forwarded-for': f'198.51.100.{i}'})
        assert wrong.status_code == 401
    for i in range(3):
        assert send(t, submission(video_id=f'okvideo{i:04d}')).status_code == 202, 'the hub still gets through'
    assert send(t, submission(video_id='overlimit00')).status_code == 429, 'the hub’s own requests count'
    # One address is still held to its own limit, before its token is looked at.
    other = Owner(state=True)
    other.site.api_limit.limit = 2
    for _ in range(2):
        other.new_client().post('/api/lyrics', content=b'{}', headers={'authorization': 'Bearer x', 'content-type': 'application/json'})
    assert send(other, submission()).status_code == 429


def test_submissions_are_saved_in_batches_at_most_every_ten_minutes():
    t = Owner(state=True)
    box = t.site.lyrics

    def saves() -> int:
        return len([n for n, _ in t.backend.writes if n == 'lyrics.json'])

    assert send(t, submission(video_id='aaaaaaaaaaa')).status_code == 202
    assert send(t, submission(video_id='bbbbbbbbbbb')).status_code == 202
    assert saves() == 0, 'a minute to gather a burst'
    t.clock.advance(box.BATCH_WAIT)
    assert send(t, submission(video_id='ccccccccccc')).status_code == 202
    assert saves() == 1, 'the three, saved together'
    for i in range(5):
        t.clock.advance(60)
        assert send(t, submission(video_id=f'later{i:06d}', from_app='b' * 32)).status_code == 202
    assert saves() == 1, 'not again within ten minutes'
    t.clock.advance(box.FLUSH_EVERY)
    assert send(t, submission(video_id='ddddddddddd', from_app='c' * 32)).status_code == 202
    assert saves() == 2
    # A decision saves at once, with what came in meanwhile.
    send(t, submission(video_id='eeeeeeeeeee', from_app='c' * 32))
    t.sign_in()
    first = box.waiting()[-1]['id']
    done = decide(t, [first], 'reject', code=t.next_code())
    assert done.status_code == 303 and saves() == 3 and box.due_at() is None, 'nothing left only in memory'
    again = Owner(state=True, backend=t.backend)
    again.site.account.load()
    assert again.site.lyrics.load()
    assert {e['video_id'] for e in again.site.lyrics.waiting()} == {e['video_id'] for e in box.waiting()}
    assert 'eeeeeeeeeee' in {e['video_id'] for e in again.site.lyrics.waiting()}


def test_at_most_so_many_a_day():
    t = Owner(state=True)
    t.site.lyrics.MAX_PER_DAY = 3
    for i in range(3):
        assert send(t, submission(video_id=f'day{i:08d}', from_app=f'{i:032x}')).status_code == 202
    full = send(t, submission(video_id='dayXXXXXXXX', from_app='f' * 32))
    assert full.status_code == 503 and full.json()['error'] == 'full' and 'in a day' in full.json()['why']
    t.clock.advance(86400)
    assert send(t, submission(video_id='dayXXXXXXXX', from_app='f' * 32)).status_code == 202


def test_lyrics_never_wait_on_the_owners_account_lock():
    import threading

    t = Owner(state=True)
    assert send(t, submission(video_id='warmup00000')).status_code == 202
    held, release = threading.Event(), threading.Event()

    def hold():
        with t.site.account._lock:
            held.set()
            release.wait(10)

    threading.Thread(target=hold, daemon=True).start()
    assert held.wait(5)
    try:
        t.clock.advance(t.site.lyrics.BATCH_WAIT)
        done = send(t, submission(video_id='whilelocked'))
        assert done.status_code == 202, 'taken and saved while the account is busy'
        assert 'lyrics.json' in t.backend.files
    finally:
        release.set()


def test_what_is_in_memory_is_saved_as_the_site_stops():
    t = Owner(state=True)
    with t.new_client() as client:
        done = client.post('/api/lyrics', content=json.dumps(submission()).encode(),
                           headers={'authorization': f'Bearer {TOKEN}', 'content-type': 'application/json'})
        assert done.status_code == 202 and 'lyrics.json' not in t.backend.files
    assert b'"sealed"' in t.backend.files['lyrics.json']


def test_a_trailing_newline_gets_nowhere():
    for change, field in (({'video_id': 'dQw4w9WgXcQ\n'}, 'video_id'), ({'from_app': APP + '\n'}, 'from_app')):
        with pytest.raises(lyrics.LyricsError) as caught:
            lyrics.parse(submission(**change), START)
        assert caught.value.field == field
    t = Owner(state=True)
    lid = send(t, submission()).json()['id']
    assert t.site.lyrics.find(lid) is not None and t.site.lyrics.find(lid + '\n') is None
    from control import livefile, render, sources

    assert livefile.INSTALL_ID.match('a' * 32) and not livefile.INSTALL_ID.match('a' * 32 + '\n')
    assert render.SERVICE_ID.match('srv-relay00001') and not render.SERVICE_ID.match('srv-relay00001\n')
    assert sources._apps({'online': 1, 'platforms': {'android\n': 1}, 'versions': {'5.0.0\n': 1}}) == \
        {'online': 1, 'platforms': {}, 'versions': {}}
    t.sign_in()
    page = t.client.get('/lyrics')
    done = t.client.post('/lyrics/decide', data={'csrf': t.csrf(page.text), 'id': lid + '\n', 'decision': 'approve',
                                                 'tab': 'waiting', 'code': t.next_code()})
    assert done.status_code == 303 and not t.site.lyrics.approved(), 'not an id this site gave'


def test_a_huge_time_is_refused_not_a_crash():
    t = Owner(state=True)
    raw = (b'{"video_id": "dQw4w9WgXcQ", "title": "x", "artist": "", "synced": true, "from_app": "' + APP.encode()
           + b'", "submitted_at": ' + str(int(START)).encode() + b', "lines": [{"t": 1' + b'0' * 400 + b', "text": "a"}]}')
    done = send(t, None, raw=raw)
    assert done.status_code == 400 and done.json()['error'] == 'lines[0].t'
    with pytest.raises(lyrics.LyricsError):
        lyrics.parse(submission(submitted_at=10 ** 400), START)


def failing_on(backend, name):
    """The state repository refuses writes to *name* (only)."""

    real = backend.update

    def update(file, make, message):
        if file == name:
            from control.statestore import StateError

            raise StateError('no answer')
        return real(file, make, message)

    backend.update = update
    return real


def test_a_decision_says_what_was_kept_when_the_list_was_not():
    backend = MemoryBackend()
    t = Owner(state=True, backend=backend)
    a = send(t, submission()).json()['id']
    t.sign_in()
    real = failing_on(backend, 'lyrics.json')
    done = decide(t, [a], 'approve', code=t.next_code())
    assert done.status_code == 303
    page = t.client.get(done.headers['location']).text
    assert 'approved and kept, but the list of what waits could not be saved just now' in page
    assert 'Nothing was changed' not in page
    assert [e['id'] for e in t.site.lyrics.approved()] == [a] and b'"sealed"' in backend.files['approved.json']
    assert not t.site.lyrics.waiting(), 'not shown as waiting as well'
    assert any(e['w'].startswith('Lyrics approved: A song') for e in t.site.account.audit)
    backend.update = real
    assert t.site.lyrics.flush() and 'lyrics.json' in backend.files, 'saved with the next save'


def test_a_decision_not_kept_at_all_says_nothing_changed():
    backend = MemoryBackend()
    t = Owner(state=True, backend=backend)
    a = send(t, submission()).json()['id']
    t.sign_in()
    failing_on(backend, 'approved.json')
    done = decide(t, [a], 'approve', code=t.next_code())
    page = t.client.get(done.headers['location']).text
    assert 'Nothing was changed' in page
    assert not t.site.lyrics.approved() and [e['id'] for e in t.site.lyrics.waiting()] == [a]
    assert not any(e['w'].startswith('Lyrics approved') for e in t.site.account.audit)
