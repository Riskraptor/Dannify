"""A song whose lyrics a slower source may still improve says so, so the page asks again."""
from dannify import lyrics


def test_a_song_is_improving_only_while_its_slow_source_is_out():
    song = {'name': 'Calm Down', 'artists': ['Rema'], 'duration': 239}
    key = lyrics._cache_key(song) + lyrics._extras_tag()
    assert not lyrics.improving(song)
    lyrics._improving.add(key)
    try:
        assert lyrics.improving(song)
        assert not lyrics.improving({'name': 'Another song', 'artists': ['Rema'], 'duration': 200})
    finally:
        lyrics._improving.discard(key)
    assert not lyrics.improving(song)
