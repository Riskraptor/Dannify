"""Update downloads against a real server on this machine (127.0.0.1) that
can answer ranges or refuse them, crawl, stall, cut the line and serve the
wrong bytes. Each case has to end in a file that checks out, or in a clear
error with nothing wrong handed over (fetcher.py, delta.py, updates.py)."""

from __future__ import annotations

import hashlib
import http.server
import io
import json
import os
import random
import threading
import time
import zipfile

import pytest

from dannify import delta, fetcher, layout, signing, updates

BIG = random.Random(7).randbytes(3 * 1024 * 1024 + 12345)  # does not compress, not a round size
SHA = hashlib.sha256(BIG).hexdigest()


class Mirror:
    """How one mirror behaves. Every request it answers is noted."""

    def __init__(self, body: bytes = BIG) -> None:
        self.body = body
        self.ranges = True  # answers a range with 206
        self.rate = 0  # bytes a second, 0 for as fast as it goes
        self.stall_after = -1  # sends this many bytes of an answer, then goes quiet
        self.cut_after = -1  # sends this many bytes of an answer, then hangs up
        self.cuts_left = 10**9  # how many answers are cut that way
        self.refuse = 0  # answers with this status instead (404, 503)
        self.requests: list[str] = []  # the Range asked for ('' for none)
        self.active = 0
        self.most_at_once = 0


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    mirrors: dict[str, Mirror] = {}
    lock = threading.Lock()

    def log_message(self, *args):  # quiet
        pass

    def _mirror(self) -> Mirror | None:
        name = self.path.strip('/').split('/')[0]
        return self.mirrors.get(name)

    def do_HEAD(self):  # noqa: N802
        mirror = self._mirror()
        if mirror is None or mirror.refuse:
            self.send_response(mirror.refuse if mirror else 404)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Length', str(len(mirror.body)))
        self.send_header('Accept-Ranges', 'bytes' if mirror.ranges else 'none')
        self.end_headers()

    def do_GET(self):  # noqa: N802
        mirror = self._mirror()
        if mirror is None:
            self.send_response(404)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        asked = self.headers.get('Range') or ''
        with self.lock:
            if not self.path.endswith(('.dsig', '.json')):
                mirror.requests.append(asked)
            mirror.active += 1
            mirror.most_at_once = max(mirror.most_at_once, mirror.active)
        try:
            self._answer(mirror, asked)
        except (ConnectionError, OSError):
            pass  # the client went (a stall it gave up on, a race it lost)
        finally:
            with self.lock:
                mirror.active -= 1

    def _answer(self, mirror: Mirror, asked: str) -> None:
        if mirror.refuse:
            self.send_response(mirror.refuse)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        body, size = mirror.body, len(mirror.body)
        start, end = 0, size - 1
        if asked and mirror.ranges:
            first, _, last = asked.split('=', 1)[1].partition('-')
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
            if start >= size:
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{size}')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        else:
            self.send_response(200)
        part = body[start:end + 1]
        self.send_header('Content-Length', str(len(part)))
        self.send_header('ETag', '"same-everywhere"')
        self.end_headers()
        limit = len(part)
        cut = stall = False
        with self.lock:
            if mirror.cut_after >= 0 and mirror.cuts_left > 0:
                mirror.cuts_left -= 1
                limit, cut = min(limit, mirror.cut_after), True
        if mirror.stall_after >= 0 and mirror.stall_after < limit:
            limit, stall = mirror.stall_after, True
        sent = 0
        # A slow server sends little and often (a twentieth of a second's worth).
        step = min(16 * 1024, max(512, mirror.rate // 20)) if mirror.rate else 16 * 1024
        while sent < limit:
            chunk = part[sent:min(limit, sent + step)]
            self.wfile.write(chunk)
            sent += len(chunk)
            if mirror.rate:
                time.sleep(len(chunk) / mirror.rate)
        self.wfile.flush()
        if stall:
            time.sleep(4)  # quiet, line still open
        if cut or stall:
            self.close_connection = True
            try:
                self.connection.shutdown(2)
            except OSError:
                pass


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False


@pytest.fixture
def mirrors(monkeypatch):
    """Three mirrors (a, b, c) on one server here; tests change how each behaves."""

    _Handler.mirrors = {'a': Mirror(), 'b': Mirror(), 'c': Mirror()}
    httpd = _Server(('127.0.0.1', 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{httpd.server_address[1]}'
    # Quick enough for a test: a stall is half a second, and so on.
    monkeypatch.setattr(fetcher, 'STALL', 0.6)
    monkeypatch.setattr(fetcher, 'SLOW_WINDOW', 0.6)
    monkeypatch.setattr(fetcher, 'SLOW_BYTES', 64 * 1024)
    monkeypatch.setattr(fetcher, 'COOL', 0.3)
    monkeypatch.setattr(fetcher, 'RACE_TIME', 2.0)
    monkeypatch.setattr(fetcher, 'SPLIT_MIN', 256 * 1024)
    monkeypatch.setattr(fetcher, 'SAVE_EVERY', 0.05)
    monkeypatch.setattr(fetcher, 'TICK', 0.02)
    monkeypatch.setattr(fetcher, 'PAUSE', 0.05)
    monkeypatch.setattr(delta, 'STALL', 0.6)
    monkeypatch.setattr(delta, 'SLOW_WINDOW', 0.6)
    monkeypatch.setattr(delta, 'SLOW_BYTES', 64 * 1024)
    monkeypatch.setattr(delta, 'PIECE', 256 * 1024)
    yield base, _Handler.mirrors
    httpd.shutdown()
    httpd.server_close()


def urls(base, *names, file='file.bin'):
    return [f'{base}/{n}/{file}' for n in names]


# --- One file, fetched fast -----------------------------------------------------


def test_a_server_that_answers_ranges_is_read_in_parallel_pieces(mirrors, tmp_path):
    base, m = mirrors
    m['a'].rate = 4 * 1024 * 1024  # slow enough for the pieces to overlap
    seen = []
    got = fetcher.fetch(urls(base, 'a'), tmp_path / 'f.part', size=len(BIG), sha256=SHA,
                        progress=lambda done, total: seen.append((done, total)))
    assert got.read_bytes() == BIG
    assert len(m['a'].requests) >= 4 and m['a'].most_at_once >= 2
    # Honest progress: only ever up, ending at the whole size.
    assert [d for d, _ in seen] == sorted(d for d, _ in seen)
    assert seen[-1] == (len(BIG), len(BIG))
    assert not (tmp_path / 'f.part.map').exists()


def test_a_server_that_refuses_ranges_is_read_on_one_connection(mirrors, tmp_path):
    base, m = mirrors
    m['a'].ranges = False
    got = fetcher.fetch(urls(base, 'a'), tmp_path / 'f.part', size=len(BIG), sha256=SHA)
    assert got.read_bytes() == BIG
    assert len(m['a'].requests) == 1


def test_with_nothing_known_the_file_is_simply_fetched_whole(mirrors, tmp_path):
    base, m = mirrors
    got = fetcher.fetch(urls(base, 'a'), tmp_path / 'f.part')
    assert got.read_bytes() == BIG
    assert m['a'].requests == ['']  # one plain request, as before 5.2


def test_the_fastest_place_wins_the_race_and_does_the_work(mirrors, tmp_path):
    base, m = mirrors
    m['a'].rate = 64 * 1024  # the first named, but crawling
    order, learned = fetcher.race(urls(base, 'a', 'b'), total=len(BIG))
    assert order[0].startswith(f'{base}/b/')
    assert learned['bytes'][0].startswith(f'{base}/b/') and learned['bytes'][2] == BIG[:fetcher.PROBE]

    for mirror in m.values():
        mirror.requests.clear()
    got = fetcher.fetch(urls(base, 'a', 'b'), tmp_path / 'f.part', size=len(BIG), sha256=SHA)
    assert got.read_bytes() == BIG
    assert len(m['b'].requests) >= 2  # the race, then the download
    assert m['a'].requests == [f'bytes=0-{fetcher.PROBE - 1}']  # only ever in the race


def test_a_place_with_another_size_is_left_out_of_the_race(mirrors, tmp_path):
    base, m = mirrors
    m['a'].body = BIG + b'more'
    order, _ = fetcher.race(urls(base, 'a', 'b', 'c'), total=len(BIG))
    assert all(f'{base}/a/' not in u for u in order) and len(order) == 2


# --- Stalls, cuts, crawls ---------------------------------------------------------


def test_a_stalled_place_is_left_and_what_it_sent_is_kept(mirrors, tmp_path, monkeypatch):
    base, m = mirrors
    monkeypatch.setattr(fetcher, 'RACE_MIN', 10**12)  # a first, as named
    m['a'].stall_after = 1024 * 1024
    got = fetcher.fetch(urls(base, 'a', 'b'), tmp_path / 'f.part', size=len(BIG), sha256=SHA, connections=1)
    assert got.read_bytes() == BIG
    # b carried on from where a went quiet: it never sent the first megabyte.
    assert m['b'].requests and all(int(r.split('=')[1].split('-')[0]) >= 1024 * 1024 for r in m['b'].requests)


def test_a_line_that_is_cut_carries_on_from_where_it_stopped(mirrors, tmp_path):
    base, m = mirrors
    m['a'].cut_after, m['a'].cuts_left = 700_000, 1
    got = fetcher.fetch(urls(base, 'a'), tmp_path / 'f.part', size=len(BIG), sha256=SHA, connections=1)
    assert got.read_bytes() == BIG
    assert m['a'].requests[:2] == [f'bytes=0-{len(BIG) - 1}', f'bytes=700000-{len(BIG) - 1}']


def test_a_place_that_only_drips_is_treated_as_stalled(mirrors, tmp_path, monkeypatch):
    base, m = mirrors
    monkeypatch.setattr(fetcher, 'RACE_MIN', 10**12)  # a first, as named
    m['a'].rate = 20 * 1024  # bytes keep coming, but hardly any
    started = time.monotonic()
    got = fetcher.fetch(urls(base, 'a', 'b'), tmp_path / 'f.part', size=len(BIG), sha256=SHA,
                        connections=1)
    assert got.read_bytes() == BIG
    assert time.monotonic() - started < 30  # 3 MB at 20 KB/s would be 2.5 minutes


def test_a_download_stopped_part_way_carries_on_next_time(mirrors, tmp_path):
    base, m = mirrors
    partial = tmp_path / 'f.part'
    # Every answer gives 800 KB and then the line drops; the third try onwards
    # finds the server gone (as when the phone leaves the network).
    m['a'].cut_after = 800_000
    calls = {'n': 0}
    original = _Handler._answer

    def failing(self, mirror, asked):
        calls['n'] += 1
        if calls['n'] > 2:
            mirror.refuse = 503
        return original(self, mirror, asked)

    _Handler._answer = failing
    try:
        with pytest.raises(OSError):
            fetcher.fetch(urls(base, 'a'), partial, size=len(BIG), sha256=SHA, connections=1)
    finally:
        _Handler._answer = original
    assert partial.exists() and (tmp_path / 'f.part.map').exists()
    kept = json.loads((tmp_path / 'f.part.map').read_text())
    assert kept['holes'] == [[1_600_000, len(BIG)]]

    m['a'].refuse, m['a'].cut_after = 0, -1
    m['a'].requests.clear()
    seen = []
    got = fetcher.fetch(urls(base, 'a'), partial, size=len(BIG), sha256=SHA, connections=1,
                        progress=lambda done, total: seen.append(done))
    assert got.read_bytes() == BIG
    assert m['a'].requests == [f'bytes=1600000-{len(BIG) - 1}']
    assert seen[0] >= 1_600_000  # the bar starts where the download really is


def test_with_every_place_down_it_says_so(mirrors, tmp_path):
    base, m = mirrors
    for mirror in m.values():
        mirror.refuse = 503
    with pytest.raises(OSError):
        fetcher.fetch(urls(base, 'a', 'b'), tmp_path / 'f.part', size=len(BIG), sha256=SHA)


# --- Wrong bytes -----------------------------------------------------------------------


def _spoiled(body: bytes) -> bytes:
    middle = len(body) // 2
    return body[:middle] + bytes(b ^ 0xFF for b in body[middle:middle + 1000]) + body[middle + 1000:]


def test_a_place_serving_wrong_bytes_is_found_out_and_passed_over(mirrors, tmp_path):
    base, m = mirrors
    m['a'].body = _spoiled(BIG)  # same size, wrong bytes, and the fastest
    m['b'].rate = 512 * 1024
    got = fetcher.fetch(urls(base, 'a', 'b'), tmp_path / 'f.part', size=len(BIG), sha256=SHA)
    assert hashlib.sha256(got.read_bytes()).hexdigest() == SHA


def test_wrong_bytes_everywhere_end_in_a_clear_error_and_nothing_kept(mirrors, tmp_path):
    base, m = mirrors
    for mirror in m.values():
        mirror.body = _spoiled(BIG)
    with pytest.raises(fetcher.Wrong, match='does not match'):
        fetcher.fetch(urls(base, 'a', 'b'), tmp_path / 'f.part', size=len(BIG), sha256=SHA)
    assert list(tmp_path.iterdir()) == []


def test_a_missing_file_on_one_mirror_is_fetched_from_another(mirrors, tmp_path):
    base, m = mirrors
    m['a'].refuse = 404
    got = fetcher.fetch(urls(base, 'a', 'b'), tmp_path / 'f.part', size=len(BIG), sha256=SHA)
    assert got.read_bytes() == BIG


def test_a_kept_part_of_another_file_is_started_again(mirrors, tmp_path):
    base, m = mirrors
    partial = tmp_path / 'f.part'
    partial.write_bytes(b'\0' * len(BIG))
    (tmp_path / 'f.part.map').write_text(json.dumps(
        {'v': 1, 'size': len(BIG), 'sha256': 'f' * 64, 'tag': '', 'holes': [[10, len(BIG)]]}))
    got = fetcher.fetch(urls(base, 'a'), partial, size=len(BIG), sha256=SHA)
    assert got.read_bytes() == BIG


def test_a_damaged_kept_part_is_found_by_the_hash_and_fetched_again(mirrors, tmp_path):
    base, m = mirrors
    partial = tmp_path / 'f.part'
    partial.write_bytes(b'\0' * len(BIG))  # its record says it is all in: it is not
    (tmp_path / 'f.part.map').write_text(json.dumps(
        {'v': 1, 'size': len(BIG), 'sha256': SHA, 'tag': '', 'holes': []}))
    got = fetcher.fetch(urls(base, 'a'), partial, size=len(BIG), sha256=SHA)
    assert got.read_bytes() == BIG


# --- Through the updater, signed --------------------------------------------------------

SECRET = bytes(range(100, 132))  # a release key for these tests only
PUBLIC = signing.public_key(SECRET).hex()


@pytest.fixture
def released(mirrors, monkeypatch):
    """The three mirrors as a believed manifest names them, each file signed."""

    base, m = mirrors
    monkeypatch.setenv('DANNIFY_UPDATE_API', base)
    monkeypatch.setattr(updates, 'PUBLIC_KEY', PUBLIC)
    monkeypatch.setattr(updates, '_mirror_bases', [f'{base}/{n}/' for n in ('a', 'b', 'c')])
    sig = signing.sign(SECRET, signing.statement('app-android-apk-arm64', '9.1.0', SHA)).hex()
    for mirror in m.values():
        mirror.signature = sig.encode()
    original = _Handler._answer

    def answer(self, mirror, asked):
        if self.path.endswith('.dsig'):
            data = getattr(mirror, 'signature', b'')
            self.send_response(200)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        return original(self, mirror, asked)

    monkeypatch.setattr(_Handler, '_answer', answer)
    from dannify import osenv

    monkeypatch.setattr(osenv, 'PLATFORM', 'android')
    monkeypatch.setattr(osenv, 'IS_WINDOWS', False)
    return base, m


def _download(base, dest, **kw):
    name = 'android-Dannify-9.1.0-arm64.apk'
    return updates.download(f'{base}/a/{name}', dest, kw.pop('progress', None), '9.1.0',
                            f'{base}/a/{name}.dsig', 'app-android-apk-arm64', **kw)


def test_an_update_comes_down_from_the_fastest_mirror_and_is_signed(released, tmp_path):
    base, m = released
    m['a'].rate = 64 * 1024  # the website crawls today
    told = []
    got = _download(base, tmp_path, size=len(BIG), sha256=SHA, progress=lambda *a: told.append(a))
    assert got.read_bytes() == BIG and got.name == 'android-Dannify-9.1.0-arm64.apk'
    assert [p for p, *_ in told] == sorted(p for p, *_ in told) and told[-1][0] == 98.0
    assert sorted(p.name for p in tmp_path.iterdir()) == [got.name]


def test_a_mirror_with_a_bad_signature_copy_does_not_stop_the_update(released, tmp_path):
    base, m = released
    m['a'].signature = b'not a signature'
    got = _download(base, tmp_path, size=len(BIG), sha256=SHA)
    assert got.read_bytes() == BIG


def test_a_file_the_release_did_not_sign_is_never_handed_over(released, tmp_path):
    base, m = released
    other = random.Random(8).randbytes(len(BIG))
    for mirror in m.values():
        mirror.body = other  # the right size, the wrong file, everywhere
    with pytest.raises(RuntimeError):
        # No hash to go by (an older way of finding the update): the signature decides.
        _download(base, tmp_path, size=len(BIG))
    assert list(tmp_path.iterdir()) == []


def test_a_signature_that_cannot_be_fetched_keeps_the_finished_file(released, tmp_path, monkeypatch):
    base, m = released
    original = _Handler._answer

    def no_signature(self, mirror, asked):
        if self.path.endswith('.dsig'):
            self.send_response(503)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        return original(self, mirror, asked)

    monkeypatch.setattr(_Handler, '_answer', no_signature)
    with pytest.raises(OSError):
        _download(base, tmp_path, size=len(BIG), sha256=SHA)
    partial = tmp_path / 'android-Dannify-9.1.0-arm64.apk.part'
    assert partial.read_bytes() == BIG  # not thrown away for the network's sake

    # Next time, with the signature to be had: checked, and handed over
    # without fetching the file again.
    monkeypatch.setattr(_Handler, '_answer', original)
    for mirror in m.values():
        mirror.requests.clear()
    got = _download(base, tmp_path, size=len(BIG), sha256=SHA)
    assert got.read_bytes() == BIG
    assert all(not mirror.requests for mirror in m.values())


def test_prune_also_clears_the_record_of_a_partial_download(tmp_path):
    for name in ('android-Dannify-5.1.0-arm64.apk.part', 'android-Dannify-5.1.0-arm64.apk.part.map',
                 'android-Dannify-5.1.0-arm64.apk.part.map.new'):
        (tmp_path / name).write_bytes(b'x')
    (tmp_path / 'android-Dannify-5.3.0-arm64.apk.part.map').write_bytes(b'x')
    removed = updates.prune_downloads(tmp_path, '5.2.0')
    assert len(removed) == 3
    assert [p.name for p in tmp_path.iterdir()] == ['android-Dannify-5.3.0-arm64.apk.part.map']


# --- The Windows update, file by file out of the package archive ---------------------------

APP_OLD = {f'runtime/m{i}.pyd': random.Random(i).randbytes(150_000) for i in range(12)}
APP_NEW = {**APP_OLD, **{f'runtime/m{i}.pyd': random.Random(100 + i).randbytes(150_000) for i in (1, 2, 3, 8, 9)},
           'Dannify.exe': random.Random(55).randbytes(900_000)}


def _package(files: dict[str, bytes]) -> tuple[bytes, dict]:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as zf:
        for rel, data in files.items():
            zf.writestr(rel, data)
    listing = {'version': '9.1.0',
               'files': {rel: {'size': len(d), 'sha256': hashlib.sha256(d).hexdigest()} for rel, d in files.items()}}
    return buf.getvalue(), listing


@pytest.fixture
def windows(mirrors, tmp_path, monkeypatch):
    base, m = mirrors
    archive, listing = _package(APP_NEW)
    listing_text = json.dumps(listing).encode()
    for mirror in m.values():
        mirror.body = archive
    original = _Handler._answer

    def answer(self, mirror, asked):
        if self.path.endswith('.json'):
            self.send_response(200)
            self.send_header('Content-Length', str(len(listing_text)))
            self.end_headers()
            self.wfile.write(listing_text)
            return
        return original(self, mirror, asked)

    monkeypatch.setattr(_Handler, '_answer', answer)
    monkeypatch.setenv('DANNIFY_UPDATE_API', base)
    monkeypatch.setattr(updates, '_mirror_bases', [f'{base}/{n}/' for n in ('a', 'b', 'c')])
    monkeypatch.setattr(fetcher, 'RACE_MIN', 64 * 1024)
    root = tmp_path / 'Dannify'
    app = root / 'app'
    for rel, data in APP_OLD.items():
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_bytes(data)
    monkeypatch.setattr(layout, 'app_dir', lambda: app)
    monkeypatch.setattr(layout, 'root', lambda: root)
    info = {
        'version': '9.1.0', 'notes': '',
        'package_manifest_url': f'{base}/a/package-9.1.0.json',
        'package_url': f'{base}/a/package-9.1.0.zip',
        'package_size': len(archive), 'package_sha256': hashlib.sha256(archive).hexdigest(),
    }
    return base, m, root, info, archive


def _staged_files(root):
    staged = root / 'app-next'
    return {p.relative_to(staged).as_posix(): p.read_bytes() for p in staged.rglob('*')
            if p.is_file() and p.name != layout.READY}


def test_a_windows_update_fetches_its_files_side_by_side_from_the_fastest_mirror(windows):
    base, m, root, info, _ = windows
    m['a'].rate = 64 * 1024
    updates.stage(info)
    assert _staged_files(root) == APP_NEW
    assert not (root / updates.PARTS).exists()
    assert len(m['b'].requests) + len(m['c'].requests) > len(m['a'].requests)


def test_a_windows_update_carries_on_from_another_mirror_after_a_cut(windows, monkeypatch):
    base, m, root, info, _ = windows
    monkeypatch.setattr(fetcher, 'RACE_MIN', 10**12)  # a first, as named
    m['a'].cut_after = 100_000
    m['b'].stall_after = 50_000
    updates.stage(info)
    assert _staged_files(root) == APP_NEW


def test_a_windows_update_finds_a_mirror_with_wrong_bytes_and_fetches_them_again(windows):
    base, m, root, info, archive = windows
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        at = zf.getinfo('Dannify.exe').header_offset + 100  # inside a file the update wants
    m['a'].body = archive[:at] + bytes(b ^ 0xFF for b in archive[at:at + 500]) + archive[at + 500:]
    m['b'].rate = m['c'].rate = 512 * 1024  # so a is the one that wins
    updates.stage(info)
    assert _staged_files(root) == APP_NEW


def test_a_windows_update_that_stopped_does_not_fetch_again_what_it_had(windows, monkeypatch):
    base, m, root, info, _ = windows
    real = delta._range
    calls = {'n': 0}

    def dies_after_two(*args, **kw):
        calls['n'] += 1
        if calls['n'] > 2:
            raise OSError('the line is gone')
        return real(*args, **kw)

    monkeypatch.setattr(delta, '_range', dies_after_two)
    monkeypatch.setattr(delta, 'CONNECTIONS', 1)
    with pytest.raises(OSError):
        updates.stage(info)
    kept = [p for p in (root / updates.PARTS).rglob('*') if p.is_file() and not p.name.startswith('.')]
    assert kept  # what was fetched and checked stays for next time
    assert not (root / 'app-next').exists()

    monkeypatch.setattr(delta, '_range', real)
    for mirror in m.values():
        mirror.requests.clear()
    asked = []
    original_fetch = delta.fetch
    monkeypatch.setattr(delta, 'fetch', lambda url, names, *a, **k: asked.extend(names) or original_fetch(url, names, *a, **k))
    updates.stage(info)
    assert _staged_files(root) == APP_NEW
    assert not set(asked) & {p.relative_to(root / updates.PARTS).as_posix() for p in kept}


def test_a_windows_mirror_of_another_size_is_not_used(windows):
    base, m, root, info, archive = windows
    m['a'].body = archive + b'junk at the end'
    updates.stage(info)
    assert _staged_files(root) == APP_NEW
    assert m['a'].requests in ([], [f'bytes=0-{128 * 1024 - 1}'])  # asked in the race at most
