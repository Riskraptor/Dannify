"""The site: its pages, and what every request goes through.

* Every answer carries strict security headers (Guard), whatever made it.
* Signing in is two steps, each ending with a new session id: username,
  password and security phrase; then a one-time code (or a recovery code).
* Every POST must come from this site's own page (Origin, or the browser's
  Sec-Fetch-Site) and carry the session's CSRF token.
* Every change is shown first, exactly as it will be signed, and goes out
  only with a new one-time code; every account change needs one too.
* The feeds are the only things served without signing in, besides the
  sign-in pages: the newest signed control file (/feed/control/...) and the
  signed approved lyrics (/feed/lyrics.json), for the live host's build.
  The hub posts lyrics people send to /api/lyrics, with the shared token.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import parse_qs

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from . import changes, describe, livefile, lyrics, pages, qr, security, timefmt, ui
from .account import Account, AccountError
from .config import Settings
from .delivery import Delivery
from .publisher import Changed, GitPublisher, PublishError, Remote
from .render import ACTIONS as SERVICE_ACTIONS
from .render import SERVICE_ID, Render, RenderError, Service
from .security import OWNER, PASSWORD, VISITOR, Limiter, RateLimit, Session
from .sources import FetchError, Snapshot, Sources, _version_of, confirmed
from .statestore import GitBackend, StateStore
from .words import template as find_template

log = logging.getLogger('control')

COOKIE = '__Host-dn'
PREFS = '__Host-dn-prefs'
# Six languages of words twice over (a pause and its welcome), percent-encoded.
MAX_BODY = 96 * 1024
PROPOSAL_FOR = 10 * 60
MAX_PROPOSALS = 5
# Wrong codes one session may type before it is ended.
CODE_TRIES = 3
HISTORY_FOR = 120
PENDING_TOTP_FOR = 15 * 60
STATIC = Path(__file__).with_name('static')
STATIC_TYPES = {
    'style.css': 'text/css; charset=utf-8', 'app.js': 'text/javascript; charset=utf-8', 'icon.svg': 'image/svg+xml',
}

WRONG = 'That did not match. Check all three and try again.'
WRONG_CODE = 'That code was not accepted. Each code works once: if you just used this one, wait for the next.'

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
    "connect-src 'self'; manifest-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types dn"
)
HEADERS = {
    'Content-Security-Policy': CSP,
    'Strict-Transport-Security': 'max-age=63072000; includeSubDomains',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Permissions-Policy': (
        'accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), '
        'payment=(), usb=(), browsing-topics=()'
    ),
    'X-Content-Type-Options': 'nosniff',
    'Cache-Control': 'no-store',
    'Pragma': 'no-cache',
    'Cross-Origin-Opener-Policy': 'same-origin',
    'Cross-Origin-Resource-Policy': 'same-origin',
    'X-Robots-Tag': 'noindex, nofollow, noarchive',
}
_PID = re.compile(r'^[A-Za-z0-9_-]{16,32}$')
_PLAN_ID = re.compile(r'^[0-9a-f]{12}$')
_HANDLE = re.compile(r'^[0-9a-f]{12}$')
# The owner's display choices: time zone, motion, and (since the redesign)
# light or dark; a cookie from before it has no theme and still counts.
_PREFS = re.compile(r'^tz:([A-Za-z0-9_/+-]{1,64})\|m:(auto|full|reduce)(?:\|t:(auto|light|dark))?$')
# The lines of what changed, kept for the result page of the last few publishes.
DONE_KEPT = 5
# What a plan keeps of its form.
_PLAN_FIELDS = re.compile(r'^(text|welcome|notes|link_text)_[a-z]{2}$|'
                          r'^(platforms|from|to|end|for|for_n|for_unit|end_at|id|part|_form|welcome|welcome_days|share|share_n|devices|link)$')
# What a plan keeps of each value: most are short; a list of devices is not.
_PLAN_LONG = {'devices': 8000}
_LYRICS_ID = re.compile(r'^[0-9a-f]{12}\Z')


class Refused(Exception):
    """A POST that did not come from this site's own page, or had no good
    CSRF token. Answered 403; nothing in it is used."""


class TooLarge(Exception):
    pass


class SignedOut(Exception):
    """Too many wrong codes in one session: it is ended."""


class Guard:
    """Outermost: every answer gets the security headers (errors too), and
    with SITE_URL set, only requests for that host are served."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.host = settings.site_host

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        static = str(scope.get('path') or '').startswith('/static/')

        async def send_with_headers(message: dict) -> None:
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                cached = static and 'immutable' in headers.get('cache-control', '')
                for name, value in HEADERS.items():
                    if cached and name in ('Cache-Control', 'Pragma'):
                        continue
                    headers[name] = value
                if 'server' in headers:
                    del headers['server']
            await send(message)

        if self.host and scope.get('path') != '/healthz':
            host = ''
            for name, value in scope.get('headers') or []:
                if name == b'host':
                    host = value.decode('latin-1').lower()
            if host != self.host:
                await PlainTextResponse('Unknown host.\n', status_code=421)(scope, receive, send_with_headers)
                return
        await self.app(scope, receive, send_with_headers)


@dataclass
class Proposal:
    kind: str
    message: str
    raw: bytes
    signature: str
    version: int
    signed_at: int
    basis_main: int
    basis_control: int
    changed: list[str]
    kept: list[str]
    gone: list[str]
    warnings: list[str]
    created: float
    state: dict[str, Any] = field(default_factory=dict)
    plan_id: str = ''

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.raw).hexdigest()


def first(fields: dict[str, list[str]], name: str, limit: int = 1024) -> str:
    return str((fields.get(name) or [''])[0])[:limit]


Handler = Callable[..., Awaitable[Response]]
MISSING = object()


