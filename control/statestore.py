"""The owner's account and records, kept between restarts in a private git
repository (STATE_REPO), sealed with AES-256-GCM under STATE_KEY.

Render's free plan keeps no disk, so the environment is only the starting
state; once the owner changes their password, their two-factor secret or
anything else, it is written here first, and only then used. Nothing is
ever kept only in memory: when the repository cannot be written, the change
is refused.

Each file is a small JSON envelope:

    {"format": "dannify-owner-state", "v": 1, "name": "owner.json",
     "rev": 7, "saved_at": 1800000000, "nonce": "<base64>", "sealed": "<base64>"}

``sealed`` is the AES-GCM encryption of the file's JSON, its tag included,
with ``format``, ``v``, ``name`` and ``rev`` bound in as associated data: a
file cannot be moved to another name, edited, or given another revision
without the key. ``rev`` goes up by one on every save, and a save is made
only on top of the revision it read (git refuses a push that is not), so
two saves never overwrite each other unseen. Within a process an older
revision is never taken after a newer one.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import re
from typing import Any, Callable, Optional, Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .gitops import Git, GitError

log = logging.getLogger('control')

FORMAT = 'dannify-owner-state'
FORMAT_VERSION = 1
FILES = ('owner.json', 'activity.json', 'plans.json', 'history.json', 'lyrics.json', 'approved.json')
MAX_FILE = 2 * 1024 * 1024
_NAME = re.compile(r'^[a-z]+\.json$')


class StateError(Exception):
    """The state could not be read or written; said without any secret."""


class Stale(StateError):
    """The file changed since it was read: nothing was written."""


def _aad(name: str, rev: int) -> bytes:
    return f'{FORMAT}\n{FORMAT_VERSION}\n{name}\n{rev}'.encode('utf-8')


def seal(key: bytes, name: str, rev: int, data: Any, now: float) -> bytes:
    if not _NAME.match(name) or not isinstance(rev, int) or rev < 1:
        raise ValueError('bad name or revision')
    nonce = os.urandom(12)
    plain = json.dumps(data, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode('utf-8')
    sealed = AESGCM(key).encrypt(nonce, plain, _aad(name, rev))
    envelope = {
        'format': FORMAT, 'v': FORMAT_VERSION, 'name': name, 'rev': rev, 'saved_at': int(now),
        'nonce': base64.b64encode(nonce).decode('ascii'), 'sealed': base64.b64encode(sealed).decode('ascii'),
    }
    return (json.dumps(envelope, indent=2) + '\n').encode('utf-8')


def rev_of(raw: bytes) -> int:
    """The revision an envelope says it is (not checked: unseal checks)."""

    try:
        rev = json.loads(raw.decode('utf-8')).get('rev')
    except (ValueError, UnicodeDecodeError, AttributeError):
        return 0
    return rev if isinstance(rev, int) and not isinstance(rev, bool) and rev > 0 else 0


def unseal(key: bytes, name: str, raw: bytes) -> tuple[int, Any]:
    """(rev, data) of a sealed file, or StateError when it is not one this
    key sealed under this name."""

    try:
        envelope = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise StateError(f'{name} is not a state file') from None
    if not isinstance(envelope, dict) or envelope.get('format') != FORMAT or envelope.get('v') != FORMAT_VERSION:
        raise StateError(f'{name} is not a state file this site reads')
    rev = envelope.get('rev')
    if envelope.get('name') != name or not isinstance(rev, int) or isinstance(rev, bool) or rev < 1:
        raise StateError(f'{name} is not a state file this site reads')
    try:
        nonce = base64.b64decode(str(envelope.get('nonce') or ''), validate=True)
        sealed = base64.b64decode(str(envelope.get('sealed') or ''), validate=True)
    except (binascii.Error, ValueError):
        raise StateError(f'{name} is damaged') from None
    if len(nonce) != 12:
        raise StateError(f'{name} is damaged')
    try:
        plain = AESGCM(key).decrypt(nonce, sealed, _aad(name, rev))
    except InvalidTag:
        raise StateError(f'{name} could not be opened with STATE_KEY (another key, or changed by someone)') from None
    try:
        return rev, json.loads(plain.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise StateError(f'{name} is damaged') from None


class Backend(Protocol):
    def read(self) -> dict[str, bytes]: ...

    def update(self, name: str, make: Callable[[Optional[bytes]], bytes], message: str) -> None: ...


class GitBackend:
    """The files on one branch of the private repository, over SSH."""

    def __init__(self, deploy_key: str, repo: str, branch: str, *, commit_name: str, commit_email: str,
                 remote_url: Optional[str] = None, git: str = 'git') -> None:
        self.branch = branch
        self.git = Git(deploy_key, remote_url or f'git@github.com:{repo}.git', name='state',
                       commit_name=commit_name, commit_email=commit_email, git=git)

    def close(self) -> None:
        self.git.close()

    def read(self) -> dict[str, bytes]:
        with self.git.lock:
            try:
                head = self.git.fetch(self.branch, depth=1)
                if not head:
                    return {}
                found = self.git.blobs([f'{head}:{name}' for name in FILES], MAX_FILE)
            except GitError as exc:
                raise StateError(str(exc)) from None
        return {name: found[f'{head}:{name}'] for name in FILES if f'{head}:{name}' in found}

    def update(self, name: str, make: Callable[[Optional[bytes]], bytes], message: str) -> None:
        with self.git.lock:
            for attempt in range(2):
                try:
                    head = self.git.fetch(self.branch, depth=1)
                    current = self.git.blobs([f'{head}:{name}'], MAX_FILE).get(f'{head}:{name}') if head else None
                    data = make(current)
                    commit = self.git.commit(head, {name: data}, message)
                    self.git.push(commit, self.branch)
                    return
                except GitError as exc:
                    if str(exc) == 'moved' and attempt == 0:
                        continue  # another file was saved at that moment: look again
                    raise StateError(str(exc)) from None


class MemoryBackend:
    """For tests: the repository is a dict."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.writes: list[tuple[str, str]] = []
        self.fail: Optional[str] = None

    def read(self) -> dict[str, bytes]:
        if self.fail:
            raise StateError(self.fail)
        return dict(self.files)

    def update(self, name: str, make: Callable[[Optional[bytes]], bytes], message: str) -> None:
        if self.fail:
            raise StateError(self.fail)
        self.files[name] = make(self.files.get(name))
        self.writes.append((name, message))


