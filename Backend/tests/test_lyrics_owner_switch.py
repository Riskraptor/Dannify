"""The owner's switch for the extra lyrics sources (control.py FEATURES
``lyrics_more``, ``lyrics_lrcred``, ``lyrics_kugou``, ``lyrics_qq``): said in
the signed live file, it leaves those sources out of every lookup without a
release, and with nothing said Settings decide, as before."""

from __future__ import annotations

import pytest

from dannify import control, live, lyrics, lyrics_more
from tests.test_lyrics_flow import _quiet, install  # noqa: F401 - the fixture is used by name

ALL = ('lrcred', 'kugou', 'qq')


def owner_says(monkeypatch, off):
    monkeypatch.setattr(live, 'current', lambda: {'off': off})


def test_each_source_and_all_of_them_are_parts_the_owner_can_name():
    for name in ('lyrics_more', 'lyrics_lrcred', 'lyrics_kugou', 'lyrics_qq'):
        assert control.FEATURES[name] == ()
    # Every source the window can switch has a switch of the owner's too.
    assert {f'lyrics_{s}' for s in lyrics_more.SOURCES} <= set(control.FEATURES)


def test_switched_off_they_refuse_no_address(monkeypatch):
    owner_says(monkeypatch, {'lyrics_more': {'text': {'en': 'Back soon'}}})
    assert 'lyrics_more' in control.switched_off()
    for path in ('/api/lyrics', '/api/lyrics/versions', '/api/lyrics/search', '/api/lyrics/romanize'):
        assert control.blocked(path) is None


@pytest.mark.parametrize(('off', 'asked'), [
    ({}, ALL),
    ({'lyrics_kugou': {}}, ('lrcred', 'qq')),
    ({'lyrics_lrcred': {}, 'lyrics_qq': {}}, ('kugou',)),
    ({'lyrics_more': {}}, ()),
    (['lyrics_qq'], ('lrcred', 'kugou')),
    # Only for other copies: this one keeps them.
    ({'lyrics_more': {'platforms': ['windows']}}, ALL),
])
def test_the_sources_asked_are_settings_less_the_owner_s_switches(monkeypatch, off, asked):
    monkeypatch.setattr(control, '_platform', 'android')
    monkeypatch.setattr(lyrics, '_extras', ALL)
    owner_says(monkeypatch, off)
    assert lyrics.extra_sources() == asked


def test_settings_still_decide_what_the_owner_left_on(monkeypatch):
    monkeypatch.setattr(lyrics, '_extras', ('kugou',))
    owner_says(monkeypatch, {'lyrics_lrcred': {}})
    assert lyrics.extra_sources() == ('kugou',)


def test_an_unreadable_live_file_leaves_settings_in_charge(monkeypatch):
    monkeypatch.setattr(lyrics, '_extras', ALL)

    def broken():
        raise RuntimeError('no file')

    monkeypatch.setattr(live, 'current', broken)
    assert lyrics.extra_sources() == ALL


def test_switched_off_the_lookup_is_lrclib_and_youtube_music_alone(monkeypatch):
    song, asked = install(monkeypatch, 'calm_down')
    owner_says(monkeypatch, {'lyrics_more': {}})
    found = lyrics.fetch(song, ['lrclib'])
    assert set(asked) <= {'ytm', 'lrclib'}
    assert ((found.about or {}).get('source') or 'lrclib') in ('ytm', 'lrclib')


def test_switching_one_off_looks_the_song_up_again_without_it(monkeypatch):
    song, asked = install(monkeypatch, 'calm_down')
    lyrics.fetch(song, ['lrclib'])
    assert 'lrcred' in asked
    asked.clear()
    owner_says(monkeypatch, {'lyrics_lrcred': {}})
    found = lyrics.fetch(song, ['lrclib'])
    assert 'lrclib' in asked, 'not the copy kept with lrc.red asked'
    assert 'lrcred' not in asked
    assert (found.about or {}).get('source') != 'lrcred'
