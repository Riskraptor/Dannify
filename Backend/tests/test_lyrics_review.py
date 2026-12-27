from dannify import hub, lyrics_review


def test_timed_lyrics_go_as_lines_with_their_times():
    found = lyrics_review.message('dQw4w9WgXcQ', 'A song', 'Someone', '[00:01.50]first\n[00:04.25]second\n', '')
    assert found == {
        't': 'lyrics', 'video_id': 'dQw4w9WgXcQ', 'title': 'A song', 'artist': 'Someone', 'synced': True,
        'lines': [{'t': 1.5, 'text': 'first'}, {'t': 4.25, 'text': 'second'}],
    }


def test_plain_lyrics_go_untimed():
    found = lyrics_review.message('dQw4w9WgXcQ', 'A song', '', '', 'one\ntwo')
    assert found['synced'] is False and found['lines'] == [{'t': None, 'text': 'one'}, {'t': None, 'text': 'two'}]


def test_nothing_goes_without_a_song_or_words():
    assert lyrics_review.message('', 'A song', '', '[00:01.00]x', '') is None
    assert lyrics_review.message('not-an-id', 'A song', '', '[00:01.00]x', '') is None
    assert lyrics_review.message('dQw4w9WgXcQ', '', '', '[00:01.00]x', '') is None
    assert lyrics_review.message('dQw4w9WgXcQ', 'A song', '', '', '  \n ') is None


def test_sent_lyrics_wait_on_the_line():
    hub._outbox.clear()
    assert lyrics_review.send('dQw4w9WgXcQ', 'A song', '', '[00:01.00]x', '')
    assert hub._outbox[-1]['video_id'] == 'dQw4w9WgXcQ'
    hub._outbox.clear()
