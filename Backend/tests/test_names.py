"""A video's date or view count, put by YouTube Music where its artists go,
is never taken for an artist: not when its history comes in, and not from a
listen kept before (it once topped Your Soundtrack as "Apr 16, 2025")."""

from __future__ import annotations

import pytest

from dannify import account, playlists
from dannify.names import not_an_artist


@pytest.mark.parametrize(
    'text',
    ['Apr 16, 2025', '16 avr. 2025', '16. Apr. 2025', '16/04/2025', '2025-04-16', '1.2M views', '934K views', '12 vues', ''],
)
def test_dates_and_counts_are_not_artists(text):
    assert not_an_artist(text)


@pytest.mark.parametrize(
    'name',
    ['Justus Myello', 'Sauti Sol', 'The 1975', 'Blink-182', '50 Cent', '2 Chainz', 'UB40', 'Class of 2025', 'Boyz II Men'],
)
def test_names_are_artists(name):
    assert not not_an_artist(name)


def test_history_item_keeps_only_real_artists():
    item = {
        'videoId': 'abc12345678',
        'title': 'Live in Nairobi',
        'artists': [{'name': 'Bien', 'id': 'UC123'}, {'name': 'Apr 16, 2025', 'id': None}, {'name': '1.2M views'}],
    }
    song = account.song_from_item(item)
    assert song['artists'] == ['Bien']


def test_a_kept_listen_is_cleaned_as_it_is_read():
    track = playlists.clean_track(
        {'video_id': 'abc12345678', 'title': 'Live', 'artists': ['Apr 16, 2025', 'Bien'], 'artist_ids': [{'name': 'Bien', 'id': 'UC1'}]}
    )
    assert track['artists'] == ['Bien']


def test_an_artist_page_wins_over_the_shape_of_a_name():
    track = playlists.clean_track(
        {'video_id': 'abc12345678', 'title': 'x', 'artists': ['16/04/2025'], 'artist_ids': [{'name': '16/04/2025', 'id': 'UC9'}]}
    )
    assert track['artists'] == ['16/04/2025']
