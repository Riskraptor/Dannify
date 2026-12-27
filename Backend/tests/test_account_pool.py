import pytest
from urllib3.exceptions import MaxRetryError, NewConnectionError, ProtocolError

from dannify import account


def _retry():
    return account._POOL.max_retries


def test_a_search_whose_answer_never_came_is_asked_again():
    # Allowed once more, and that is the last: more kept a worker on a dead line.
    after = _retry().increment('POST', '/youtubei/v1/search?prettyPrint=false', error=ProtocolError('Remote end closed connection'))
    assert after.read == 0
    with pytest.raises(MaxRetryError):
        after.increment('POST', '/youtubei/v1/search?prettyPrint=false', error=ProtocolError('Remote end closed connection'))


def test_a_change_to_the_account_is_not_sent_twice():
    with pytest.raises(ProtocolError):
        _retry().increment('POST', '/youtubei/v1/browse/edit_playlist?prettyPrint=false', error=ProtocolError('Remote end closed connection'))


def test_a_change_that_never_left_is_tried_again():
    after = _retry().increment('POST', '/youtubei/v1/like/like', error=NewConnectionError(None, 'Failed to resolve'))
    assert after.connect == 0


def test_tries_run_out():
    retry = _retry()
    with pytest.raises(MaxRetryError):
        for _ in range(5):
            retry = retry.increment('POST', '/youtubei/v1/search', error=NewConnectionError(None, 'Failed to resolve'))


def test_every_client_shares_one_pool_and_letting_one_go_keeps_it():
    one, two = account._TimeoutSession(), account._TimeoutSession()
    assert one.get_adapter('https://music.youtube.com/') is two.get_adapter('https://music.youtube.com/') is account._POOL
    one.close()
    assert two.get_adapter('https://music.youtube.com/') is account._POOL
    assert account._POOL.poolmanager is not None


def test_idle_connections_are_let_go_before_the_next_request(monkeypatch):
    from dannify import netpool

    class Request:
        url = 'https://music.youtube.com/youtubei/v1/search'

    shared = netpool.session().get_adapter(Request.url)
    let_go = []
    monkeypatch.setattr(shared, '_let_go', let_go.append)
    monkeypatch.setattr(shared, '_used', {'music.youtube.com': 0.0})
    monkeypatch.setattr('requests.adapters.HTTPAdapter.send', lambda self, request, **kw: 'sent')
    assert account._POOL.send(Request()) == 'sent'
    assert let_go == ['music.youtube.com']
    assert account._POOL.send(Request()) == 'sent'
    assert let_go == ['music.youtube.com']  # used just now: kept


def test_a_search_and_the_song_after_it_share_one_connection():
    from dannify import netpool

    # One pool of connections, the stream's: what a search opened to YouTube
    # Music is there for the song's address, and the other way round.
    assert account._POOL.poolmanager is netpool.connections()
    assert netpool.session().get_adapter('https://music.youtube.com/').poolmanager is netpool.connections()
    # With this client's own tries still.
    assert account._POOL.max_retries.total == 1