class Site:
    def __init__(
        self, settings: Settings, *, clock: Callable[[], float] = time.time,
        sources: Optional[Sources] = None, publisher: Any = None, store: Optional[StateStore] = None,
        background: bool = True, sleep: Callable[[float], None] = time.sleep, render: Optional[Render] = None,
    ) -> None:
        self.settings = settings
        self.clock = clock
        self.background = background
        self.sessions = security.Sessions(clock)
        self.limiter = Limiter(clock)
        self.feed_limit = RateLimit(clock, 60, 60)
        self.page_limit = RateLimit(clock, 120, 60)
        self.sources = sources or Sources(settings, clock)
        if publisher is not None:
            self.publisher = publisher
        elif settings.public_mirror and settings.deploy_key:
            self.publisher = GitPublisher(settings)
        else:
            self.publisher = None
        if store is None and settings.state_configured:
            backend = GitBackend(settings.state_deploy_key, settings.state_repo, settings.state_branch,
                                 commit_name=settings.commit_name, commit_email=settings.commit_email)
            store = StateStore(settings.state_key, backend, clock)
        self.account = Account(settings, store, clock)
        self.lyrics = lyrics.LyricsBox(self.account, clock)
        self._lyrics_timer: Optional[threading.Timer] = None
        self._lyrics_timer_lock = threading.Lock()
        # The signed lyrics feed, made once per version.
        self._lyrics_feed: Optional[tuple[int, bytes, str]] = None
        # Lyrics the hub posts: per address, and for everyone.
        self.api_limit = RateLimit(clock, 30, 60)
        self.api_all = RateLimit(clock, 120, 60)
        self.render = render if render is not None else (Render(settings.render_key, clock) if settings.render_key else None)
        self.delivery = Delivery(settings, self.sources, self.publisher, clock, sleep=sleep, inline=not background)
        self.public_key = livefile.public_hex(settings.signing_key)
        self.static: dict[str, bytes] = {}
        for name in STATIC_TYPES:
            data = (STATIC / name).read_bytes()
            self.static[name] = data
            ui.ASSETS[name] = (hashlib.sha256(data).hexdigest()[:12],
                               'sha384-' + base64.b64encode(hashlib.sha384(data).digest()).decode('ascii'))
        self._history: Optional[tuple[float, list[dict[str, Any]]]] = None
        self._publishing = asyncio.Lock()
        self._start_lock = asyncio.Lock()
        self._learn_try = -1e9
        # scrypt takes 32 MiB and a moment: two at a time at most.
        self._scrypt = asyncio.Semaphore(2)
        self._flush_lock = threading.Lock()
        self._flush_pending = False

    # --- Work done beside the request -----------------------------------------

    def later(self, job: Callable[[], Any]) -> None:
        if not self.background:
            job()
            return
        threading.Thread(target=job, daemon=True).start()

    def flush_soon(self) -> None:
        """Save the activity a few seconds from now (sign-ins come in bursts)."""

        if not self.background:
            self.account.flush_activity()
            return
        with self._flush_lock:
            if self._flush_pending:
                return
            self._flush_pending = True

        def run() -> None:
            time.sleep(3)
            with self._flush_lock:
                self._flush_pending = False
            if not self.account.flush_activity():
                threading.Timer(60, self.flush_soon).start()

        threading.Thread(target=run, daemon=True).start()

    def lyrics_soon(self) -> None:
        """Save the lyrics in memory when their batch is due (at most every
        ten minutes). Without background work (tests), only when due now."""

        if not self.background:
            if self.lyrics.due():
                self.lyrics.flush()
            return
        with self._lyrics_timer_lock:
            when = self.lyrics.due_at()
            if self._lyrics_timer is not None or when is None:
                return

            def run() -> None:
                with self._lyrics_timer_lock:
                    self._lyrics_timer = None
                if not self.lyrics.flush():
                    retry = threading.Timer(60, self.lyrics_soon)
                    retry.daemon = True
                    retry.start()

            timer = threading.Timer(max(0.0, when - self.clock()), run)
            timer.daemon = True
            self._lyrics_timer = timer
            timer.start()

    async def ensure_started(self, account: bool = True) -> None:
        """Read the owner's state, and learn the newest control file this
        site signed: before the first sign-in, publish or feed (which does
        not wait for the state repository)."""

        if (not (account and (self.account.due_for_load() or self.lyrics.due_for_load()))
                and (self.delivery.learned or self.clock() - self._learn_try < 15)):
            return
        async with self._start_lock:
            if account and self.account.due_for_load():
                if await asyncio.to_thread(self.state_repo_is_public):
                    self.account.refuse(f'{self.settings.state_repo} is public on GitHub: make it private')
                else:
                    await asyncio.to_thread(self.account.load)
            if account and self.lyrics.due_for_load():
                await asyncio.to_thread(self.lyrics.load)
            if not self.delivery.learned and self.clock() - self._learn_try >= 15:
                self._learn_try = self.clock()
                await asyncio.to_thread(self.delivery.learn, self.history_extra())

    def state_repo_is_public(self) -> bool:
        """Whether GitHub shows the state repository to anyone (it must be
        private). Not reached: taken as private (its files are sealed anyway)."""

        url = f'https://api.github.com/repos/{self.settings.state_repo}'
        try:
            status, body = self.sources.get(url, {'Accept': 'application/vnd.github+json'}, timeout=8)
        except FetchError:
            return False
        if status != 200:
            return False
        try:
            return json.loads(body.decode('utf-8')).get('private') is False
        except (ValueError, UnicodeDecodeError, AttributeError):
            return False

    def history_extra(self) -> list[tuple[bytes, str]]:
        out = []
        for entry in self.account.history[:3]:
            try:
                out.append((base64.b64decode(entry.get('raw') or ''), str(entry.get('sig') or '')))
            except (ValueError, TypeError):
                continue
        return out

    # --- Who is asking --------------------------------------------------------

    def address(self, request: Request) -> str:
        """The client's address: past the proxies in front, in
        X-Forwarded-For (security.client_address), else the connection's.
        FORWARDED_HOPS=0 reads no header. Only for counting tries and for
        the records."""

        peer = request.client.host if request.client else 'unknown'
        if not self.settings.forwarded_hops:
            return peer
        return security.client_address(request.headers.get('x-forwarded-for', ''), peer)

    @staticmethod
    def browser(request: Request) -> str:
        return security.browser_name(request.headers.get('user-agent', ''))

    def session(self, request: Request) -> tuple[Optional[str], Optional[Session]]:
        token = request.cookies.get(COOKIE)
        return token, self.sessions.get(token)

    def prefs(self, request: Request) -> dict[str, str]:
        found = _PREFS.match(request.cookies.get(PREFS, '') or '')
        tz = found[1] if found and timefmt.valid_zone(found[1]) else self.settings.display_tz
        return {'tz': tz, 'm': found[2] if found else 'auto', 't': (found[3] if found else None) or 'auto'}

    def origins(self, request: Request) -> set[str]:
        if self.settings.site_origin:
            return {self.settings.site_origin}
        host = request.headers.get('host', '').lower()
        if not host:
            return set()
        out = {f'https://{host}'}
        if host.split(':')[0] in ('localhost', '127.0.0.1') or host.startswith('[::1]'):
            out.add(f'http://{host}')
        return out

    def same_origin(self, request: Request) -> bool:
        """Whether a POST came from this site's own page. A browser sends
        Origin with a form post; with Referrer-Policy no-referrer it sends
        "Origin: null" instead, and then its Sec-Fetch-Site (which no page
        can set) has to say same-origin."""

        fetch_site = request.headers.get('sec-fetch-site')
        if fetch_site is not None and fetch_site != 'same-origin':
            return False
        origin = request.headers.get('origin')
        if origin and origin != 'null':
            return origin.lower() in self.origins(request)
        return fetch_site == 'same-origin'

    async def form(self, request: Request, session: Optional[Session]) -> dict[str, list[str]]:
        if not self.same_origin(request):
            raise Refused('origin')
        kind = request.headers.get('content-type', '').split(';')[0].strip().lower()
        if kind != 'application/x-www-form-urlencoded':
            raise Refused('content type')
        body = b''
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY:
                raise TooLarge()
        try:
            fields = parse_qs(body.decode('utf-8'), keep_blank_values=True, max_num_fields=200)
        except (UnicodeDecodeError, ValueError):
            raise Refused('form') from None
        token = first(fields, 'csrf', 200).encode('utf-8')
        if session is None or not token or not secrets.compare_digest(token, session.csrf.encode('ascii')):
            raise Refused('csrf')
        return fields

    # --- Answers --------------------------------------------------------------

    @staticmethod
    def _cookie(response: Response, token: Optional[str], clear: bool) -> Response:
        if token:
            response.set_cookie(COOKIE, token, path='/', secure=True, httponly=True, samesite='strict')
        elif clear:
            response.set_cookie(COOKIE, '', max_age=0, path='/', secure=True, httponly=True, samesite='strict')
        return response

    def html(self, body: str, status: int = 200, token: Optional[str] = None, clear: bool = False) -> Response:
        return self._cookie(HTMLResponse(body, status_code=status), token, clear)

    def redirect(self, url: str, token: Optional[str] = None, clear: bool = False) -> Response:
        return self._cookie(RedirectResponse(url, status_code=303), token, clear)

    @staticmethod
    def toast(session: Session, kind: str, text: str) -> None:
        session.data.setdefault('toasts', []).append((kind, text))

    def closed(self, lock: Optional[tuple[str, float]]) -> str:
        if not lock:
            return ''
        until = time.strftime('%H:%M UTC', time.gmtime(lock[1]))
        if lock[0] == 'everyone':
            return f'Signing in is closed for now, after too many wrong tries. Try again after {until}.'
        return f'Too many wrong tries from here. Try again after {until}.'

    def fresh_signin(self, token: Optional[str], status: int, error: str = '', closed: str = '') -> Response:
        new_token, visitor = self.sessions.rotate(token, VISITOR)
        return self.html(pages.signin(visitor.csrf, error=error, closed=closed), status=status, token=new_token)

    def too_many(self) -> Response:
        response = self.html(pages.message_page('Slow down', 'Too many requests from here. Wait a minute.'), status=429)
        response.headers['Retry-After'] = '60'
        return response

    async def ctx(self, request: Request, session: Session, here: str = '',
                  snap: Optional[Snapshot] = None) -> tuple[ui.Ctx, Optional[Snapshot]]:
        prefs = self.prefs(request)
        now = self.clock()
        if snap is None:
            snap = await self.sources.snapshot()
        state, _ = livefile.in_force(snap.fields, now) if snap else ({}, [])
        pause = state.get('pause')
        status, until = 'running', None
        if isinstance(pause, dict):
            if describe.waiting(pause, now):
                status, until = 'scheduled', pause['from']
            else:
                status = 'paused'
                until = pause.get('until') if isinstance(pause.get('until'), (int, float)) else None
        ends = min(session.seen + security.Sessions.IDLE, session.created + security.Sessions.LONGEST)
        ctx = ui.Ctx(
            csrf=session.csrf, now=now, tz=prefs['tz'], here=here, toasts=session.data.pop('toasts', []),
            status=status, status_until=until, user=self.account.creds.user, session_ends=ends, motion=prefs['m'],
            banner=self.delivery.why_not(), theme=prefs['t'], lyrics_waiting=len(self.lyrics.waiting()),
        )
        return ctx, snap

    # --- The feed: the newest signed control file, for the live host ---------

    async def feed(self, request: Request) -> Response:
        if not self.feed_limit.allow(self.address(request)):
            response = PlainTextResponse('Too many requests.\n', status_code=429)
            response.headers['Retry-After'] = '30'
            return response
        await self.ensure_started(account=False)
        signature = request.url.path.endswith(livefile.SIGNATURE_SUFFIX)
        found = self.delivery.feed_file(signature)
        if found is None:
            if not self.delivery.learned:
                response = PlainTextResponse('Not ready yet.\n', status_code=503)
                response.headers['Retry-After'] = '20'
                return response
            return PlainTextResponse('No control file yet.\n', status_code=404)
        body, media = found
        return Response(body, media_type=media)

    def lyrics_feed_file(self) -> Optional[tuple[bytes, str, int]]:
        """(bytes, signature, version) of the approved lyrics as the apps
        read them, signed with the control key under its own kind; None
        when nothing was ever approved. The same version is the same bytes
        (Ed25519 is deterministic, and signed_at is when it changed)."""

        version, changed, items = self.lyrics.published
        if not version:
            return None
        cached = self._lyrics_feed
        if cached is not None and cached[0] == version:
            return cached[1], cached[2], version
        raw = lyrics.render_feed(items, version, changed)
        signature = livefile.sign(self.settings.signing_key, raw, version, kind=livefile.LYRICS_KIND)
        self._lyrics_feed = (version, raw, signature)
        return raw, signature, version

    async def lyrics_feed(self, request: Request) -> Response:
        if not self.feed_limit.allow(self.address(request)):
            response = PlainTextResponse('Too many requests.\n', status_code=429)
            response.headers['Retry-After'] = '30'
            return response
        if self.account.store is None:
            return PlainTextResponse('No lyrics here: the state repository is not set up.\n', status_code=404)
        await self.ensure_started()
        if not self.lyrics.loaded:
            response = PlainTextResponse('Not ready yet.\n', status_code=503)
            response.headers['Retry-After'] = '20'
            return response
        found = await asyncio.to_thread(self.lyrics_feed_file)
        if found is None:
            return PlainTextResponse('No approved lyrics yet.\n', status_code=404)
        raw, signature, _ = found
        if request.url.path.endswith(livefile.SIGNATURE_SUFFIX):
            return Response(signature.encode('ascii'), media_type='text/plain; charset=utf-8')
        return Response(raw, media_type='application/json')

    # --- Signing in -----------------------------------------------------------

    async def signin_page(self, request: Request) -> Response:
        token, session = self.session(request)
        if session is not None and session.stage == OWNER:
            return self.redirect('/')
        if not self.page_limit.allow(self.address(request)):
            return self.too_many()
        await self.ensure_started()
        closed = self.closed(self.limiter.locked(self.address(request))) or self.account.sign_in_closed()
        return self.fresh_signin(token, 200, closed=closed)

    async def signin_post(self, request: Request) -> Response:
        token, session = self.session(request)
        address = self.address(request)
        browser = self.browser(request)
        if not self.page_limit.allow(address):
            return self.too_many()
        if session is None or session.stage != VISITOR:
            return self.fresh_signin(token, 400, error='That page had expired. Please try again.')
        fields = await self.form(request, session)
        lock = self.limiter.locked(address)
        if lock:
            log.warning('sign-in refused from %s: locked out (%s)', address, lock[0])
            self.account.record_signin(address, browser, 'refused: too many wrong tries')
            self.flush_soon()
            return self.fresh_signin(token, 429, closed=self.closed(lock))
        await self.ensure_started()
        closed = self.account.sign_in_closed()
        if closed:
            log.warning('sign-in refused from %s: %s', address, 'site locked' if self.account.locked() else 'account not read')
            self.account.record_signin(address, browser, 'refused: site locked' if self.account.locked() else 'refused: account not read')
            self.flush_soon()
            return self.fresh_signin(token, 403, closed=closed)
        async with self._scrypt:
            ok = await run_in_threadpool(
                self.account.first_step, first(fields, 'username', 256), first(fields, 'password'), first(fields, 'phrase'),
            )
        if not ok:
            count = self.limiter.failed(address)
            log.warning('sign-in failed (first step) from %s: %d of %d in 15 minutes', address, count, Limiter.PER_ADDRESS)
            self.account.record_signin(address, browser, 'wrong details')
            self.flush_soon()
            return self.fresh_signin(token, 401, error=WRONG)
        new_token, _ = self.sessions.rotate(token, PASSWORD, address, browser)
        log.info('sign-in: first step passed from %s', address)
        return self.redirect('/signin/code', token=new_token)

    async def code_page(self, request: Request) -> Response:
        _, session = self.session(request)
        if session is None or session.stage != PASSWORD:
            return self.redirect('/signin')
        return self.html(pages.code(session.csrf))

    async def code_post(self, request: Request) -> Response:
        token, session = self.session(request)
        address = self.address(request)
        browser = self.browser(request)
        if session is None or session.stage != PASSWORD:
            return self.fresh_signin(token, 400, error='That took too long. Please start again.')
        fields = await self.form(request, session)
        lock = self.limiter.locked(address)
        if lock:
            log.warning('code refused from %s: locked out (%s)', address, lock[0])
            return self.fresh_signin(token, 429, closed=self.closed(lock))
        closed = self.account.sign_in_closed()
        if closed:
            return self.fresh_signin(token, 403, closed=closed)
        recovery = first(fields, 'recovery', 64).strip()
        which = None
        if recovery:
            async with self._scrypt:
                which = await run_in_threadpool(self.account.use_recovery, recovery)
            ok = which is not None
        else:
            ok = self.account.codes.check(first(fields, 'code', 20))
        if not ok:
            count = self.limiter.failed(address)
            session.code_failures += 1
            log.warning('sign-in failed (code) from %s: %d of %d in 15 minutes', address, count, Limiter.PER_ADDRESS)
            self.account.record_signin(address, browser, 'wrong recovery code' if recovery else 'wrong code')
            self.flush_soon()
            if session.code_failures >= CODE_TRIES:
                return self.fresh_signin(token, 401, error='Too many wrong codes. Please start again.')
            return self.html(pages.code(session.csrf, error=WRONG_CODE), status=401)
        self.limiter.succeeded(address)
        new_token, owner = self.sessions.rotate(token, OWNER, address, browser)
        if which is not None:
            self.later(self.account.save_used)
            left = self.account.recovery_left()
            self.toast(owner, 'warn', f'Signed in with recovery code #{which}: {left} left. If your phone is lost, replace your authenticator now.')
            self.account.record_signin(address, browser, f'ok (recovery code #{which})')
        else:
            self.account.record_signin(address, browser, 'ok')
        for other in self.sessions.owners():
            if other is not owner:
                self.toast(other, 'warn', f'New sign-in: {browser} from {address}. Not you? Sign it out under Security.')
        self.flush_soon()
        log.info('signed in from %s', address)
        return self.redirect('/', token=new_token)

    async def signout(self, request: Request) -> Response:
        token, session = self.session(request)
        if session is not None:
            await self.form(request, session)
            log.info('signed out from %s', self.address(request))
        self.sessions.end(token)
        return self.redirect('/signin', clear=True)

    async def step_up(self, request: Request, session: Session, fields: dict[str, list[str]]) -> str:
        """'' when the fresh code (or an unused recovery code) is right; else
        what to say. Three wrong ones end the session (SignedOut)."""

        address = self.address(request)
        recovery = first(fields, 'recovery', 64).strip()
        if recovery:
            async with self._scrypt:
                which = await run_in_threadpool(self.account.use_recovery, recovery)
            if which is not None:
                self.later(self.account.save_used)
                self.account.record(f'Recovery code #{which} used to confirm a change', address, session.browser)
                session.code_failures = 0
                return ''
        elif self.account.codes.check(first(fields, 'code', 20)):
            session.code_failures = 0
            return ''
        self.limiter.failed(address)
        session.code_failures += 1
        log.warning('a step-up code was refused from %s (%d in this session)', address, session.code_failures)
        if session.code_failures >= CODE_TRIES:
            raise SignedOut()
        return WRONG_CODE

    # --- The owner's pages ----------------------------------------------------

    def owner(self, handler: Handler, post: bool = False) -> Callable[[Request], Awaitable[Response]]:
        async def page(request: Request) -> Response:
            token, session = self.session(request)
            if session is None or session.stage != OWNER:
                if request.url.path.startswith('/api/'):
                    return JSONResponse({'signed_in': False}, status_code=401)
                return self.redirect('/signin')
            await self.ensure_started()
            describe.ZONE.set(self.prefs(request)['tz'])
            if post:
                fields = await self.form(request, session)
                return await handler(request, token, session, fields)
            return await handler(request, token, session)

        return page

    async def soon(self, coro: Awaitable[Any], timeout: float) -> Any:
        """The answer if it comes within *timeout*, else MISSING (it is still
        fetched, and kept for next time)."""

        task = asyncio.ensure_future(coro)
        try:
            return await asyncio.wait_for(asyncio.shield(task), timeout)
        except asyncio.TimeoutError:
            return MISSING

    def git_history(self) -> Optional[list[dict[str, Any]]]:
        """The public mirror's log (in a thread), kept a couple of minutes."""

        now = self.clock()
        if self._history and now - self._history[0] < HISTORY_FOR:
            return self._history[1]
        if not (self.settings.public_mirror and self.publisher is not None):
            return []
        try:
            found = self.publisher.history(40)
        except PublishError:
            return None
        self._history = (now, found)
        return found

    async def history_entries(self) -> tuple[list[dict[str, Any]], str, bool]:
        """Every control file published, newest first: from the state
        repository, the public mirror's log while it is on, else only what
        the live host serves now."""

        entries: dict[int, dict[str, Any]] = {}
        notes = []
        for item in self.account.history:
            try:
                raw = base64.b64decode(item.get('raw') or '')
            except (ValueError, TypeError):
                continue
            version = item.get('v')
            if isinstance(version, int) and raw:
                entries[version] = {'v': version, 't': int(item.get('t') or 0), 's': str(item.get('s') or '')[:200],
                                    'raw': raw, 'sig': str(item.get('sig') or ''), 'commit': str(item.get('commit') or '')}
        if self.account.persistent:
            notes.append(f'Kept in {self.settings.state_repo}.')
        if self.settings.public_mirror and self.publisher is not None:
            git = await asyncio.to_thread(self.git_history)
            for item in git or []:
                version = _version_of(item.get('raw') or b'')
                if version and version not in entries:
                    subject = str(item.get('subject') or '')
                    entries[version] = {'v': version, 't': int(item.get('time') or 0),
                                        's': subject[:-8] if subject.endswith(' (owner)') else subject,
                                        'raw': item['raw'], 'sig': item.get('sig', ''), 'commit': item.get('commit', '')}
            notes.append('Also read from the public mirror’s log.' if git is not None else 'The public mirror’s log could not be read just now.')
        if not entries and self.delivery.feed.version:
            feed = self.delivery.feed
            try:
                signed = int(json.loads(feed.raw).get('signed_at') or feed.since)
            except (ValueError, AttributeError):
                signed = int(feed.since)
            entries[feed.version] = {'v': feed.version, 't': signed, 's': 'The control file the live host serves now',
                                     'raw': feed.raw, 'sig': feed.sig, 'commit': ''}
            notes.append('Only the file served now is known here: set STATE_KEY and STATE_DEPLOY_KEY to keep a history.')
        out = sorted(entries.values(), key=lambda e: -e['v'])
        for entry in out:
            try:
                data = json.loads(entry['raw'].decode('utf-8'))
                entry['fields'] = {k: data[k] for k in livefile.CONTROL_FIELDS if k in data} if isinstance(data, dict) else {}
            except (ValueError, UnicodeDecodeError):
                entry['fields'] = {}
        return out, ' '.join(notes) or 'Nothing is kept yet.', bool(out)

    def security_summary(self) -> dict[str, Any]:
        signins = self.account.signins
        ok = [e for e in signins if str(e.get('r', '')).startswith('ok')]
        day = self.clock() - 86400
        return {
            'sessions': len(self.sessions.owners()),
            'last_signin': ok[-2] if len(ok) >= 2 else (ok[-1] if ok else None),
            'recovery': self.account.recovery_left(),
            'where': self.account.where(),
            'kept': (f'{self.settings.state_repo} (sealed)' if self.account.persistent and self.account.creds.saved else
                     'Environment (starting values)' if self.account.store is None or self.account.persistent else
                     'State repository not reached'),
            'failed': sum(1 for e in signins if e.get('t', 0) >= day and not str(e.get('r', '')).startswith('ok')),
        }

    async def overview(self, request: Request, token: str, session: Session) -> Response:
        snap, releases, rooms, live, history = await asyncio.gather(
            self.sources.snapshot(),
            self.soon(self.sources.releases(), 1.5),
            self.soon(self.sources.rooms(), 1.2),
            self.soon(self.sources.live_versions(), 1.5),
            self.soon(self.history_entries(), 2.0),
        )
        ctx, _ = await self.ctx(request, session, '/', snap)
        state, gone = livefile.in_force(snap.fields, ctx.now)
        target = self.confirm_target(snap)
        rooms = None if rooms is MISSING else rooms
        track = self.delivery.latest()
        return self.html(pages.overview(
            ctx, snap=snap, state=state, gone=gone, releases=False if releases is MISSING else releases,
            rooms=rooms, samples=list(self.sources.rooms_samples), apps_samples=list(self.sources.apps_samples),
            target=target, confirm=confirmed(rooms, track.version) if track else None,
            history=None if history is MISSING else history[0], live=None if live is MISSING else live,
            live_seen=dict(self.sources.live_seen), plans=self.account.plans, security=self.security_summary(),
            branch=self.settings.control_branch, mirror=self.settings.public_mirror, hook=bool(self.settings.live_hook),
            track=track, site=self.settings.live_site, publish_off=self.delivery.why_not(),
            lock=self.account.locked(),
        ))

    async def latest_releases(self) -> Any:
        return await self.sources.releases()

    async def render_form(self, name: str, request: Request, session: Session, state: dict[str, Any], values: Any = None,
                          error: str = '', snap: Optional[Snapshot] = None) -> str:
        here = {'pause': '/pause', 'parts': '/parts', 'notice': '/notice', 'required': '/updates', 'emergency': '/updates',
                'updates': '/updates', 'limits': '/limits',
                'lease': '/lease', 'history': '/history', 'overview': '/'}.get(name, '/')
        ctx, snap = await self.ctx(request, session, here, snap)
        plan_why = '' if self.account.persistent else (
            'Plans are kept in the state repository, which is not set up: ' + self.account.setup_message())
        can_plan = self.account.persistent
        if name == 'pause':
            return pages.pause_page(ctx, state, values, error, can_plan=can_plan, plan_why=plan_why,
                                    releases=self.sources.releases_cached())
        if name == 'parts':
            pick = str(request.query_params.get('part') or '')
            pick = pick if pick in livefile.FEATURES or pick in (state.get('off') or {}) else ''
            return pages.parts_page(ctx, state, values, error, preselect=pick, can_plan=can_plan, plan_why=plan_why,
                                    releases=self.sources.releases_cached())
        if name == 'notice':
            return pages.notice_page(ctx, state, values, error, can_plan=can_plan, plan_why=plan_why)
        if name in ('required', 'emergency', 'updates'):
            return pages.updates_page(ctx, state, await self.latest_releases(), values, error, which=name)
        if name == 'lease':
            return pages.lease_page(ctx, state, snap, values, error)
        if name == 'limits':
            return pages.limits_page(ctx, state, values, error)
        return pages.message_page('Not changed', error or 'Nothing was changed.', ctx)

    def form_page(self, name: str) -> Handler:
        async def show(request: Request, token: str, session: Session) -> Response:
            snap = await self.sources.snapshot()
            state, _ = livefile.in_force(snap.fields, self.clock())
            return self.html(await self.render_form(name, request, session, state, snap=snap))

        return show

    def change(self, page: str, make: Callable[..., changes.Change]) -> Handler:
        """A form's POST: the change worked out from what is in force now,
        signed, and kept for the owner to check (nothing goes out yet)."""

        async def propose(request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
            return await self.propose(request, session, page, make, fields)

        return propose

    async def propose(self, request: Request, session: Session, page: str, make: Callable[..., changes.Change],
                      fields: dict[str, list[str]], plan_id: str = '', tz: str = '') -> Response:
        snap = await self.sources.snapshot()
        now = self.clock()
        state, gone = livefile.in_force(snap.fields, now)
        picked = first(fields, 'template', 60)
        if picked:
            group, _, key = picked.partition(':')
            words = find_template(group, key)
            prefix = {'pause': 'text', 'notice': 'text', 'off': 'text', 'welcome': 'welcome'}.get(group)
            if words and prefix:
                fields = dict(fields)
                for lang, text in words.items():
                    fields[f'{prefix}_{lang}'] = [text]
                self.toast(session, 'info', 'Ready words filled in, in all six languages. Change them as you like.')
            return self.html(await self.render_form(page, request, session, state, values=fields, snap=snap))
        if not snap.ok:
            ctx, _ = await self.ctx(request, session, snap=snap)
            return self.html(pages.message_page(
                'Not now', 'The signed files could not be read from the live host or GitHub, so nothing can be changed safely. '
                'Try again in a minute.', ctx), status=503)
        tz = tz or self.prefs(request)['tz']
        releases = await self.sources.releases() if page in ('required', 'emergency') else None
        try:
            found = make(state=state, form=fields, now=now, releases=releases, tz=tz)
        except changes.FormError as exc:
            return self.html(await self.render_form(page, request, session, state, values=fields, error=str(exc), snap=snap),
                             status=400)
        if found.plan:
            return await self.make_plan(request, session, page, found, fields, tz, state, snap)
        if len(livefile.render(snap.next_version, found.state, int(now))) > livefile.MAX_BYTES:
            return self.html(await self.render_form(
                page, request, session, state, values=fields, snap=snap,
                error='That would make the control file larger than apps read (256 KB): name fewer devices.'), status=400)
        pid = secrets.token_urlsafe(16)
        kept = session.data.setdefault('proposals', {})
        while len(kept) >= MAX_PROPOSALS:
            kept.pop(next(iter(kept)))
        kept[pid] = self.proposal(snap, state, gone, found, now)
        kept[pid].plan_id = plan_id
        if self.publisher is not None and self.background and hasattr(self.publisher, 'warm'):
            # While the owner reads the change: fetch now, so the publish is quick.
            self.later(self.publisher.warm)
        return self.redirect(f'/confirm/{pid}')

    async def make_plan(self, request: Request, session: Session, page: str, found: changes.Change,
                        fields: dict[str, list[str]], tz: str, state: dict[str, Any], snap: Snapshot) -> Response:
        if not self.account.persistent:
            return self.html(await self.render_form(page, request, session, state, values=fields,
                                                    error='Plans are kept in the state repository: ' + self.account.setup_message(),
                                                    snap=snap), status=400)
        kept = {k: [str(v)[:_PLAN_LONG.get(k, 500)] for v in values[:20]] for k, values in fields.items()
                if _PLAN_FIELDS.match(k)}
        kept['start'] = ['now']
        title = found.message[:-8] if found.message.endswith(' (owner)') else found.message
        title = re.sub(r' from \d{1,2} \w{3} \d\d:\d\d UTC', '', title)
        entry = found.state.get('pause') if page == 'pause' else None
        plan = {
            'id': secrets.token_hex(6), 'route': page, 'title': title[:120], 'due': int(found.starts or self.clock()),
            'form': kept, 'tz': tz, 'made': int(self.clock()),
            'what': 'Publish it at its time: it is not out yet.',
        }
        if isinstance(entry, dict) and isinstance(entry.get('until'), (int, float)):
            plan['until'] = int(entry['until'])
        try:
            await asyncio.to_thread(self.account.add_plan, plan)
        except AccountError as exc:
            return self.html(await self.render_form(page, request, session, state, values=fields, error=str(exc), snap=snap),
                             status=400)
        self.account.record(f'Planned: {plan["title"]}', self.address(request), session.browser)
        self.flush_soon()
        ctx, _ = await self.ctx(request, session, '/timeline', snap)
        return self.html(pages.planned(ctx, plan))

    def proposal(self, snap: Snapshot, state: dict[str, Any], gone: list[str], change: changes.Change, now: float) -> Proposal:
        version = snap.next_version
        signed_at = int(now)
        raw = livefile.render(version, change.state, signed_at)
        signature = livefile.sign(self.settings.signing_key, raw, version)
        changed, kept = describe.changes(state, change.state, now)
        warnings = list(change.warnings)
        if not snap.site_believed:
            warnings.insert(0, 'Apps do not believe this site’s key: what it signs now will be ignored.')
        if snap.main.found and not snap.main.believed:
            warnings.append('The release key’s file could not be checked: what is restated may miss something it says.')
        why = self.delivery.why_not()
        if why:
            warnings.insert(0, why)
        basis_main = max([snap.main.version] + [s.version for s in snap.sources if s.which == 'main'])
        basis_control = max([snap.control.version] + [s.version for s in snap.sources if s.which == 'control'])
        return Proposal(
            kind=change.kind, message=change.message, raw=raw, signature=signature, version=version, signed_at=signed_at,
            basis_main=basis_main, basis_control=basis_control, changed=changed, kept=kept, gone=gone,
            warnings=warnings, created=now, state=change.state,
        )

    def find(self, session: Session, pid: str) -> Optional[Proposal]:
        if not _PID.match(pid or ''):
            return None
        kept = session.data.get('proposals') or {}
        found = kept.get(pid)
        if found is not None and self.clock() - found.created > PROPOSAL_FOR:
            kept.pop(pid, None)
            return None
        return found

    async def gone_page(self, request: Request, session: Session) -> Response:
        ctx, _ = await self.ctx(request, session)
        return self.html(pages.message_page(
            'Nothing to confirm', 'That change has expired or was already dealt with. Nothing was published.', ctx,
        ), status=404)

    async def confirm_page(self, request: Request, token: str, session: Session) -> Response:
        pid = request.path_params['pid']
        found = self.find(session, pid)
        if found is None:
            return await self.gone_page(request, session)
        ctx, _ = await self.ctx(request, session)
        return self.html(pages.confirm(ctx, pid, found, mirror=self.settings.public_mirror, hook=bool(self.settings.live_hook)))

    async def cancel(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        (session.data.get('proposals') or {}).pop(request.path_params['pid'], None)
        self.toast(session, 'info', 'Cancelled: nothing was published.')
        return self.redirect('/')

    def _build(self, found: Proposal, remote: Remote) -> tuple[dict[str, bytes], str]:
        """Run by the public mirror once it has read the repository: the
        files, only if nothing there is newer than what the owner saw."""

        if _version_of(remote.main_raw) > found.basis_main or _version_of(remote.control_raw) > found.basis_control:
            raise Changed(remote)
        if not livefile.verify(self.public_key, livefile.KIND, found.raw, found.version, found.signature):
            raise PublishError('the signature did not hold')
        files = {livefile.PATH: found.raw, livefile.SIGNATURE_PATH: found.signature.encode('ascii')}
        return files, f'{found.message}\n\nVersion {found.version}, SHA-256 {found.sha256}.'

    async def confirm_post(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        pid = request.path_params['pid']
        found = self.find(session, pid)
        if found is None:
            return await self.gone_page(request, session)
        address = self.address(request)
        mirror, hook = self.settings.public_mirror, bool(self.settings.live_hook)
        error = await self.step_up(request, session, fields)
        if error:
            log.warning('publish refused from %s: wrong code', address)
            ctx, _ = await self.ctx(request, session)
            return self.html(pages.confirm(ctx, pid, found, mirror=mirror, hook=hook, error=error), status=401)
        async with self._publishing:
            try:
                track = await asyncio.to_thread(
                    self.delivery.publish, found.raw, found.signature, found.version, found.message,
                    found.basis_main, found.basis_control, lambda remote: self._build(found, remote),
                )
            except Changed as exc:
                if exc.remote is not None:
                    self.sources.remember('main', exc.remote.main_raw, exc.remote.main_sig)
                    self.sources.remember('control', exc.remote.control_raw, exc.remote.control_sig)
                self.sources.forget('files', 'live')
                session.data.get('proposals', {}).pop(pid, None)
                log.info('publish stopped: the files changed since the owner looked')
                ctx, _ = await self.ctx(request, session)
                return self.html(pages.message_page(
                    'Something changed',
                    'The signed files changed since you looked (another publish, or the release key’s file). '
                    'Nothing was published. Look again and make the change once more.', ctx,
                ), status=409)
            except PublishError as exc:
                log.error('publish failed: %s', exc)
                ctx, _ = await self.ctx(request, session)
                return self.html(pages.confirm(ctx, pid, found, mirror=mirror, hook=hook,
                                               error=f'Nothing was published: {exc}.'), status=502)
        session.data.get('proposals', {}).pop(pid, None)
        # What changed, in words, for the result page ("Done. Here is what changed").
        done = session.data.setdefault('done', {})
        while len(done) >= DONE_KEPT:
            done.pop(next(iter(done)))
        done[found.version] = list(found.changed)
        self._history = None
        self.account.add_history({
            'v': found.version, 't': found.signed_at, 's': found.message[:-8] if found.message.endswith(' (owner)') else found.message,
            'raw': base64.b64encode(found.raw).decode('ascii'), 'sig': found.signature.strip(), 'commit': track.commit,
        })
        self.later(self.account.flush_history)
        self.account.record(f'Published version {found.version}: {found.message}', address, session.browser)
        self.flush_soon()
        if found.plan_id:
            plan_id = found.plan_id
            self.later(lambda: self._drop_plan(plan_id))
        log.info('published version %d: %s (mirror %s, live host %s)', found.version, found.message, track.mirror, track.hook)
        self.delivery.watch(track)
        return self.redirect(f'/published/{found.version}')

    def _drop_plan(self, plan_id: str) -> None:
        try:
            self.account.drop_plan(plan_id)
        except AccountError as exc:
            log.warning('a published plan could not be removed: %s', exc)

    async def published_page(self, request: Request, token: str, session: Session) -> Response:
        track = self.delivery.tracks.get(request.path_params['version'])
        if track is None:
            return self.redirect('/')
        ctx, _ = await self.ctx(request, session)
        rooms = await self.soon(self.sources.rooms(within=5), 1.5)
        rooms = None if rooms is MISSING else rooms
        changed = (session.data.get('done') or {}).get(track.version)
        return self.html(pages.published(ctx, track, mirror=self.settings.public_mirror, hook=bool(self.settings.live_hook),
                                         rooms=rooms, confirm=confirmed(rooms, track.version), changed=changed))

    async def resend(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        version = request.path_params['version']
        track = await asyncio.to_thread(self.delivery.resend, version)
        if track is None:
            self.toast(session, 'bad', 'There is nothing to send again.')
            return self.redirect('/')
        self.account.record(f'Asked the live host to build again for version {version}', self.address(request), session.browser)
        self.flush_soon()
        self.toast(session, 'ok' if track.hook == 'sent' else 'bad',
                   'Sent to the live host again.' if track.hook == 'sent' else f'The live host was not reached: {track.hook_why}.')
        return self.redirect(f'/published/{version}')

    # --- History and restore -----------------------------------------------------

    async def history_page(self, request: Request, token: str, session: Session) -> Response:
        entries, source, restorable = await self.history_entries()
        ctx, _ = await self.ctx(request, session, '/history')
        return self.html(pages.history_page(ctx, entries, source=source, restorable=restorable))

    async def restore(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        text = first(fields, 'version', 12)
        version = int(text) if text.isdigit() else 0
        entries, _, _ = await self.history_entries()
        entry = next((e for e in entries if e['v'] == version), None)
        if entry is None or not entry.get('raw'):
            self.toast(session, 'bad', 'That version is not in the history.')
            return self.redirect('/history')
        foreign = not livefile.signed_by(self.public_key, entry['raw'], entry.get('sig', ''))

        def make(state, form, now, releases, tz):
            old, gone = livefile.in_force(entry.get('fields') or {}, now)
            found = changes.restore(state, old, version, gone)
            if foreign:
                found.warnings.insert(0, f'Version {version} was not signed with this site’s key: check every line of it.')
            return found

        return await self.propose(request, session, 'history', make, {'csrf': fields.get('csrf', [''])})

    # --- Timeline and plans -----------------------------------------------------

    async def timeline_page(self, request: Request, token: str, session: Session) -> Response:
        span = str(request.query_params.get('span') or '7d')
        span = span if span in ('1d', '7d', '30d') else '7d'
        ctx, snap = await self.ctx(request, session, '/timeline')
        state, _ = livefile.in_force(snap.fields, ctx.now)
        why = '' if self.account.persistent else 'Plans need the state repository: ' + self.account.setup_message()
        return self.html(pages.timeline_page(ctx, state, self.account.plans, span=span, can_plan=self.account.persistent,
                                             plan_why=why, lock=self.account.locked(), snap=snap))

    def plan_makers(self) -> dict[str, Callable[..., changes.Change]]:
        return {
            'pause': lambda state, form, now, releases, tz: changes.pause(state, form, now, tz),
            'parts': lambda state, form, now, releases, tz: changes.switch_off(state, form, now, tz),
            'notice': lambda state, form, now, releases, tz: changes.notice(state, form, now, tz),
        }

    async def plan_run(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        pid = request.path_params['pid']
        plan = self.account.plan(pid) if _PLAN_ID.match(pid) else None
        make = self.plan_makers().get(str(plan.get('route'))) if plan else None
        if plan is None or make is None:
            self.toast(session, 'bad', 'That plan is not there any more.')
            return self.redirect('/timeline')
        form = {k: list(v) for k, v in (plan.get('form') or {}).items() if _PLAN_FIELDS.match(k)}
        form['start'] = ['now']
        form['csrf'] = fields.get('csrf', [''])
        # A time in the plan (its end) was typed in the zone of that day.
        tz = str(plan.get('tz') or 'UTC')
        return await self.propose(request, session, str(plan['route']), make, form, plan_id=pid,
                                  tz=tz if timefmt.valid_zone(tz) else 'UTC')

    async def plan_drop(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        pid = request.path_params['pid']
        try:
            dropped = await asyncio.to_thread(self.account.drop_plan, pid) if _PLAN_ID.match(pid) else None
        except AccountError as exc:
            self.toast(session, 'bad', str(exc))
            return self.redirect('/timeline')
        if dropped:
            self.account.record(f'Plan removed: {dropped.get("title", "")}', self.address(request), session.browser)
            self.flush_soon()
            self.toast(session, 'ok', 'Plan removed. Nothing was published.')
        return self.redirect('/timeline')

    async def plan_ics(self, request: Request, token: str, session: Session) -> Response:
        pid = request.path_params['pid']
        plan = self.account.plan(pid) if _PLAN_ID.match(pid) else None
        if plan is None:
            return PlainTextResponse('Not found.\n', status_code=404)

        def text(value: str) -> str:
            return re.sub(r'([,;\\])', r'\\\1', value).replace('\n', '\\n')

        def stamp(ts: float) -> str:
            return time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(ts))

        due = float(plan.get('due') or self.clock())
        url = f'URL:{self.settings.site_url}/timeline\r\n' if self.settings.site_url else ''
        body = (
            'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Dannify//control//EN\r\nCALSCALE:GREGORIAN\r\n'
            f'BEGIN:VEVENT\r\nUID:{pid}@dannify-control\r\nDTSTAMP:{stamp(self.clock())}\r\n'
            f'DTSTART:{stamp(due)}\r\nDTEND:{stamp(due + 900)}\r\n'
            f'SUMMARY:{text("Dannify: " + describe.on_screen(str(plan.get("title", "")))[:120])}\r\n'
            f'DESCRIPTION:{text("Publish the planned change on the control site (Timeline & plans), with a fresh code.")}\r\n'
            f'{url}BEGIN:VALARM\r\nTRIGGER:-PT10M\r\nACTION:DISPLAY\r\nDESCRIPTION:{text("Dannify plan due")}\r\nEND:VALARM\r\n'
            'END:VEVENT\r\nEND:VCALENDAR\r\n'
        )
        return Response(body.encode('utf-8'), media_type='text/calendar; charset=utf-8',
                        headers={'Content-Disposition': 'attachment; filename="dannify-plan.ics"'})

    # --- Account & security -------------------------------------------------------

    async def account_page(self, request: Request, token: str, session: Session) -> Response:
        ctx, _ = await self.ctx(request, session, '/account')
        lock_code = session.data.pop('lock_code', '')
        return self.html(pages.account_page(ctx, account=self.account, sessions=len(self.sessions.owners()),
                                            setup=self.account.setup_message(), audit=self.activity(), lock_code=lock_code))

    def activity(self) -> list[dict[str, Any]]:
        """Changes and sign-ins together, for the account page."""

        signins = [{'t': e['t'], 'w': 'Signed in' if str(e.get('r', '')).startswith('ok') else f'Sign-in refused: {e.get("r", "")}',
                    'ip': e.get('ip', ''), 'ua': e.get('ua', ''), 'bad': not str(e.get('r', '')).startswith('ok')}
                   for e in self.account.signins]
        return self.account.audit + signins

    async def password_page(self, request: Request, token: str, session: Session, error: str = '') -> Response:
        ctx, _ = await self.ctx(request, session, '/account')
        return self.html(pages.password_page(ctx, setup=self.account.setup_message(), user=self.account.creds.user, error=error),
                         status=400 if error else 200)

    async def totp_page(self, request: Request, token: str, session: Session, error: str = '') -> Response:
        ctx, _ = await self.ctx(request, session, '/account')
        pending = session.data.get('totp_new')
        if pending and self.clock() - pending['made'] > PENDING_TOTP_FOR:
            session.data.pop('totp_new', None)
            pending = None
        shown = None
        if pending:
            uri = otpauth(pending['secret'], self.account.creds.user)
            shown = {'secret': pending['secret'], 'uri': uri, 'svg': qr.svg(uri, label='The new authenticator key as a QR code')}
        return self.html(pages.totp_page(ctx, setup=self.account.setup_message(), pending=shown,
                                         since=self.account.creds.since.get('totp'), error=error), status=400 if error else 200)

    async def recovery_page(self, request: Request, token: str, session: Session, error: str = '') -> Response:
        ctx, _ = await self.ctx(request, session, '/account')
        return self.html(pages.recovery_page(ctx, setup=self.account.setup_message(), account=self.account, error=error),
                         status=400 if error else 200)

    async def recovery_show(self, request: Request, token: str, session: Session) -> Response:
        codes = session.data.pop('recovery_show', None)
        if not codes:
            return self.redirect('/account/recovery')
        ctx, _ = await self.ctx(request, session, '/account')
        return self.html(pages.recovery_show(ctx, codes))

    async def sessions_page(self, request: Request, token: str, session: Session, error: str = '') -> Response:
        ctx, _ = await self.ctx(request, session, '/account')
        return self.html(pages.sessions_page(ctx, sessions=self.sessions.owners(), current=session,
                                             signins=self.account.signins, error=error))

    def _changed_secret(self, token: str, session: Session) -> str:
        """After a new password, phrase or authenticator: every other
        session ends, and this one gets a new id."""

        ended = self.sessions.end_others(session)
        if ended:
            self.toast(session, 'info', f'{ended} other session{"s" if ended != 1 else ""} signed out.')
        return self.sessions.renew(token, session)

    async def _account_change(self, request: Request, session: Session, fields: dict[str, list[str]], *,
                              check: Optional[Callable[[], Awaitable[str]]], work: Callable[[], Any],
                              what: str, again: Callable[[str], Awaitable[Response]]) -> tuple[Optional[Response], Any]:
        """The checks every account change goes through, then *work* (in a
        thread): (an answer to give instead, the result)."""

        if not self.account.persistent:
            return await again(self.account.setup_message()), None
        if check is not None:
            error = await check()
            if error:
                return await again(error), None
        error = await self.step_up(request, session, fields)
        if error:
            return await again(error), None
        try:
            async with self._scrypt:
                result = await asyncio.to_thread(work)
        except AccountError as exc:
            return await again(str(exc)), None
        self.account.record(what, self.address(request), session.browser)
        self.flush_soon()
        return None, result

    def _current(self, request: Request, fields: dict[str, list[str]], kind: str) -> Callable[[], Awaitable[str]]:
        async def check() -> str:
            typed = first(fields, 'current')
            async with self._scrypt:
                ok = await asyncio.to_thread(self.account.check_phrase if kind == 'phrase' else self.account.check_password, typed)
            if ok:
                return ''
            self.limiter.failed(self.address(request))
            return f'Your {"phrase" if kind == "phrase" else "password"} now is not that.'

        return check

    async def change_password(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        answer, _ = await self._account_change(
            request, session, fields, check=self._current(request, fields, 'password'),
            work=lambda: self.account.change_password(first(fields, 'new'), first(fields, 'repeat')),
            what='Password changed', again=lambda e: self.password_page(request, '', session, e),
        )
        if answer:
            return answer
        new_token = self._changed_secret(token, session)
        self.toast(session, 'ok', 'Password changed.')
        return self.redirect('/account/password', token=new_token)

    async def change_phrase(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        answer, _ = await self._account_change(
            request, session, fields, check=self._current(request, fields, 'phrase'),
            work=lambda: self.account.change_phrase(first(fields, 'new'), first(fields, 'repeat')),
            what='Security phrase changed', again=lambda e: self.password_page(request, '', session, e),
        )
        if answer:
            return answer
        new_token = self._changed_secret(token, session)
        self.toast(session, 'ok', 'Security phrase changed.')
        return self.redirect('/account/password', token=new_token)

    async def change_username(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        answer, _ = await self._account_change(
            request, session, fields, check=self._current(request, fields, 'password'),
            work=lambda: self.account.change_user(first(fields, 'new', 128)),
            what='Username changed', again=lambda e: self.password_page(request, '', session, e),
        )
        if answer:
            return answer
        new_token = self._changed_secret(token, session)
        self.toast(session, 'ok', 'Username changed.')
        return self.redirect('/account/password', token=new_token)

    async def totp_start(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        answer, _ = await self._account_change(
            request, session, fields, check=None, work=lambda: None, what='Started replacing the authenticator',
            again=lambda e: self.totp_page(request, '', session, e),
        )
        if answer:
            return answer
        session.data['totp_new'] = {'secret': security.new_totp_secret(), 'made': self.clock()}
        return self.redirect('/account/2fa')

    async def totp_finish(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        pending = session.data.get('totp_new')
        if not pending or self.clock() - pending['made'] > PENDING_TOTP_FOR:
            session.data.pop('totp_new', None)
            return await self.totp_page(request, token, session, 'That took too long: start again.')
        secret = security.parse_totp_secret(pending['secret'])
        if not self.account.codes.check_new(secret, first(fields, 'code', 20)):
            self.limiter.failed(self.address(request))
            session.code_failures += 1
            if session.code_failures >= CODE_TRIES:
                raise SignedOut()
            return await self.totp_page(request, token, session,
                                        'That code is not from the new key. Check the app shows the new entry, and wait for a fresh code.')
        try:
            await asyncio.to_thread(self.account.change_totp, pending['secret'])
        except AccountError as exc:
            return await self.totp_page(request, token, session, str(exc))
        session.data.pop('totp_new', None)
        session.code_failures = 0
        self.account.record('Authenticator replaced', self.address(request), session.browser)
        self.flush_soon()
        new_token = self._changed_secret(token, session)
        self.toast(session, 'ok', 'Your new authenticator is in use; the old one no longer works. Remove its entry from your app.')
        return self.redirect('/account/2fa', token=new_token)

    async def totp_cancel(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        session.data.pop('totp_new', None)
        self.toast(session, 'info', 'Kept your authenticator as it was.')
        return self.redirect('/account/2fa')

    async def recovery_new(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        answer, codes = await self._account_change(
            request, session, fields, check=None, work=self.account.new_recovery, what='Ten new recovery codes made',
            again=lambda e: self.recovery_page(request, '', session, e),
        )
        if answer:
            return answer
        session.data['recovery_show'] = codes
        return self.redirect('/account/recovery/show')

    async def session_end(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        handle = first(fields, 'session', 20)
        if _HANDLE.match(handle) and handle != session.handle and self.sessions.end_handle(handle):
            self.account.record('Another session signed out', self.address(request), session.browser)
            self.flush_soon()
            self.toast(session, 'ok', 'That session is signed out.')
        return self.redirect('/account/sessions')

    async def sessions_others(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        ended = self.sessions.end_others(session)
        self.account.record(f'Every other session signed out ({ended})', self.address(request), session.browser)
        self.flush_soon()
        self.toast(session, 'ok', f'{ended} other session{"s" if ended != 1 else ""} signed out.')
        return self.redirect('/account/sessions')

    async def lock(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        until = None
        if first(fields, 'end', 10) == 'at':
            try:
                until = timefmt.parse_local(first(fields, 'end_at', 40), self.prefs(request)['tz'])
            except ValueError:
                return await self._account_error(request, session, 'That is not a date and time.')
            if until <= self.clock() + 60:
                return await self._account_error(request, session, 'That time has passed.')
        answer, code = await self._account_change(
            request, session, fields, check=None, work=lambda: self.account.lock_site(until), what='Signing in locked',
            again=lambda e: self._account_error(request, session, e),
        )
        if answer:
            return answer
        session.data['lock_code'] = code
        self.toast(session, 'warn', 'Signing in is locked. Sessions already open keep working.')
        return self.redirect('/account')

    async def unlock(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        answer, _ = await self._account_change(
            request, session, fields, check=None, work=self.account.unlock_site, what='Signing in unlocked',
            again=lambda e: self._account_error(request, session, e),
        )
        if answer:
            return answer
        self.toast(session, 'ok', 'Signing in works again.')
        return self.redirect('/account')

    async def _account_error(self, request: Request, session: Session, error: str) -> Response:
        ctx, _ = await self.ctx(request, session, '/account')
        return self.html(pages.account_page(ctx, account=self.account, sessions=len(self.sessions.owners()),
                                            setup=self.account.setup_message(), audit=self.activity(), error=error), status=400)

    # --- Settings -----------------------------------------------------------------

    def site_info(self) -> list[tuple[str, str]]:
        s = self.settings
        key = self.public_key
        esc = ui.esc
        return [
            ('Live host', esc(s.live_site)),
            ('Deploy hook', 'set (never shown)' if s.live_hook else '<span class="warn-t">not set</span>'),
            ('Public mirror', f'on: {esc(s.public_repo)}, branch {esc(s.control_branch)}' if s.public_mirror else 'off'),
            ('State repository', f'{esc(s.state_repo)}: {esc({"ready": "in use", "loading": "being read", "error": "not reached"}.get(self.account.status, self.account.status))}'
             if self.account.store is not None else '<span class="warn-t">not set up (account changes are off)</span>'),
            ('Rooms relay', esc(s.rooms_url)),
            ('This site', esc(s.site_url or '(SITE_URL not set)')),
            ('Control key', f'<code>{esc(key[:16])}…{esc(key[-8:])}</code>'),
            ('Sessions', 'At most 5; 15 minutes idle; 8 hours in all'),
        ]

    async def settings_page(self, request: Request, token: str, session: Session) -> Response:
        ctx, _ = await self.ctx(request, session, '/settings')
        return self.html(pages.settings_page(ctx, info=self.site_info(), zones=timefmt.ZONES))

    async def settings_post(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        tz = first(fields, 'tz', 64)
        motion = first(fields, 'motion', 10)
        theme = first(fields, 'theme', 10) or 'auto'
        if (not timefmt.valid_zone(tz) or motion not in ('auto', 'full', 'reduce') or theme not in ('auto', 'light', 'dark')
                or not re.fullmatch(r'[A-Za-z0-9_/+-]{1,64}', tz)):
            self.toast(session, 'bad', 'Not saved: choose a time zone, light or dark, and a kind of motion from the lists.')
            return self.redirect('/settings')
        self.toast(session, 'ok', f'Saved. Times now show in {tz}.')
        response = self.redirect('/settings')
        response.set_cookie(PREFS, f'tz:{tz}|m:{motion}|t:{theme}', max_age=400 * 86400, path='/', secure=True, httponly=True,
                            samesite='strict')
        return response

    # --- For the script: status, slow parts, delivery ------------------------------

    async def api_status(self, request: Request, token: str, session: Session) -> Response:
        snap = await self.sources.snapshot()
        now = self.clock()
        state, _ = livefile.in_force(snap.fields, now)
        pause = state.get('pause') if isinstance(state.get('pause'), dict) else None
        status = 'running'
        if pause:
            status = 'scheduled' if describe.waiting(pause, now) else 'paused'
        live = self.sources._cached('live', 60)
        track = self.delivery.latest()
        return JSONResponse({
            'now': int(now), 'status': status,
            'until': pause.get('until') if pause else None, 'from': pause.get('from') if pause else None,
            'off': len(state.get('off') or {}), 'version': snap.control.version if snap.decided_by == 'control' else snap.main.version,
            'next': snap.next_version, 'live': live or None,
            'track': track.as_json(now) if track else None,
            'session_ends': int(min(session.seen + security.Sessions.IDLE, session.created + security.Sessions.LONGEST)),
        })

    async def api_fragment(self, request: Request, token: str, session: Session) -> Response:
        name = request.path_params['name']
        ctx, _ = await self.ctx(request, session)
        if name == 'rooms':
            html_text = pages.rooms_card(await self.sources.rooms(within=25), list(self.sources.rooms_samples),
                                         list(self.sources.apps_samples))
        elif name == 'online':
            html_text = pages.online_tile(await self.sources.rooms(within=25))
        elif name == 'confirm':
            html_text = pages.confirm_card(await self.sources.rooms(within=15), self.confirm_target())
        elif name == 'releases':
            html_text = pages.releases_card(await self.sources.releases())
        elif name == 'history':
            entries, _, _ = await self.history_entries()
            html_text = pages.history_list(entries, ctx)
        else:
            return PlainTextResponse('Not found.\n', status_code=404)
        return HTMLResponse(pages.fragment(name, html_text))

    async def api_delivery(self, request: Request, token: str, session: Session) -> Response:
        track = self.delivery.tracks.get(request.path_params['version'])
        if track is None:
            return JSONResponse({'found': False}, status_code=404)
        ctx, _ = await self.ctx(request, session)
        rooms = await self.soon(self.sources.rooms(within=5), 3.0)
        rooms = None if rooms is MISSING else rooms
        confirm = confirmed(rooms, track.version)
        return JSONResponse({
            'found': True, 'host': track.host, 'hook': track.hook, 'hub': track.hub, 'hub_to': track.hub_to,
            'done': track.host in ('live', 'late', 'off') and not pages.confirming(track, confirm, ctx.now),
            'confirm': {'done': confirm[0], 'online': confirm[1]} if confirm and confirm[1] >= 0 else None,
            'html': pages.track_steps(track, mirror=self.settings.public_mirror, hook=bool(self.settings.live_hook), ctx=ctx,
                                      confirm=confirm),
            'confirm_html': pages.confirm_card(rooms, track.version),
        })

    def confirm_target(self, snap: Optional[Snapshot] = None) -> int:
        """The newest control file published: whose confirmations count."""

        track = self.delivery.latest()
        found = [self.delivery.feed.version, track.version if track else 0]
        snap = snap or self.sources.snapshot_cached()
        if snap is not None and snap.control.believed:
            found.append(snap.control.version)
        return max(found)

    # --- Services on Render -------------------------------------------------------

    def this_service(self, service: Service) -> bool:
        """Whether *service* is this site: nothing here may suspend it, since
        nothing here could then resume it."""

        own = self.settings.render_service_id
        if own and service.id == own:
            return True
        # Without RENDER_SERVICE_ID (not on Render), and as well as it: by
        # its address or its name.
        host = self.settings.site_host
        if host and service.url and service.url.split('://', 1)[-1].split('/', 1)[0].lower() == host:
            return True
        return service.name.lower() == 'dannify-control'

    async def services_page(self, request: Request, token: str, session: Session) -> Response:
        ctx, _ = await self.ctx(request, session, '/services')
        if self.render is None:
            return self.html(pages.services_page(ctx, configured=False, services=None))
        fresh = request.query_params.get('fresh') == '1'
        error, found = '', None
        try:
            found = await asyncio.to_thread(self.render.services, fresh)
        except RenderError as exc:
            error = f'Render could not be asked: {exc}.'
        this = frozenset(s.id for s in found or [] if self.this_service(s))
        return self.html(pages.services_page(ctx, configured=True, services=found, error=error, this_sites=this),
                         status=502 if error else 200)

    def _service_why_not(self, service: Service, action: str) -> str:
        if action == 'suspend' and self.this_service(service):
            return 'This site cannot suspend itself: nothing here could resume it. Suspend it on Render’s dashboard.'
        if action == 'suspend' and service.suspended:
            return f'{service.name} is suspended already.'
        if action == 'resume' and not service.suspended:
            return f'{service.name} is running already.'
        if action == 'redeploy' and service.suspended:
            return f'{service.name} is suspended: resume it first.'
        return ''

    async def service_review(self, request: Request, token: str, session: Session) -> Response:
        sid, action = request.path_params['sid'], request.path_params['action']
        if self.render is None or action not in SERVICE_ACTIONS or not SERVICE_ID.match(sid):
            return self.redirect('/services')
        try:
            service = await asyncio.to_thread(self.render.find, sid, False)
        except RenderError as exc:
            self.toast(session, 'bad', f'Render could not be asked: {exc}.')
            return self.redirect('/services')
        why = 'That service is not in the workspace.' if service is None else self._service_why_not(service, action)
        if why:
            self.toast(session, 'bad', why)
            return self.redirect('/services')
        ctx, _ = await self.ctx(request, session, '/services')
        return self.html(pages.service_confirm(ctx, service, action, this=self.this_service(service)))

    async def service_act(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        sid, action = request.path_params['sid'], request.path_params['action']
        if self.render is None or action not in SERVICE_ACTIONS or not SERVICE_ID.match(sid):
            return self.redirect('/services')
        address = self.address(request)
        error = await self.step_up(request, session, fields)
        if error:
            log.warning('a service action was refused from %s: wrong code', address)
            try:
                service = await asyncio.to_thread(self.render.find, sid, False)
            except RenderError:
                service = None
            if service is None:
                self.toast(session, 'bad', error)
                return self.redirect('/services')
            ctx, _ = await self.ctx(request, session, '/services')
            return self.html(pages.service_confirm(ctx, service, action, this=self.this_service(service), error=error), status=401)
        try:
            service, done = await asyncio.to_thread(
                self.render.act, sid, action, lambda s: self._service_why_not(s, action))
        except RenderError as exc:
            self.account.record(f'Render: {action} {sid} refused: {exc}', address, session.browser)
            self.flush_soon()
            self.toast(session, 'bad', f'Nothing was done: {exc}.')
            return self.redirect('/services')
        self.account.record(f'Render: {done.lower()}: {service.name} ({service.id})', address, session.browser)
        self.flush_soon()
        self.toast(session, 'ok', f'{done}: {service.name}. Render takes a minute or so.')
        return self.redirect('/services?fresh=1')

    # --- Lyrics people sent ------------------------------------------------------------

    async def lyrics_page(self, request: Request, token: str, session: Session) -> Response:
        tab = str(request.query_params.get('tab') or 'waiting')
        tab = tab if tab in ('waiting', 'approved', 'rejected') else 'waiting'
        ctx, _ = await self.ctx(request, session, '/lyrics')
        live = self.sources._cached('live', 60) or {}
        return self.html(pages.lyrics_page(ctx, box=self.lyrics, tab=tab, setup=self.account.setup_message(),
                                           served=live.get('lyrics'), hook=bool(self.settings.live_hook)))

    async def lyrics_one(self, request: Request, token: str, session: Session) -> Response:
        entry = self.lyrics.find(request.path_params['lid'])
        if entry is None:
            self.toast(session, 'bad', 'Those lyrics are not here any more.')
            return self.redirect('/lyrics')
        ctx, _ = await self.ctx(request, session, '/lyrics')
        return self.html(pages.lyrics_review(ctx, entry, setup=self.account.setup_message()))

    async def lyrics_decide(self, request: Request, token: str, session: Session, fields: dict[str, list[str]]) -> Response:
        decision = first(fields, 'decision', 10)
        tab = first(fields, 'tab', 10)
        back = f'/lyrics?tab={tab}' if tab in ('waiting', 'approved', 'rejected') else '/lyrics'
        ids = [i for i in (fields.get('id') or [])[:200] if _LYRICS_ID.match(i)]
        if decision not in ('approve', 'reject', 'withdraw'):
            self.toast(session, 'bad', 'Choose approve, reject or take back.')
            return self.redirect(back)
        if not ids:
            self.toast(session, 'bad', 'Tick at least one.')
            return self.redirect(back)
        if not self.account.persistent:
            self.toast(session, 'bad', self.account.setup_message())
            return self.redirect(back)
        error = await self.step_up(request, session, fields)
        if error:
            log.warning('a lyrics decision was refused from %s: wrong code', self.address(request))
            ctx, _ = await self.ctx(request, session, '/lyrics')
            entry = self.lyrics.find(ids[0]) if len(ids) == 1 else None
            if entry is not None and first(fields, 'from', 10) == 'review':
                return self.html(pages.lyrics_review(ctx, entry, error=error), status=401)
            return self.html(pages.lyrics_page(ctx, box=self.lyrics, tab='approved' if tab == 'approved' else 'waiting',
                                               error=error), status=401)
        partly = ''
        try:
            done = await asyncio.to_thread(self.lyrics.decide, ids, decision, self.clock())
        except lyrics.PartlyKept as exc:
            done, partly = exc.done, str(exc)
            self.lyrics_soon()
        except (lyrics.Full, lyrics.NotKept) as exc:
            self.toast(session, 'bad', f'Nothing was changed: {exc}.')
            return self.redirect(back)
        if not done:
            self.toast(session, 'info', 'Nothing to do: those were dealt with already.')
            return self.redirect(back)
        verb = {'approve': 'approved', 'reject': 'rejected', 'withdraw': 'taken back'}[decision]
        if decision != 'reject':
            # A new version of the lyrics feed: the live host builds again
            # (at most once a minute) and serves it to the apps.
            self.later(self.delivery.rebuild_soon)
        titles = ', '.join(f'{e.get("title", "")} ({e.get("artist", "")})' for e in done)
        self.account.record(f'Lyrics {verb}: {titles}' + (' (the waiting list saved later)' if partly else ''),
                            self.address(request), session.browser)
        self.flush_soon()
        if partly:
            self.toast(session, 'warn', f'{len(done)} {partly}.')
        else:
            self.toast(session, 'ok', f'{len(done)} {verb}.')
        return self.redirect(back)

    async def lyrics_submit(self, request: Request) -> Response:
        """``POST /api/lyrics`` from the hub (lyrics.py has the shape): with
        the shared token, never a session. It only adds to the queue."""

        address = self.address(request)
        slow = JSONResponse({'ok': False, 'error': 'slow down'}, status_code=429, headers={'Retry-After': '60'})
        if not self.api_limit.allow(address):
            return slow
        given = request.headers.get('authorization', '').encode('utf-8', 'replace')
        if not secrets.compare_digest(given, f'Bearer {self.settings.rooms_stats_token}'.encode('utf-8')):
            log.warning('lyrics refused from %s: not the hub’s token', address)
            return JSONResponse({'ok': False, 'error': 'token'}, status_code=401, headers={'WWW-Authenticate': 'Bearer'})
        # Only the hub's own requests count against the limit for everyone:
        # nobody without the token can use it up.
        if not self.api_all.allow('everyone'):
            return slow
        if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
            return JSONResponse({'ok': False, 'error': 'json'}, status_code=415)
        body = b''
        async for chunk in request.stream():
            body += chunk
            if len(body) > lyrics.MAX_BODY:
                return JSONResponse({'ok': False, 'error': 'too large'}, status_code=413)
        try:
            data = json.loads(body.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return JSONResponse({'ok': False, 'error': 'body', 'why': 'not JSON'}, status_code=400)
        try:
            entry = lyrics.parse(data, self.clock())
        except lyrics.LyricsError as exc:
            return JSONResponse({'ok': False, 'error': exc.field, 'why': exc.why}, status_code=400)
        await self.ensure_started()
        if not self.account.persistent:
            return JSONResponse({'ok': False, 'error': 'state', 'why': 'the owner’s state repository is not set up'},
                                status_code=503)
        try:
            lid = await asyncio.to_thread(self.lyrics.submit, entry)
        except lyrics.Full as exc:
            return JSONResponse({'ok': False, 'error': 'full', 'why': str(exc)}, status_code=503)
        except lyrics.NotKept:
            return JSONResponse({'ok': False, 'error': 'state', 'why': 'not read yet: try again in a minute'}, status_code=503)
        self.lyrics_soon()
        log.info('lyrics received for %s (%d lines)', entry['video_id'], len(entry['lines']))
        return JSONResponse({'ok': True, 'id': lid}, status_code=202)

    # --- Plain things ---------------------------------------------------------

    async def static_file(self, request: Request) -> Response:
        name = request.path_params['name']
        if name not in self.static:
            return PlainTextResponse('Not found.\n', status_code=404)
        headers = {}
        if request.query_params.get('v') == ui.ASSETS.get(name, ('',))[0]:
            headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        return Response(self.static[name], media_type=STATIC_TYPES[name], headers=headers)

    async def favicon(self, request: Request) -> Response:
        return Response(self.static['icon.svg'], media_type=STATIC_TYPES['icon.svg'])

    async def robots(self, request: Request) -> Response:
        return PlainTextResponse('User-agent: *\nDisallow: /\n')

    async def healthz(self, request: Request) -> Response:
        return PlainTextResponse('ok\n')

    async def refused(self, request: Request, exc: Exception) -> Response:
        log.warning('form refused from %s (%s)', self.address(request), exc)
        return self.html(pages.message_page(
            'Not accepted', 'That form came from somewhere else, or the page had expired. Go back, reload it and try again.',
            link='/', link_text='Back',
        ), status=403)

    async def signed_out(self, request: Request, exc: Exception) -> Response:
        token = request.cookies.get(COOKIE)
        self.sessions.end(token)
        log.warning('signed out after %d wrong codes (%s)', CODE_TRIES, self.address(request))
        self.account.record(f'Signed out after {CODE_TRIES} wrong codes', self.address(request), self.browser(request))
        self.flush_soon()
        return self.fresh_signin(None, 401, error='Signed out after three wrong codes. Nothing was changed or published.')

    async def too_large(self, request: Request, exc: Exception) -> Response:
        return self.html(pages.message_page('Too much', 'That form was far too large.', link='/', link_text='Back'), status=413)

    async def http_error(self, request: Request, exc: Exception) -> Response:
        status = exc.status_code if isinstance(exc, HTTPException) else 500
        text = {404: 'There is no such page.', 405: 'That page does not take that.'}.get(status, 'Something went wrong.')
        return self.html(pages.message_page('Not here', text, link='/', link_text='Back'), status=status)

    async def crashed(self, request: Request, exc: Exception) -> Response:
        log.error('a request failed: %s', type(exc).__name__)
        return self.html(pages.message_page('Something went wrong', 'Nothing was published.', link='/', link_text='Back'), status=500)


def otpauth(secret: str, user: str) -> str:
    from urllib.parse import quote

    issuer = 'Dannify control'
    label = quote(f'{issuer}:{user}', safe='')
    return (f'otpauth://totp/{label}?secret={secret.rstrip("=")}&issuer={quote(issuer, safe="")}'
            '&algorithm=SHA1&digits=6&period=30')


def create_app(
    settings: Settings, *, clock: Callable[[], float] = time.time, sources: Optional[Sources] = None, publisher: Any = None,
    store: Optional[StateStore] = None, background: bool = True, sleep: Callable[[float], None] = time.sleep,
    render: Optional[Render] = None,
) -> Guard:
    site = Site(settings, clock=clock, sources=sources, publisher=publisher, store=store, background=background, sleep=sleep,
                render=render)
    o = site.owner

    def change(page: str, make: Callable[..., changes.Change]) -> Callable[[Request], Awaitable[Response]]:
        return o(site.change(page, make), post=True)

    def lease(state, form, now, releases, tz):
        if first(form, 'days', 10) == 'custom':
            form = {**form, 'days': form.get('days_custom') or ['']}
        return changes.lease(state, form)

    routes = [
        Route('/healthz', site.healthz),
        Route('/robots.txt', site.robots),
        Route('/favicon.ico', site.favicon),
        Route('/static/{name}', site.static_file),
        Route('/feed/control/live.json', site.feed, methods=['GET', 'HEAD']),
        Route('/feed/control/live.json.dsig', site.feed, methods=['GET', 'HEAD']),
        Route('/feed/lyrics.json', site.lyrics_feed, methods=['GET', 'HEAD']),
        Route('/feed/lyrics.json.dsig', site.lyrics_feed, methods=['GET', 'HEAD']),
        Route('/signin', site.signin_page, methods=['GET']),
        Route('/signin', site.signin_post, methods=['POST']),
        Route('/signin/code', site.code_page, methods=['GET']),
        Route('/signin/code', site.code_post, methods=['POST']),
        Route('/signout', site.signout, methods=['POST']),
        Route('/', o(site.overview)),
        Route('/pause', o(site.form_page('pause')), methods=['GET']),
        Route('/pause', change('pause', lambda state, form, now, releases, tz: changes.pause(state, form, now, tz)), methods=['POST']),
        Route('/pause/end', change('pause', lambda state, form, now, releases, tz: changes.pause_end(state, form, now, tz)), methods=['POST']),
        Route('/pause/extend', change('pause', lambda state, form, now, releases, tz: changes.pause_extend(state, form, now)), methods=['POST']),
        Route('/resume', change('pause', lambda state, form, now, releases, tz: changes.resume(state, form, now)), methods=['POST']),
        Route('/welcome/clear', change('pause', lambda state, form, now, releases, tz: changes.clear_welcome(state)), methods=['POST']),
        Route('/parts', o(site.form_page('parts')), methods=['GET']),
        Route('/parts/off', change('parts', lambda state, form, now, releases, tz: changes.switch_off(state, form, now, tz)), methods=['POST']),
        Route('/parts/on', change('parts', lambda state, form, now, releases, tz: changes.switch_on(state, form)), methods=['POST']),
        Route('/notice', o(site.form_page('notice')), methods=['GET']),
        Route('/notice', change('notice', lambda state, form, now, releases, tz: changes.notice(state, form, now, tz)), methods=['POST']),
        Route('/notice/clear', change('notice', lambda state, form, now, releases, tz: changes.clear_notice(state)), methods=['POST']),
        Route('/updates', o(site.form_page('updates')), methods=['GET']),
        # The updates page, with that choice open.
        Route('/required', o(site.form_page('required')), methods=['GET']),
        Route('/required', change('required', lambda state, form, now, releases, tz: changes.require(state, form, releases)), methods=['POST']),
        Route('/required/clear', change('required', lambda state, form, now, releases, tz: changes.clear_required(state)), methods=['POST']),
        Route('/emergency', o(site.form_page('emergency')), methods=['GET']),
        Route('/emergency', change('emergency', lambda state, form, now, releases, tz: changes.emergency(state, form, releases)), methods=['POST']),
        Route('/emergency/clear', change('emergency', lambda state, form, now, releases, tz: changes.clear_emergency(state)), methods=['POST']),
        Route('/lease', o(site.form_page('lease')), methods=['GET']),
        Route('/lease', change('lease', lease), methods=['POST']),
        Route('/lease/built-in', change('lease', lambda state, form, now, releases, tz: changes.lease_built_in(state)), methods=['POST']),
        Route('/limits', o(site.form_page('limits')), methods=['GET']),
        Route('/limits', change('limits', lambda state, form, now, releases, tz: changes.limits(state, form)), methods=['POST']),
        Route('/limits/built-in', change('limits', lambda state, form, now, releases, tz: changes.limits_built_in(state)),
              methods=['POST']),
        Route('/resign', change('overview', lambda state, form, now, releases, tz: changes.resign(state)), methods=['POST']),
        Route('/confirm/{pid:str}', o(site.confirm_page), methods=['GET']),
        Route('/confirm/{pid:str}', o(site.confirm_post, post=True), methods=['POST']),
        Route('/confirm/{pid:str}/cancel', o(site.cancel, post=True), methods=['POST']),
        Route('/published/{version:int}', o(site.published_page), methods=['GET']),
        Route('/delivery/{version:int}/resend', o(site.resend, post=True), methods=['POST']),
        Route('/timeline', o(site.timeline_page), methods=['GET']),
        Route('/plans/{pid:str}.ics', o(site.plan_ics), methods=['GET']),
        Route('/plans/{pid:str}/run', o(site.plan_run, post=True), methods=['POST']),
        Route('/plans/{pid:str}/drop', o(site.plan_drop, post=True), methods=['POST']),
        Route('/history', o(site.history_page), methods=['GET']),
        Route('/history/restore', o(site.restore, post=True), methods=['POST']),
        Route('/account', o(site.account_page), methods=['GET']),
        Route('/account/password', o(site.password_page), methods=['GET']),
        Route('/account/password', o(site.change_password, post=True), methods=['POST']),
        Route('/account/phrase', o(site.change_phrase, post=True), methods=['POST']),
        Route('/account/username', o(site.change_username, post=True), methods=['POST']),
        Route('/account/2fa', o(site.totp_page), methods=['GET']),
        Route('/account/2fa/start', o(site.totp_start, post=True), methods=['POST']),
        Route('/account/2fa/finish', o(site.totp_finish, post=True), methods=['POST']),
        Route('/account/2fa/cancel', o(site.totp_cancel, post=True), methods=['POST']),
        Route('/account/recovery', o(site.recovery_page), methods=['GET']),
        Route('/account/recovery', o(site.recovery_new, post=True), methods=['POST']),
        Route('/account/recovery/show', o(site.recovery_show), methods=['GET']),
        Route('/account/sessions', o(site.sessions_page), methods=['GET']),
        Route('/account/sessions/end', o(site.session_end, post=True), methods=['POST']),
        Route('/account/sessions/others', o(site.sessions_others, post=True), methods=['POST']),
        Route('/account/lock', o(site.lock, post=True), methods=['POST']),
        Route('/account/unlock', o(site.unlock, post=True), methods=['POST']),
        Route('/settings', o(site.settings_page), methods=['GET']),
        Route('/settings', o(site.settings_post, post=True), methods=['POST']),
        Route('/services', o(site.services_page), methods=['GET']),
        Route('/services/{sid:str}/{action:str}', o(site.service_review), methods=['GET']),
        Route('/services/{sid:str}/{action:str}', o(site.service_act, post=True), methods=['POST']),
        Route('/lyrics', o(site.lyrics_page), methods=['GET']),
        Route('/lyrics/decide', o(site.lyrics_decide, post=True), methods=['POST']),
        Route('/lyrics/{lid:str}', o(site.lyrics_one), methods=['GET']),
        Route('/api/lyrics', site.lyrics_submit, methods=['POST']),
        Route('/api/status', o(site.api_status), methods=['GET']),
        Route('/api/fragment/{name:str}', o(site.api_fragment), methods=['GET']),
        Route('/api/delivery/{version:int}', o(site.api_delivery), methods=['GET']),
    ]

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        # Read the owner's state and learn the newest file at once, without
        # holding up the start: the first visitor finds it done.
        task = asyncio.ensure_future(site.ensure_started())
        yield
        task.cancel()
        # Lyrics still in memory: saved before the site stops (Render's
        # free plan stops it when unused).
        try:
            await asyncio.to_thread(site.lyrics.flush)
        except Exception as exc:  # noqa: BLE001
            log.warning('lyrics not saved as the site stopped: %s', type(exc).__name__)

    app = Starlette(routes=routes, lifespan=lifespan, exception_handlers={
        Refused: site.refused,
        TooLarge: site.too_large,
        SignedOut: site.signed_out,
        HTTPException: site.http_error,
        Exception: site.crashed,
    })
    guard = Guard(app, settings)
    guard.site = site  # type: ignore[attr-defined]
    return guard