class StateStore:
    def __init__(self, key: bytes, backend: Backend, clock: Callable[[], float]) -> None:
        if len(key) != 32:
            raise ValueError('STATE_KEY must be 32 bytes')
        self._key = key
        self.backend = backend
        self.clock = clock
        # The newest revision of each file seen in this process.
        self.seen: dict[str, int] = {}

    def __repr__(self) -> str:
        return 'StateStore(hidden)'

    def load(self) -> dict[str, tuple[int, Any]]:
        """Every file there: name -> (rev, data)."""

        out = {}
        for name, raw in self.backend.read().items():
            rev, data = unseal(self._key, name, raw)
            if rev < self.seen.get(name, 0):
                raise StateError(f'{name} went back to an older revision: someone put an old one back')
            self.seen[name] = rev
            out[name] = (rev, data)
        return out

    def save(self, name: str, data: Any, expected_rev: int, message: str) -> int:
        """Write *data* as the next revision of *name*, only on top of
        *expected_rev* (0: the file is not there yet). The new revision.
        Stale when someone else saved it meanwhile."""

        if name not in FILES:
            raise ValueError('unknown state file')
        made: dict[str, int] = {}

        def make(current: Optional[bytes]) -> bytes:
            now_rev = 0
            if current:
                now_rev, _ = unseal(self._key, name, current)
            if now_rev != expected_rev:
                raise Stale(f'{name} changed meanwhile')
            made['rev'] = now_rev + 1
            return seal(self._key, name, now_rev + 1, data, self.clock())

        self.backend.update(name, make, message)
        self.seen[name] = made['rev']
        return made['rev']

    def current_all(self, names: tuple[str, ...]) -> dict[str, tuple[int, Any]]:
        """(rev, data) of each of *names* as they are now, from one read;
        (0, None) for one not there."""

        found = self.backend.read()
        out = {}
        for name in names:
            raw = found.get(name)
            out[name] = unseal(self._key, name, raw) if raw else (0, None)
        return out

    def current(self, name: str) -> tuple[int, Any]:
        """(rev, data) of one file as it is now, (0, None) when not there."""

        raw = self.backend.read().get(name)
        if not raw:
            return 0, None
        return unseal(self._key, name, raw)
