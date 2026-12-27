"""The locks on the door.

* Secrets kept only as scrypt hashes, compared in constant time.
* One-time codes (TOTP, RFC 6238: SHA-1, 30 seconds, one step either side),
  each of which works once.
* Limits on wrong tries: per address, and for everyone at once.
* Sessions kept on the server; the browser holds only a random id.

Everything takes the time from a clock passed in, so tests can move it.
Nothing here logs or returns a secret.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import ipaddress
import re
import secrets
import struct
import threading
import unicodedata
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

Clock = Callable[[], float]

# ---------------------------------------------------------------------------
# Secrets kept as scrypt hashes
# ---------------------------------------------------------------------------

SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_LEN = 32
SALT_LEN = 16
# n=2**15 with r=8 needs 32 MiB, exactly OpenSSL's default ceiling: room
# above it, or every check fails.
_MAXMEM = 64 * 1024 * 1024
_HASH = re.compile(r'^scrypt:(\d+):(\d+):(\d+):((?:[0-9a-f]{2}){16,64}):([0-9a-f]{64})$')


@dataclass(frozen=True, repr=False, eq=False)
class ScryptHash:
    salt: bytes
    key: bytes

    def __repr__(self) -> str:
        return 'ScryptHash(hidden)'


def normalize(secret: str, phrase: bool = False) -> str:
    """The same secret, typed on any keyboard: Unicode in one form; and for
    a phrase, the spaces between its words not counted."""

    text = unicodedata.normalize('NFC', str(secret or ''))
    if phrase:
        text = ' '.join(text.split())
    return text


def _derive(secret: str, salt: bytes, phrase: bool) -> bytes:
    return hashlib.scrypt(
        normalize(secret, phrase).encode('utf-8'),
        salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, maxmem=_MAXMEM, dklen=SCRYPT_LEN,
    )


def hash_secret(secret: str, phrase: bool = False) -> str:
    """``scrypt:N:r:p:<salt hex>:<hash hex>``, with a new random salt."""

    salt = secrets.token_bytes(SALT_LEN)
    return f'scrypt:{SCRYPT_N}:{SCRYPT_R}:{SCRYPT_P}:{salt.hex()}:{_derive(secret, salt, phrase).hex()}'


def parse_hash(text: str) -> ScryptHash:
    found = _HASH.match(str(text or '').strip().lower())
    if not found or (int(found[1]), int(found[2]), int(found[3])) != (SCRYPT_N, SCRYPT_R, SCRYPT_P):
        raise ValueError('not a hash made by make_owner.py')
    return ScryptHash(bytes.fromhex(found[4]), bytes.fromhex(found[5]))


def check_secret(secret: str, stored: ScryptHash, phrase: bool = False) -> bool:
    return hmac.compare_digest(_derive(secret, stored.salt, phrase), stored.key)


def same_text(typed: str, expected: str) -> bool:
    """Constant time whatever the lengths: both are hashed first."""

    a = hashlib.sha256(normalize(typed).encode('utf-8')).digest()
    b = hashlib.sha256(normalize(expected).encode('utf-8')).digest()
    return hmac.compare_digest(a, b)


# ---------------------------------------------------------------------------
# One-time codes (RFC 6238)
# ---------------------------------------------------------------------------

TOTP_STEP = 30
TOTP_DIGITS = 6
_B32 = re.compile(r'^[A-Z2-7]+=*$')


def parse_totp_secret(text: str) -> bytes:
    """A base32 secret as authenticator apps show it (spaces, any case and
    missing padding allowed): at least 128 bits."""

    cleaned = ''.join(str(text or '').split()).replace('-', '').upper()
    if not cleaned or not _B32.match(cleaned):
        raise ValueError('not base32')
    cleaned = cleaned.rstrip('=')
    try:
        secret = base64.b32decode(cleaned + '=' * (-len(cleaned) % 8))
    except (binascii.Error, ValueError):
        raise ValueError('not base32') from None
    if len(secret) < 16:
        raise ValueError('shorter than 128 bits')
    return secret


def new_totp_secret() -> str:
    """160 random bits, as RFC 4226 recommends, in base32."""

    return base64.b32encode(secrets.token_bytes(20)).decode('ascii')


def totp(secret: bytes, counter: int, digits: int = TOTP_DIGITS) -> str:
    mac = hmac.new(secret, struct.pack('>Q', counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    number = struct.unpack('>I', mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


class OneTimeCodes:
    """Checks the owner's codes. A code is taken for the time step it
    belongs to, and no code from that step or an earlier one is taken
    again: a code seen over a shoulder or in a log is already spent."""

    def __init__(self, secret: bytes, clock: Clock, step: int = TOTP_STEP, drift: int = 1) -> None:
        self._secret = secret
        self._clock = clock
        self._step = step
        self._drift = drift
        self._lock = threading.Lock()
        # Codes shown before this process started may have been used, and
        # nothing about that was kept: none of them is taken. (After a
        # restart the owner waits at most one step for a new code.)
        self._used = int(clock() // step)

    def __repr__(self) -> str:
        return 'OneTimeCodes(hidden)'

    def _matches(self, secret: bytes, code: str) -> list[int]:
        typed = ''.join(str(code or '').split())
        if len(typed) != TOTP_DIGITS or not typed.isascii() or not typed.isdigit():
            return []
        now = int(self._clock() // self._step)
        # Every step in the window is compared, matching or not.
        return [
            counter for counter in range(now - self._drift, now + self._drift + 1)
            if hmac.compare_digest(totp(secret, counter), typed)
        ]

    def check(self, code: str) -> bool:
        return self.check_new(self._secret, code)

    def check_new(self, secret: bytes, code: str) -> bool:
        """Whether *code* is right for *secret* (the one in use, or a new
        one not yet in use). Either way the code is then spent."""

        matches = self._matches(secret, code)
        with self._lock:
            fresh = [counter for counter in matches if counter > self._used]
            if not fresh:
                return False
            self._used = max(fresh)
            return True

    def replace(self, secret: bytes) -> None:
        """Use *secret* from now on. Codes of steps already used stay spent."""

        with self._lock:
            self._secret = secret
            self._used = max(self._used, int(self._clock() // self._step))


# ---------------------------------------------------------------------------
# Recovery codes: each works once, instead of a one-time code
# ---------------------------------------------------------------------------

RECOVERY_COUNT = 10
# No 0/O, 1/I/L or U: nothing to confuse when it is typed from paper.
RECOVERY_ALPHABET = '23456789ABCDEFGHJKMNPQRSTVWXYZ'
RECOVERY_LENGTH = 12
_RECOVERY = re.compile(rf'^([0-9])([{RECOVERY_ALPHABET}]{{{RECOVERY_LENGTH}}})$')


def new_recovery_codes() -> list[str]:
    """Ten codes, '1-K7QM-2XPD-9RTA' ... '0-...': the first digit says which
    one it is (not secret); the twelve letters after it are about 59 bits."""

    out = []
    for index in range(RECOVERY_COUNT):
        body = ''.join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_LENGTH))
        out.append(f'{(index + 1) % 10}-{body[:4]}-{body[4:8]}-{body[8:]}')
    return out


def parse_recovery(text: str) -> Optional[tuple[int, str]]:
    """(which, the code as kept) from what was typed, or None."""

    cleaned = re.sub(r'[\s\-_.·]', '', str(text or '')[:64]).upper()
    found = _RECOVERY.match(cleaned)
    if not found:
        return None
    return int(found[1]), found[1] + found[2]


# ---------------------------------------------------------------------------
# Limits on wrong tries
# ---------------------------------------------------------------------------


@dataclass
class _Record:
    failures: deque = field(default_factory=deque)
    strikes: int = 0
    until: float = 0.0
    last: float = 0.0


class Limiter:
    """Per address: PER_ADDRESS wrong tries within WINDOW and that address
    waits, FIRST_LOCK the first time, twice as long each time after (up to
    LONGEST_LOCK), forgiven after FORGIVE without a wrong try. For everyone:
    EVERYONE wrong tries within an hour, from wherever, and nobody can sign
    in for EVERYONE_LOCK. It is a one-owner site: a crowd of wrong tries is
    never the owner."""

    PER_ADDRESS = 5
    WINDOW = 15 * 60
    FIRST_LOCK = 15 * 60
    LONGEST_LOCK = 24 * 3600
    FORGIVE = 24 * 3600
    EVERYONE = 20
    EVERYONE_WINDOW = 3600
    EVERYONE_LOCK = 3600
    MAX_ADDRESSES = 10_000

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._by_address: dict[str, _Record] = {}
        self._everyone: deque[float] = deque()
        self._everyone_until = 0.0

    def locked(self, address: str) -> Optional[tuple[str, float]]:
        """('everyone' or 'address', until when), or None."""

        now = self._clock()
        with self._lock:
            if self._everyone_until > now:
                return 'everyone', self._everyone_until
            record = self._by_address.get(address)
            if record is not None and record.until > now:
                return 'address', record.until
        return None

    def failed(self, address: str) -> int:
        """Count a wrong try; how many this address has in the window now."""

        now = self._clock()
        with self._lock:
            self._prune(now)
            record = self._by_address.setdefault(address, _Record())
            if record.last and now - record.last > self.FORGIVE:
                record.strikes = 0
            record.last = now
            while record.failures and record.failures[0] <= now - self.WINDOW:
                record.failures.popleft()
            record.failures.append(now)
            count = len(record.failures)
            if count >= self.PER_ADDRESS:
                record.strikes = min(record.strikes + 1, 16)
                record.until = now + min(self.FIRST_LOCK * 2 ** (record.strikes - 1), self.LONGEST_LOCK)
                record.failures.clear()
            while self._everyone and self._everyone[0] <= now - self.EVERYONE_WINDOW:
                self._everyone.popleft()
            self._everyone.append(now)
            if len(self._everyone) >= self.EVERYONE:
                self._everyone_until = now + self.EVERYONE_LOCK
                self._everyone.clear()
            return count

    def succeeded(self, address: str) -> None:
        with self._lock:
            self._by_address.pop(address, None)

    def _prune(self, now: float) -> None:
        if len(self._by_address) < self.MAX_ADDRESSES:
            return
        for address, record in list(self._by_address.items()):
            if record.until <= now and (not record.last or now - record.last > self.WINDOW):
                del self._by_address[address]
        if len(self._by_address) >= self.MAX_ADDRESSES:
            # Still full: the oldest go, locks and all. (The lock for
            # everyone still holds the line.)
            for address, _ in sorted(self._by_address.items(), key=lambda item: item[1].last)[: self.MAX_ADDRESSES // 10]:
                del self._by_address[address]


# ---------------------------------------------------------------------------
# Sessions, kept on the server
# ---------------------------------------------------------------------------

VISITOR = 'visitor'  # on the sign-in page: only a CSRF token
PASSWORD = 'password'  # passed the first step, waiting for a code
OWNER = 'owner'  # signed in

_TOKEN = re.compile(r'^[A-Za-z0-9_-]{43}$')


@dataclass(repr=False, eq=False)
class Session:
    stage: str
    csrf: str
    created: float
    seen: float
    code_failures: int = 0
    data: dict[str, Any] = field(default_factory=dict)
    # Shown to the owner (never the cookie): which session this is.
    handle: str = ''
    address: str = ''
    browser: str = ''

    def __repr__(self) -> str:
        return f'Session({self.stage})'


class Sessions:
    """Session ids are 32 random bytes; only their SHA-256 is kept here, so
    nothing in memory can be replayed as a cookie. The owner's session ends
    after IDLE without a request, LONGEST after it began, at sign-out, or
    when the owner ends it from another one; at most MAX_OWNER at a time (a
    new one ends the least recently used)."""

    IDLE = 15 * 60
    LONGEST = 8 * 3600
    PASSWORD_FOR = 5 * 60
    VISITOR_FOR = 30 * 60
    MAX = 1000
    MAX_OWNER = 5

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._items: dict[str, Session] = {}

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(token.encode('ascii')).hexdigest()

    def _expired(self, session: Session, now: float) -> bool:
        if session.stage == OWNER:
            return now - session.seen > self.IDLE or now - session.created > self.LONGEST
        if session.stage == PASSWORD:
            return now - session.created > self.PASSWORD_FOR
        return now - session.created > self.VISITOR_FOR

    def _sweep(self, now: float) -> None:
        for key, session in list(self._items.items()):
            if self._expired(session, now):
                del self._items[key]
        if len(self._items) >= self.MAX:
            others = sorted(
                ((key, s) for key, s in self._items.items() if s.stage != OWNER), key=lambda item: item[1].created,
            )
            for key, _ in others[: len(self._items) - self.MAX + 1]:
                del self._items[key]

    def new(self, stage: str, address: str = '', browser: str = '') -> tuple[str, Session]:
        now = self._clock()
        token = secrets.token_urlsafe(32)
        session = Session(
            stage=stage, csrf=secrets.token_urlsafe(32), created=now, seen=now,
            handle=secrets.token_hex(6), address=address[:64], browser=browser[:80],
        )
        with self._lock:
            self._sweep(now)
            if stage == OWNER:
                owners = sorted(
                    ((key, s) for key, s in self._items.items() if s.stage == OWNER), key=lambda item: item[1].seen,
                )
                for key, _ in owners[: max(0, len(owners) - self.MAX_OWNER + 1)]:
                    del self._items[key]
            self._items[self._key(token)] = session
        return token, session

    def owners(self) -> list[Session]:
        """The owner's sessions now, the most recently used first."""

        now = self._clock()
        with self._lock:
            live = [s for s in self._items.values() if s.stage == OWNER and not self._expired(s, now)]
        return sorted(live, key=lambda s: -s.seen)

    def end_handle(self, handle: str) -> bool:
        handle = str(handle or '')
        with self._lock:
            for key, session in list(self._items.items()):
                if session.stage == OWNER and secrets.compare_digest(session.handle, handle):
                    del self._items[key]
                    return True
        return False

    def end_others(self, keep: Optional[Session]) -> int:
        """End every owner session but *keep*, and every half-done sign-in:
        how many of the owner's ended."""

        ended = 0
        with self._lock:
            for key, session in list(self._items.items()):
                if session is keep:
                    continue
                if session.stage in (OWNER, PASSWORD):
                    ended += session.stage == OWNER
                    del self._items[key]
        return ended

    def get(self, token: Optional[str]) -> Optional[Session]:
        if not token or not _TOKEN.match(token):
            return None
        now = self._clock()
        key = self._key(token)
        with self._lock:
            session = self._items.get(key)
            if session is None:
                return None
            if self._expired(session, now):
                del self._items[key]
                return None
            session.seen = now
            return session

    def end(self, token: Optional[str]) -> None:
        if token and _TOKEN.match(token):
            with self._lock:
                self._items.pop(self._key(token), None)

    def rotate(self, token: Optional[str], stage: str, address: str = '', browser: str = '') -> tuple[str, Session]:
        """A new id (and CSRF token) for the next stage; the old id is gone."""

        self.end(token)
        return self.new(stage, address, browser)

    def renew(self, token: Optional[str], session: Session) -> str:
        """A new id and CSRF token for the same session (after the password
        or the two-factor secret changed)."""

        new_token = secrets.token_urlsafe(32)
        with self._lock:
            if token and _TOKEN.match(token):
                self._items.pop(self._key(token), None)
            session.csrf = secrets.token_urlsafe(32)
            self._items[self._key(new_token)] = session
        return new_token

    def count(self) -> int:
        with self._lock:
            return len(self._items)


