from dannify import downloader


def test_yt_dlp_retries_are_spread_over_about_a_minute():
    waits = [downloader._retry_sleep(n) for n in range(10)]
    assert waits[:5] == [0.5, 1.0, 2.0, 4.0, 8.0]
    assert max(waits) == 8.0
    assert 45 <= sum(waits) <= 75


def test_yt_dlp_can_call_the_wait_by_its_own_keyword():
    # yt-dlp calls these with n=...: named anything else, every retry of a
    # song on a weak network ended in a TypeError instead of a retry
    # (reported from phones on 5.0.0).
    assert downloader._retry_sleep(n=3) == 4.0
