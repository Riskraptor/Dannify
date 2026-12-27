"""The signed update manifest (5.0): one file that says what the newest
release is and where its files are, asked of several hosts in turn, so an
update is found and fetched with GitHub down. Believed only when the
release key signed it, it has not expired, and it names the release it is
for; its mirrors are then trusted for that release's files, each of which
is still checked against its own signature."""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error

import pytest

from dannify import signing, updates

SECRET = bytes(range(64, 96))  # a release key for these tests only
PUBLIC = signing.public_key(SECRET).hex()
ORIGINAL = updates._from_manifest
LIVE = 'https://dannify-live.onrender.com/update.json'
SITE = 'https://dannify-app.vercel.app/update.json'
GITHUB = 'https://github.com/Riskraptor/Dannify/releases/latest/download/update.json'
MIRRORS = ['https://github.com/Riskraptor/Dannify/releases/download/v9.0.0/', 'https://dannify-app.vercel.app/dl/v9.0.0/']


def manifest(**changes) -> dict:
    data = {
        'version': '9.0.0', 'tag': 'v9.0.0', 'published': '2026-11-01T00:00:00Z', 'expires': time.time() + 86400,
        'notes': 'New things', 'mirrors': MIRRORS,
        'files': [{'name': 'Dannify-Setup-9.0.0.exe', 'size': 7, 'sha256': hashlib.sha256(b'setup!!').hexdigest()}],
    }
    data.update(changes)
    return data


def signed(data: dict, secret: bytes = SECRET) -> tuple[bytes, str]:
    raw = json.dumps(data).encode('utf-8')
    statement = signing.statement('update', str(data['version']), hashlib.sha256(raw).hexdigest())
    return raw, signing.sign(secret, statement).hex()


@pytest.fixture(autouse=True)
def keyed(monkeypatch):
    monkeypatch.setattr(updates, 'PUBLIC_KEY', PUBLIC)
    monkeypatch.setattr(updates, '_from_manifest', ORIGINAL)
    monkeypatch.setitem(updates._settings, 'channel', 'stable')
    monkeypatch.delenv('DANNIFY_UPDATE_API', raising=False)
    monkeypatch.setattr(updates, '_mirror_bases', [])


def serve(monkeypatch, files: dict[str, bytes]) -> list[str]:
    asked: list[str] = []

    def get_bytes(url, limit=512 * 1024):
        asked.append(url)
        if url not in files:
            raise urllib.error.URLError('down')
        return files[url]

    monkeypatch.setattr(updates, '_get_bytes', get_bytes)
    return asked


def test_the_manifest_on_the_live_site_is_read_first_and_github_left_alone(monkeypatch):
    raw, sig = signed(manifest())
    asked = serve(monkeypatch, {LIVE: raw, LIVE + '.dsig': sig.encode()})
    monkeypatch.setattr(updates, '_get_text', lambda url: pytest.fail('latest.json was asked'))
    monkeypatch.setattr(updates, '_get', lambda url: pytest.fail('the API was asked'))
    release = updates._fetch_latest()
    assert release['tag_name'] == 'v9.0.0' and release['body'] == 'New things'
    assert release['assets'][0]['browser_download_url'] == MIRRORS[0] + 'Dannify-Setup-9.0.0.exe'
    assert asked == [LIVE, LIVE + '.dsig']


def test_with_github_down_the_manifest_still_comes_from_another_host(monkeypatch):
    raw, sig = signed(manifest())
    serve(monkeypatch, {SITE: raw, SITE + '.dsig': sig.encode()})
    assert updates._fetch_latest()['tag_name'] == 'v9.0.0'


@pytest.mark.parametrize('how', ['forged', 'expired', 'other release', 'no mirrors'])
def test_a_manifest_that_does_not_hold_up_is_passed_over(monkeypatch, how):
    good_raw, good_sig = signed(manifest())
    if how == 'forged':
        bad_raw, bad_sig = signed(manifest(), secret=bytes(range(32)))
    elif how == 'expired':
        bad_raw, bad_sig = signed(manifest(expires=time.time() - 1))
    elif how == 'other release':
        bad_raw, bad_sig = signed(manifest(tag='v8.0.0'))
    else:
        bad_raw, bad_sig = signed(manifest(mirrors=[]))
    serve(monkeypatch, {LIVE: bad_raw, LIVE + '.dsig': bad_sig.encode(), GITHUB: good_raw, GITHUB + '.dsig': good_sig.encode()})
    assert updates._fetch_latest()['tag_name'] == 'v9.0.0'
    assert updates._mirror_bases == MIRRORS


def test_without_a_believed_manifest_the_old_ways_still_answer(monkeypatch):
    serve(monkeypatch, {})
    release = {'tag_name': 'v8.5.0', 'assets': [{'name': 'x', 'browser_download_url': 'https://github.com/x'}]}
    monkeypatch.setattr(updates, '_get_text', lambda url: json.dumps(release))
    assert updates._fetch_latest()['tag_name'] == 'v8.5.0'