# ---------------------------------------------------------------------------
# Public addresses: how often one address may ask
# ---------------------------------------------------------------------------


class RateLimit:
    """At most *limit* requests per *window* seconds from one address."""

    MAX_ADDRESSES = 5000

    def __init__(self, clock: Clock, limit: int, window: float) -> None:
        self._clock = clock
        self.limit = limit
        self.window = window
        self._lock = threading.Lock()
        self._seen: dict[str, deque] = {}

    def allow(self, address: str) -> bool:
        now = self._clock()
        with self._lock:
            if len(self._seen) >= self.MAX_ADDRESSES:
                for key, times in list(self._seen.items()):
                    if not times or times[-1] <= now - self.window:
                        del self._seen[key]
                if len(self._seen) >= self.MAX_ADDRESSES:
                    self._seen.clear()
            times = self._seen.setdefault(address, deque())
            while times and times[0] <= now - self.window:
                times.popleft()
            if len(times) >= self.limit:
                return False
            times.append(now)
            return True


# The proxies a request passes on its way to the site: Cloudflare in front of
# Render (www.cloudflare.com/ips), and Render's own, on private addresses.
_PROXIES = tuple(ipaddress.ip_network(net) for net in (
    '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10', '127.0.0.0/8', '169.254.0.0/16',
    '::1/128', 'fc00::/7', 'fe80::/10',
    '173.245.48.0/20', '103.21.244.0/22', '103.22.200.0/22', '103.31.4.0/22', '141.101.64.0/18',
    '108.162.192.0/18', '190.93.240.0/20', '188.114.96.0/20', '197.234.240.0/22', '198.41.128.0/17',
    '162.158.0.0/15', '104.16.0.0/13', '104.24.0.0/14', '172.64.0.0/13', '131.0.72.0/22',
    '2400:cb00::/32', '2606:4700::/32', '2803:f800::/32', '2405:b500::/32', '2405:8100::/32',
    '2a06:98c0::/29', '2c0f:f248::/32',
))


