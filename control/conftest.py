"""What the control site's tests share: throwaway keys (never a real one),
a clock that moves when told, GitHub and the live host answered from
memory, a publisher that keeps what it is given, and a state repository in
memory. No network, no push.

    python -m pytest control
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from functools import lru_cache
from typing import Any, Optional

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from starlette.testclient import TestClient

from control import config, livefile, security
from control.publisher import Remote
from control.sources import Sources
from control.statestore import MemoryBackend, StateStore
from control.web import COOKIE, create_app

# Throwaway keys, made from fixed words so a failure can be repeated.
CONTROL_SEED = hashlib.sha256(b'dannify control tests: control key').digest()
RELEASE_SEED = hashlib.sha256(b'dannify control tests: release key').digest()
STATE_KEY = hashlib.sha256(b'dannify control tests: state key').digest()
CONTROL_PUBLIC = livefile.public_hex(CONTROL_SEED)
RELEASE_PUBLIC = livefile.public_hex(RELEASE_SEED)
# RFC 6238's own test secret.
TOTP_SECRET = b'12345678901234567890'
USER = 'owner-test'
PASSWORD = 'correct horse battery staple'
PHRASE = 'blue kettle on a quiet tuesday'
REPO = 'Riskraptor/Dannify'
SITE = 'https://testserver'
START = 1_800_000_000.0
RAW = 'https://raw.githubusercontent.com/Riskraptor/Dannify'
LIVE = 'https://dannify-live.onrender.com'
HOOK = 'https://api.render.com/deploy/srv-test123?key=abcDEF123'


@lru_cache(maxsize=None)
def hashes() -> tuple[str, str]:
    return security.hash_secret(PASSWORD), security.hash_secret(PHRASE, phrase=True)


@lru_cache(maxsize=None)
def deploy_key(words: bytes = b'dannify control tests: deploy key') -> str:
    key = Ed25519PrivateKey.from_private_bytes(hashlib.sha256(words).digest())
    return key.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()).decode('ascii')


def environment(**changes: str) -> dict[str, str]:
    pass_hash, phrase_hash = hashes()
    env = {
        'OWNER_USER': USER,
        'OWNER_PASS_HASH': pass_hash,
        'OWNER_PHRASE_HASH': phrase_hash,
        'OWNER_TOTP_SECRET': base64.b32encode(TOTP_SECRET).decode('ascii'),
        'CONTROL_SIGNING_KEY': CONTROL_SEED.hex(),
        'DEPLOY_KEY': deploy_key(),
        'ROOMS_STATS_TOKEN': 'test-stats-token-' + 'x' * 32,
        'SITE_URL': SITE,
    }
    env.update(changes)
    return {k: v for k, v in env.items() if v is not None}


def settings(**changes: str) -> config.Settings:
    return config.from_env(environment(**changes))


def sign_main(data: dict[str, Any]) -> tuple[bytes, str]:
    """A release-key file, signed with the throwaway release key."""

    raw = (json.dumps(data, indent=2) + '\n').encode('utf-8')
    message = livefile.statement(livefile.MAIN_KIND, str(data['version']), hashlib.sha256(raw).hexdigest())
    return raw, Ed25519PrivateKey.from_private_bytes(RELEASE_SEED).sign(message).hex() + '\n'


def sign_control(data: dict[str, Any]) -> tuple[bytes, str]:
    raw = (json.dumps(data, indent=2) + '\n').encode('utf-8')
    return raw, livefile.sign(CONTROL_SEED, raw, data['version'])


class Clock:
    def __init__(self, now: float = START) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeWeb:
    """GitHub's raw files, its releases API, the live host and the rooms
    relay, from memory. Addresses are matched without their query (the live
    host's are asked with ?t= to pass its cache)."""

    def __init__(self) -> None:
        self.answers: dict[str, tuple[int, bytes]] = {}
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.posts: list[str] = []
        self.post_status = 200
        # Called on every deploy hook: what the live host does then.
        self.on_post = None
        # Pushes to the hub, and what the hub answers.
        self.pushes: list[tuple[str, str, str, int]] = []
        self.push_answer: tuple[str, int, str] = ('sent', 3, '')

    def put(self, branch: str, raw: bytes, signature: str) -> None:
        self.answers[f'{RAW}/{branch}/config/live.json'] = (200, raw)
        self.answers[f'{RAW}/{branch}/config/live.json.dsig'] = (200, signature.encode('ascii'))

    def put_live(self, path: str, raw: bytes, signature: str) -> None:
        self.answers[f'{LIVE}/{path}'] = (200, raw)
        self.answers[f'{LIVE}/{path}.dsig'] = (200, signature.encode('ascii'))

    def versions(self, **found: int) -> None:
        self.answers[f'{LIVE}/v.json'] = (200, json.dumps(found).encode())

    def __call__(self, url: str, headers: Optional[dict[str, str]] = None, timeout: float = 12.0) -> tuple[int, bytes]:
        self.calls.append((url, dict(headers or {})))
        if url in self.answers:
            return self.answers[url]
        return self.answers.get(url.split('?', 1)[0], (404, b''))

    def push(self, ws_url: str, token: str, kind: str, version: int, raw: bytes, sig: str) -> tuple[str, int, str]:
        self.pushes.append((ws_url, token, kind, version))
        return self.push_answer

    def send(self, url: str, timeout: float = 15.0) -> int:
        self.posts.append(url)
        if self.on_post:
            self.on_post()
        return self.post_status


class FakeRender:
    """Render's REST API, from memory: services and their last deploys, and
    what was asked of it. Never the real one."""

    KEY = 'rnd_testRenderKey0123456789abcdef'

    def __init__(self) -> None:
        self.services = [
            {'id': 'srv-control0001', 'name': 'dannify-control', 'type': 'web_service', 'suspended': 'not_suspended',
             'dashboardUrl': 'https://dashboard.render.com/web/srv-control0001',
             'serviceDetails': {'region': 'frankfurt', 'plan': 'free', 'url': 'https://testserver'}},
            {'id': 'srv-relay00001', 'name': 'dannify-relay', 'type': 'web_service', 'suspended': 'not_suspended',
             'serviceDetails': {'region': 'frankfurt', 'plan': 'free', 'url': 'https://dannify-relay.onrender.com'}},
            {'id': 'srv-live000001', 'name': 'dannify-live', 'type': 'static_site', 'suspended': 'not_suspended',
             'serviceDetails': {'url': 'https://dannify-live.onrender.com'}},
            {'id': 'srv-store00001', 'name': 'Danstore', 'type': 'web_service', 'suspended': 'suspended',
             'serviceDetails': {'region': 'oregon', 'plan': 'starter', 'url': 'https://danstore.onrender.com'}},
        ]
        self.deploys = {
            'srv-control0001': {'id': 'dep-1', 'status': 'live', 'finishedAt': '2027-01-15T07:00:00Z', 'trigger': 'new_commit',
                                'commit': {'id': 'abc', 'message': 'Control v3\n\nmore'}},
            'srv-relay00001': {'id': 'dep-2', 'status': 'build_failed', 'createdAt': '2027-01-15T06:00:00.123456Z'},
        }
        self.calls: list[tuple[str, str, Optional[dict]]] = []
        self.keys: set[str] = set()
        self.status: Optional[int] = None

    def __call__(self, method: str, url: str, key: str, body: Optional[dict] = None, timeout: float = 15.0) -> tuple[int, bytes]:
        from control import render

        assert url.startswith(render.API + '/'), url
        self.calls.append((method, url, body))
        self.keys.add(key)
        if self.status is not None:
            return self.status, b'{"message": "no"}'
        path = url[len(render.API):].split('?')[0]
        if method == 'GET' and path == '/services':
            return 200, json.dumps([{'service': s, 'cursor': 'c'} for s in self.services]).encode()
        found = re.fullmatch(r'/services/([a-z0-9-]+)/(deploys|suspend|resume)', path)
        service = next((s for s in self.services if found and s['id'] == found[1]), None)
        if service is None:
            return 404, b'{"message": "not found"}'
        if method == 'GET' and found[2] == 'deploys':
            deploy = self.deploys.get(service['id'])
            return 200, json.dumps([{'deploy': deploy, 'cursor': 'c'}] if deploy else []).encode()
        if method == 'POST' and found[2] == 'suspend':
            service['suspended'] = 'suspended'
            return 202, b''
        if method == 'POST' and found[2] == 'resume':
            service['suspended'] = 'not_suspended'
            return 202, b''
        if method == 'POST' and found[2] == 'deploys':
            self.deploys[service['id']] = {'id': 'dep-new', 'status': 'created', 'createdAt': '2027-01-15T08:00:00Z'}
            return 201, json.dumps(self.deploys[service['id']]).encode()
        return 405, b''

    def acted(self) -> list[tuple[str, str]]:
        return [(m, u) for m, u, _ in self.calls if m == 'POST']


def rich_stats(online: int = 6, applied: Optional[dict[str, int]] = None, **extra: Any) -> bytes:
    """What a hub from 5.0 answers to /stats."""

    data = {'rooms': 2, 'people': 5, 'away': 1,
            'apps': {'online': online, 'platforms': {'android': 4, 'windows': 2}, 'versions': {'5.0.0': 5, '5.0.1': 1}},
            'applied': {'control': applied or {}}, 'latest': {'control': 1}}
    data.update(extra)
    return json.dumps(data).encode()


class FakePublisher:
    """Keeps what would have been pushed; the repository is self.remote."""

    def __init__(self, remote: Remote) -> None:
        self.remote = remote
        self.published: list[tuple[dict[str, bytes], str]] = []

    def publish(self, build) -> str:
        files, message = build(self.remote)
        self.published.append((files, message))
        self.remote.control_raw = files[livefile.PATH]
        self.remote.control_sig = files[livefile.SIGNATURE_PATH].decode('ascii')
        self.remote.control_exists = True
        return hashlib.sha1(files[livefile.PATH]).hexdigest()

    def history(self, limit: int = 20) -> list[dict[str, Any]]:
        return [{'commit': hashlib.sha1(files[livefile.PATH]).hexdigest(), 'time': int(START), 'subject': m.splitlines()[0],
                 'raw': files[livefile.PATH], 'sig': files[livefile.SIGNATURE_PATH].decode('ascii')}
                for files, m in reversed(self.published)][:limit]


class Owner:
    """One site, with its clock, its fake GitHub and live host, its fake
    publisher, and (with state=True) a state repository in memory."""

    def __init__(self, main: Optional[dict[str, Any]] = None, control: Optional[dict[str, Any]] = None, *,
                 live_main: Optional[dict[str, Any]] = None, live_control: Optional[dict[str, Any]] = None,
                 state: bool = False, backend: Optional[MemoryBackend] = None, render: Optional[FakeRender] = None,
                 **env: str) -> None:
        self.clock = Clock()
        self.web = FakeWeb()
        main_raw, main_sig = sign_main(main or {'version': 1})
        self.web.put('main', main_raw, main_sig)
        ctl_raw, ctl_sig = sign_control(control) if control else (b'', '')
        if control:
            self.web.put('control', ctl_raw, ctl_sig)
        if live_main:
            self.web.put_live('live.json', *sign_main(live_main))
        if live_control:
            self.web.put_live('control/live.json', *sign_control(live_control))
        self.web.answers['https://api.github.com/repos/Riskraptor/Dannify/releases?per_page=20'] = (200, json.dumps([
            {'tag_name': 'v4.16.0', 'name': '4.16.0', 'draft': False, 'prerelease': False, 'published_at': '2026-10-25T10:00:00Z',
             'assets': [{'name': 'Dannify-Setup-4.16.0.exe', 'download_count': 120, 'size': 1},
                        {'name': 'Dannify-4.16.0.apk', 'download_count': 80, 'size': 1}]},
        ]).encode())
        self.web.answers['https://dannify-relay.onrender.com/stats'] = (200, b'{"rooms": 2, "people": 5, "away": 1}')
        self.publisher = FakePublisher(Remote(main_raw, main_sig, ctl_raw, ctl_sig, bool(control)))
        self.settings = settings(**env)
        self.sources = Sources(self.settings, self.clock, get=self.web, send=self.web.send, push=self.web.push)
        self.backend = backend or (MemoryBackend() if state else None)
        self.store = StateStore(STATE_KEY, self.backend, self.clock) if self.backend is not None else None
        self.slept: list[float] = []
        self.render = render
        client = None
        if render is not None:
            from control.render import Render

            client = Render(self.settings.render_key or FakeRender.KEY, self.clock, send=render)
        self.app = create_app(self.settings, clock=self.clock, sources=self.sources, publisher=self.publisher,
                              store=self.store, background=False, sleep=self.sleep, render=client)
        self.site = self.app.site
        self.client = self.new_client()

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.clock.advance(seconds)

    def new_client(self, **headers: str) -> TestClient:
        base = {'origin': SITE, 'sec-fetch-site': 'same-origin'}
        base.update(headers)
        return TestClient(self.app, base_url=SITE, headers=base, follow_redirects=False)

    def code(self, secret: bytes = TOTP_SECRET) -> str:
        return security.totp(secret, int(self.clock() // 30))

    def next_code(self, secret: bytes = TOTP_SECRET) -> str:
        """A code from a time step not used yet."""

        self.clock.advance(30)
        return self.code(secret)

    @staticmethod
    def csrf(page: str) -> str:
        found = re.search(r'name="csrf" value="([^"]+)"', page)
        assert found, 'no CSRF token on the page'
        return found.group(1)

    def cookie(self, client: Optional[TestClient] = None) -> Optional[str]:
        return (client or self.client).cookies.get(COOKIE)

    def first_step(self, client: Optional[TestClient] = None, *, user: str = USER, password: str = PASSWORD,
                   phrase: str = PHRASE, address: str = '203.0.113.7'):
        client = client or self.client
        page = client.get('/signin', headers={'x-forwarded-for': address})
        if 'name="csrf"' not in page.text:
            return page  # signing in is closed: no form to fill
        return client.post('/signin', data={'csrf': self.csrf(page.text), 'username': user, 'password': password,
                                            'phrase': phrase}, headers={'x-forwarded-for': address})

    def sign_in(self, client: Optional[TestClient] = None, address: str = '203.0.113.7', *, user: str = USER,
                password: str = PASSWORD, phrase: str = PHRASE, secret: bytes = TOTP_SECRET) -> None:
        client = client or self.client
        done = self.first_step(client, address=address, user=user, password=password, phrase=phrase)
        assert done.status_code == 303 and done.headers['location'] == '/signin/code', done.text
        page = client.get('/signin/code')
        done = client.post('/signin/code', data={'csrf': self.csrf(page.text), 'code': self.next_code(secret)},
                           headers={'x-forwarded-for': address})
        assert done.status_code == 303 and done.headers['location'] == '/', done.text

    def post(self, path: str, page: str = '/', client: Optional[TestClient] = None, **fields: Any):
        """Fill a form on *page* (for its CSRF token) and send it to *path*."""

        client = client or self.client
        form = client.get(page)
        return client.post(path, data={'csrf': self.csrf(form.text), **fields})


@pytest.fixture(autouse=True)
def throwaway_keys(monkeypatch):
    """Copies' keys, as far as these tests know, are the throwaway ones."""

    monkeypatch.setattr(livefile, 'RELEASE_PUBLIC_KEY', RELEASE_PUBLIC)
    monkeypatch.setattr(livefile, 'BUILT_IN_CONTROL_KEYS', (CONTROL_PUBLIC,))
