import pytest
from loguru import logger

from dannify import faults, hub


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(faults, '_told', set())
    monkeypatch.setattr(faults, '_day', {'date': '', 'count': 0})
    monkeypatch.setattr(faults, '_off', {'off': False})
    hub._outbox.clear()
    yield
    hub._outbox.clear()


def test_nothing_that_could_name_someone_goes():
    told = faults.tidy(
        "KeyError: 'Sauti Sol - Suzanna' in C:\\Users\\Amina\\Music\\x.dnf from https://example.com/a?b=c "
        "for amina@mail.com token=abcd1234efgh id 3f9a0c1b2d4e5f60 at 12:30"
    )
    for gone in ('Sauti', 'Amina', 'example.com', 'amina@mail.com', 'abcd1234efgh', '3f9a0c1b2d4e5f60', '12:30'):
        assert gone not in told
    assert told.startswith('KeyError:')


def test_the_same_error_from_two_songs_is_one():
    a = faults.signature('py', "KeyError: 'Song A' at 12", 'lyrics:find')
    b = faults.signature('py', "KeyError: 'Song B' at 99", 'lyrics:find')
    assert a == b
    assert a != faults.signature('py', "KeyError: 'x'", 'lyrics:other')


def test_an_error_is_told_once_a_run_and_network_trouble_never():
    assert faults.note('py', 'ValueError: bad thing', 'player:seek')
    assert not faults.note('py', 'ValueError: bad thing', 'player:seek')
    assert not faults.note('py', 'requests.exceptions.ConnectionError: Max retries exceeded', 'search:run')
    assert [m['t'] for m in hub._outbox] == ['fault']
    assert hub._outbox[0]['msg'] == 'ValueError: bad thing' and hub._outbox[0]['at'] == 'player:seek'


def test_a_day_has_a_most_and_it_can_be_turned_off():
    for n in range(faults.MAX_A_DAY + 5):
        faults.note('py', f'Error kind {chr(65 + n % 26)}{n // 26}', f'here:{n}')
    assert len(hub._outbox) == faults.MAX_A_DAY
    faults.set_off(True)
    hub._outbox.clear()
    assert not faults.note('py', 'Another', 'elsewhere')
    assert not hub._outbox


def test_errors_logged_are_told_with_where_in_our_code():
    sink = logger.add(faults._sink, level='ERROR', format='{message}', catch=True)
    try:
        try:
            {}['missing']
        except KeyError:
            logger.exception('lookup failed')
    finally:
        logger.remove(sink)
    told = [m for m in hub._outbox if m['t'] == 'fault']
    assert told and told[0]['msg'].startswith('KeyError') and 'test_faults:' in told[0]['at']


def test_song_ids_and_files_are_taken_out_and_plain_words_kept():
    assert faults.tidy('ERROR: [youtube] dQw4w9WgXcQ: Video unavailable') == 'ERROR: [youtube] <id>: Video unavailable'
    assert 'Song' not in faults.tidy('repair failed for Artist/Album/Song.m4a')
    assert faults.tidy('KeyError: information missing') == 'KeyError: information missing'


def test_a_logged_line_without_an_error_tells_only_where():
    sink = logger.add(faults._sink, level='ERROR', format='{message}', catch=True)
    try:
        logger.error('cannot open {}', 'Sauti Sol - Suzanna.m4a')
    finally:
        logger.remove(sink)
    told = [m for m in hub._outbox if m['t'] == 'fault']
    assert told and told[0]['msg'] == 'Logged error' and 'Sauti' not in str(told[0])