def client_address(forwarded: str, peer: str) -> str:
    """Who is asking: the right-most address in X-Forwarded-For (and the
    connection itself) that is not one of the proxies on the way. Each proxy
    adds the address it was reached from, so whatever the client wrote in the
    header itself sits to the left of its own address and is never reached.
    With none, the connection's own address.

    Taking a fixed place from the right named Render's own proxy (10.x) as
    everyone's address: every visitor shared one count of wrong tries."""

    hops = [part.strip() for part in str(forwarded or '').split(',') if part.strip()][-20:]
    for i, text in enumerate(reversed([*hops, peer])):
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            if i == 0:
                continue  # a connection with no address of its own (a test's)
            break
        if not any(address in net for net in _PROXIES if net.version == address.version):
            return str(address)
    return peer or 'unknown'


_BROWSERS = (
    ('Edg/', 'Edge'), ('OPR/', 'Opera'), ('SamsungBrowser/', 'Samsung Internet'), ('Firefox/', 'Firefox'),
    ('CriOS/', 'Chrome'), ('Chrome/', 'Chrome'), ('Safari/', 'Safari'),
)
_SYSTEMS = (
    ('Android', 'Android'), ('iPhone', 'iPhone'), ('iPad', 'iPad'), ('Windows', 'Windows'), ('Mac OS X', 'macOS'),
    ('CrOS', 'ChromeOS'), ('Linux', 'Linux'),
)


def browser_name(user_agent: str) -> str:
    """'Chrome on Android' from a User-Agent: only that much is kept."""

    text = str(user_agent or '')[:512]
    browser = next((name for mark, name in _BROWSERS if mark in text), '')
    system = next((name for mark, name in _SYSTEMS if mark in text), '')
    if browser and system:
        return f'{browser} on {system}'
    return browser or system or ('A script or tool' if text else 'Unknown browser')