def test_the_mirrors_of_a_believed_manifest_are_trusted_and_offered_in_turn(monkeypatch):
    raw, sig = signed(manifest())
    serve(monkeypatch, {LIVE: raw, LIVE + '.dsig': sig.encode()})
    assert not updates.trusted_asset(MIRRORS[1] + 'Dannify-Setup-9.0.0.exe'), 'not before a manifest names it'
    updates._fetch_latest()
    assert updates.trusted_asset(MIRRORS[1] + 'Dannify-Setup-9.0.0.exe')
    assert not updates.trusted_asset('https://dannify-app.vercel.app/elsewhere/Dannify-Setup-9.0.0.exe')
    assert not updates.trusted_asset('http://dannify.vercel.app/dl/v9.0.0/Dannify-Setup-9.0.0.exe')
    assert updates.alternatives(MIRRORS[0] + 'Dannify-Setup-9.0.0.exe') == [m + 'Dannify-Setup-9.0.0.exe' for m in MIRRORS]


def test_a_download_carries_on_from_the_next_mirror(monkeypatch, tmp_path):
    raw, sig = signed(manifest())
    serve(monkeypatch, {LIVE: raw, LIVE + '.dsig': sig.encode()})
    updates._fetch_latest()
    body = b'setup!!'
    statement = signing.statement('installer', '9.0.0', hashlib.sha256(body).hexdigest())
    file_sig = signing.sign(SECRET, statement).hex()
    tried: list[str] = []

    class Answer:
        status = 200

        def __init__(self, data):
            self.data, self.headers = data, {'Content-Length': str(len(data))}

        def read(self, size=-1):
            out, self.data = self.data[:size if size >= 0 else None], self.data[size if size >= 0 else len(self.data):]
            return out

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def urlopen(request, timeout=0):
        url = request.full_url if hasattr(request, 'full_url') else request
        tried.append(url)
        if url.startswith(MIRRORS[0]):
            raise urllib.error.URLError('GitHub is down')
        return Answer(body)

    monkeypatch.setattr(updates.urllib.request, 'urlopen', urlopen)
    monkeypatch.setattr(updates, '_get_text', lambda url: file_sig if url.startswith(MIRRORS[1]) else (_ for _ in ()).throw(urllib.error.URLError('down')))
    monkeypatch.setattr(updates.osenv, 'PLATFORM', 'windows')
    monkeypatch.setattr(updates.osenv, 'IS_WINDOWS', True)
    target = updates.download(MIRRORS[0] + 'Dannify-Setup-9.0.0.exe', tmp_path, version='9.0.0',
                              signature_url=MIRRORS[0] + 'Dannify-Setup-9.0.0.exe.dsig')
    assert target.read_bytes() == body
    assert tried[0].startswith(MIRRORS[0]) and tried[1].startswith(MIRRORS[1])


def test_a_fetch_that_failed_on_the_way_is_asked_once_more(monkeypatch):
    import io
    import urllib.error

    calls = []

    class Answer(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def flaky(request, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.URLError(OSError(7, 'No address associated with hostname'))
        return Answer(b'{"ok": 1}')

    monkeypatch.setattr(updates.urllib.request, 'urlopen', flaky)
    assert updates._get_bytes('https://dannify-live.onrender.com/update.json') == b'{"ok": 1}'
    assert len(calls) == 2


def test_an_answer_from_the_server_is_not_asked_again(monkeypatch):
    import urllib.error

    calls = []

    def refused(request, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(request.full_url, 404, 'Not Found', {}, None)

    monkeypatch.setattr(updates.urllib.request, 'urlopen', refused)
    with pytest.raises(urllib.error.HTTPError):
        updates._get_bytes('https://dannify-live.onrender.com/update.json')
    assert calls == [1]


def test_a_mirror_that_refuses_ranges_hands_over_to_the_next(monkeypatch):
    # A Windows update fetches only the files that changed, as ranges of the
    # package archive. A mirror that answers a range with the whole file is
    # passed over for the next one, not the end of the update.
    from dannify import delta

    raw, sig = signed(manifest())
    serve(monkeypatch, {LIVE: raw, LIVE + '.dsig': sig.encode()})
    updates._fetch_latest()
    tried: list[str] = []

    def fetch(place):
        tried.append(place)
        if place.startswith(MIRRORS[0]):
            raise delta.RangeRefused('range request refused (200)')
        return 'fetched'

    assert updates._first_answer(MIRRORS[0] + 'package-9.0.0.zip', fetch) == 'fetched'
    assert tried == [MIRRORS[0] + 'package-9.0.0.zip', MIRRORS[1] + 'package-9.0.0.zip']


def test_the_manifest_is_found_on_the_websites_own_domain(monkeypatch):
    # The website's own domain since 2026-10-28; dannify-app.vercel.app is
    # still asked after it.
    raw, sig = signed(manifest())
    own = 'https://dannify.kavangi.co.ke/update.json'
    asked = serve(monkeypatch, {own: raw, own + '.dsig': sig.encode()})
    assert updates._fetch_latest()['tag_name'] == 'v9.0.0'
    assert asked[:3] == [LIVE, own, own + '.dsig']
    assert SITE in [base + 'update.json' for base in updates.MANIFEST_HOSTS]
