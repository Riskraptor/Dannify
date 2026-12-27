"""An address YouTube Music has nothing at is said to the window as such, and
is no fault of Dannify's: reported from the field as errors at album() and
playlist()."""

import pytest

from dannify import explorer


class Ytm:
    def get_album(self, browse_id):
        raise AssertionError('never asked with an id that is no album')

    def get_album_browse_id(self, playlist_id):
        return ''

    def get_playlist(self, pid, limit=0):
        raise KeyError('contents')


@pytest.fixture(autouse=True)
def ytm(monkeypatch):
    monkeypatch.setattr(explorer, '_ytm', lambda: Ytm())
    monkeypatch.setattr(explorer, '_cache_get', lambda key: None)


def test_an_id_that_is_no_album_is_not_found():
    with pytest.raises(explorer.NotFound):
        explorer.album('UCabcdefgh')


def test_an_albums_playlist_with_no_album_behind_it_is_not_found():
    with pytest.raises(explorer.NotFound):
        explorer.album('OLAK5uy_abcdefgh')


def test_a_playlist_that_cannot_be_opened_is_not_found():
    with pytest.raises(explorer.NotFound):
        explorer.playlist('RDabcdefgh')


def test_an_artist_id_with_nothing_behind_it_is_no_such_artist(monkeypatch):
    class Refusing:
        def get_artist(self, browse_id):
            raise RuntimeError('Server returned HTTP 400: Bad Request.')

    monkeypatch.setattr(explorer, '_ytm', lambda: Refusing())
    with pytest.raises(LookupError):
        explorer.artist('nope')


def test_a_real_artists_page_failing_is_not_no_such_artist(monkeypatch):
    class Refusing:
        def get_artist(self, browse_id):
            raise RuntimeError('Server returned HTTP 400: Bad Request.')

    monkeypatch.setattr(explorer, '_ytm', lambda: Refusing())
    with pytest.raises(RuntimeError):
        explorer.artist('UC' + 'a' * 22)
