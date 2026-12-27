import hashlib
import json

import pytest

from dannify import owner_lyrics, signing

SECRET = bytes(range(32, 64))  # a key for these tests only
PUBLIC = signing.public_key(SECRET).hex()
SONG = 'dQw4w9WgXcQ'


def signed(details: dict, kind: str = owner_lyrics.KIND, secret: bytes = SECRET) -> tuple[bytes, str]:
    raw = json.dumps(details).encode('utf-8')
    digest = hashlib.sha256(raw).hexdigest()
    return raw, signing.sign(secret, signing.statement(kind, str(details['version']), digest)).hex()


FILE = {
    'version': 3,
    'lyrics': {
        SONG: {'title': 'A song', 'artist': 'Someone', 'synced': True,
               'lines': [{'t': 1.5, 'text': 'first'}, {'t': 4.0, 'text': 'second'}]},
        'plainSong01': {'title': 'Words', 'synced': False, 'lines': [{'t': None, 'text': 'only words'}]},
        'bad': {'synced': True, 'lines': [{'t': 1, 'text': 'x'}]},
        'badTimes001': {'synced': True, 'lines': [{'t': 'soon', 'text': 'x'}]},
    },
}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(owner_lyrics, '_state', {'version': 0, 'lyrics': {}, 'looked': 0.0})
    monkeypatch.setattr(owner_lyrics, '_keys', lambda: (PUBLIC,))
    monkeypatch.setattr(owner_lyrics, '_dir', tmp_path)


def test_a_signed_file_is_taken_with_only_its_good_songs():
    raw, sig = signed(FILE)
    found = owner_lyrics.accept(raw, sig, (PUBLIC,))
    assert set(found['lyrics']) == {SONG, 'plainSong01'}
    assert owner_lyrics._take(found)
    assert owner_lyrics.find(SONG) == {
        'synced': [{'time': 1.5, 'text': 'first'}, {'time': 4.0, 'text': 'second'}], 'plain': 'first\nsecond',
    }
    assert owner_lyrics.find('plainSong01') == {'synced': [], 'plain': 'only words'}
    assert owner_lyrics.find('nothingHere') is None


def test_a_control_file_or_another_key_is_never_taken_as_lyrics():
    raw, sig = signed(FILE, kind='live-control')
    assert owner_lyrics.accept(raw, sig, (PUBLIC,)) is None
    raw, sig = signed(FILE, secret=bytes(range(64, 96)))
    assert owner_lyrics.accept(raw, sig, (PUBLIC,)) is None


def test_an_older_file_never_replaces_a_newer_one(tmp_path):
    raw, sig = signed(FILE)
    owner_lyrics._take(owner_lyrics.accept(raw, sig, (PUBLIC,)))
    older = {**FILE, 'version': 2, 'lyrics': {}}
    raw, sig = signed(older)
    assert not owner_lyrics._take(owner_lyrics.accept(raw, sig, (PUBLIC,)))
    assert owner_lyrics.find(SONG)


def test_kept_on_disk_and_read_back_at_the_next_start(tmp_path):
    raw, sig = signed(FILE)
    (tmp_path / 'owner-lyrics.json').write_bytes(raw)
    (tmp_path / 'owner-lyrics.json.dsig').write_text(sig, encoding='utf-8')
    owner_lyrics.init(tmp_path)
    assert owner_lyrics.version() == 3 and owner_lyrics.find(SONG)
