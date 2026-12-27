"""The owner's account: who may sign in and how, and what the owner has
done.

It starts from the environment (OWNER_USER, OWNER_PASS_HASH,
OWNER_PHRASE_HASH, OWNER_TOTP_SECRET). With a state repository
(statestore.py) every change is saved there first and used only once it is
saved; from then on what is saved overrides the environment. Without one,
the account pages show everything and change nothing: a change kept only in
memory would be undone, silently, by the next restart.

Kept in the state repository, each file sealed:

* owner.json: the username, the password's and the phrase's scrypt hashes,
  the one-time-code secret, the recovery codes' scrypt hashes (each marked
  when used), the site lock, and when each was last changed.
* activity.json: every sign-in (time, address, browser, result) and every
  change (what, time, address, browser). Never what was typed.
* plans.json: changes set for a time, which the owner publishes then.
* history.json: every control file this site published (it is public
  anyway), so the history does not depend on the public repository.

lyrics.json and approved.json are there too, but kept by lyrics.py, apart
from the account and under a lock of its own.
"""

from __future__ import annotations

import base64
import copy
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Optional

from . import security
from .config import Settings
from .statestore import StateError, StateStore, Stale

log = logging.getLogger('control')

OWNER = 'owner.json'
ACTIVITY = 'activity.json'
PLANS = 'plans.json'
HISTORY = 'history.json'

MIN_PASSWORD = 12
MIN_PHRASE = 16
_NAME = re.compile(r'^[^\x00-\x1f\x7f<>]{1,64}$')
_HASH = re.compile(r'^scrypt:\d+:\d+:\d+:[0-9a-f]+:[0-9a-f]{64}$')
_B32 = re.compile(r'^[A-Z2-7]{26,128}$')
_LOCK_CODE = re.compile(r'^[A-Z2-7]{8,32}$')
COMMON = {
    'password1234', 'password12345', 'qwertyuiop12', '123456789012', 'iloveyou1234', 'administrator',
    'letmein12345', 'welcome12345', 'passwordpassword', 'dannify12345', 'dannifycontrol',
}


class AccountError(Exception):
    """Said to the owner: why the change was not made."""


@dataclass
class Creds:
    user: str
    pass_hash: str
    phrase_hash: str
    totp: str
    since: dict[str, float] = field(default_factory=dict)
    recovery: list[dict[str, Any]] = field(default_factory=list)
    lock: Optional[dict[str, Any]] = None
    saved: bool = False

    def __repr__(self) -> str:
        return 'Creds(hidden)'

    @property
    def totp_bytes(self) -> bytes:
        return security.parse_totp_secret(self.totp)

    def to_doc(self) -> dict[str, Any]:
        return {
            'user': self.user, 'pass_hash': self.pass_hash, 'phrase_hash': self.phrase_hash, 'totp': self.totp,
            'since': dict(self.since), 'recovery': copy.deepcopy(self.recovery), 'lock': copy.deepcopy(self.lock),
        }

    @classmethod
    def from_doc(cls, doc: Any) -> 'Creds':
        """Checked as strictly as the environment is."""

        if not isinstance(doc, dict):
            raise ValueError('owner.json is not an object')
        user, pass_hash, phrase_hash, totp = (doc.get(k) for k in ('user', 'pass_hash', 'phrase_hash', 'totp'))
        if not isinstance(user, str) or not _NAME.match(user):
            raise ValueError('owner.json: username')
        for value in (pass_hash, phrase_hash):
            if not isinstance(value, str) or not _HASH.match(value):
                raise ValueError('owner.json: hash')
            security.parse_hash(value)
        if not isinstance(totp, str) or not _B32.match(totp):
            raise ValueError('owner.json: one-time-code secret')
        security.parse_totp_secret(totp)
        since = {str(k): float(v) for k, v in (doc.get('since') or {}).items()
                 if isinstance(v, (int, float)) and not isinstance(v, bool)}
        recovery = []
        for item in doc.get('recovery') or []:
            if not isinstance(item, dict) or not isinstance(item.get('i'), int) or not isinstance(item.get('h'), str):
                raise ValueError('owner.json: recovery code')
            security.parse_hash(item['h'])
            used = item.get('used')
            recovery.append({'i': item['i'], 'h': item['h'], 'used': float(used) if isinstance(used, (int, float)) else None})
        lock = doc.get('lock')
        if lock is not None:
            if not isinstance(lock, dict) or not isinstance(lock.get('code'), str) or not _LOCK_CODE.match(lock['code']):
                raise ValueError('owner.json: lock')
            until = lock.get('until')
            lock = {
                'code': lock['code'], 'since': float(lock.get('since') or 0),
                'until': float(until) if isinstance(until, (int, float)) and not isinstance(until, bool) else None,
            }
        return cls(user, pass_hash, phrase_hash, totp, since, recovery, lock, saved=True)


def _hash_text(stored: security.ScryptHash) -> str:
    return (f'scrypt:{security.SCRYPT_N}:{security.SCRYPT_R}:{security.SCRYPT_P}:'
            f'{stored.salt.hex()}:{stored.key.hex()}')


class Account:
    MAX_SIGNINS = 150
    MAX_AUDIT = 300
    MAX_PLANS = 30
    MAX_HISTORY = 120
    RETRY = 20

    def __init__(self, settings: Settings, store: Optional[StateStore], clock: Callable[[], float] = time.time) -> None:
        self.settings = settings
        self.store = store
        self.clock = clock
        self.creds = Creds(
            user=settings.owner_user, pass_hash=_hash_text(settings.pass_hash),
            phrase_hash=_hash_text(settings.phrase_hash),
            totp=base64.b32encode(settings.totp_secret).decode('ascii').rstrip('='),
        )
        self.codes = security.OneTimeCodes(settings.totp_secret, clock)
        self.status = 'env' if store is None else 'loading'
        self.problem = ''
        self.loaded_at = 0.0
        self.signins: list[dict[str, Any]] = []
        self.audit: list[dict[str, Any]] = []
        self.plans: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []
        self.revs = {OWNER: 0, ACTIVITY: 0, PLANS: 0, HISTORY: 0}
        self._last_try = -1e9
        self._lock = threading.RLock()
        self.activity_dirty = False
        self.history_dirty = False
        self.activity_saved = 0.0

    def __repr__(self) -> str:
        return f'Account({self.status})'

    # --- Where it is kept ------------------------------------------------------

    @property
    def persistent(self) -> bool:
        return self.store is not None and self.status == 'ready'

    def where(self) -> str:
        """One plain sentence: where the account lives."""

        repo = self.settings.state_repo
        if self.store is None:
            return 'The environment variables (OWNER_*) on Render: nothing you change here could be kept.'
        if self.status == 'ready':
            if self.creds.saved:
                return f'{repo} (private), sealed with STATE_KEY. The OWNER_* environment values are no longer used.'
            return f'The environment variables (OWNER_*) for now; your first change is saved in {repo} and used from then on.'
        return f'{repo}, which could not be read just now.'

    def setup_message(self) -> str:
        """Why changes are off, and the one step that turns them on."""

        s = self.settings
        if self.store is None:
            missing = ' and '.join(s.state_missing)
            return (
                f'Account changes are off: {missing} {"is" if len(s.state_missing) == 1 else "are"} not set, so a change '
                'could not be kept (Render keeps no disk, and a restart would silently undo it). One step turns them on: '
                f'run python -m control.make_owner --state, put the STATE_KEY and STATE_DEPLOY_KEY it prints on Render, and '
                f'add the deploy key’s public half to {s.state_repo} (private, Settings → Deploy keys, write access).'
            )
        if self.status != 'ready':
            return (
                f'Account changes are off: {s.state_repo} could not be read ({self.problem or "no answer yet"}). '
                f'Check that the repository exists, is private, and has the STATE_DEPLOY_KEY’s public half with write '
                'access; it is tried again every 20 seconds.'
            )
        return ''

    def load(self) -> bool:
        """Read the state repository (in a thread). Whether it worked."""

        if self.store is None:
            return True
        with self._lock:
            self._last_try = self.clock()
            try:
                docs = self.store.load()
                creds = self.creds
                if OWNER in docs:
                    creds = Creds.from_doc(docs[OWNER][1])
                activity = docs.get(ACTIVITY, (0, {}))[1] or {}
                plans = docs.get(PLANS, (0, {}))[1] or {}
                history = docs.get(HISTORY, (0, {}))[1] or {}
            except (StateError, ValueError, TypeError) as exc:
                self.status = 'error'
                self.problem = str(exc)[:200] if isinstance(exc, StateError) else 'a file there is not one this site wrote'
                log.warning('owner state not read: %s', self.problem)
                return False
            changed_secret = creds.totp != self.creds.totp
            self.creds = creds
            if changed_secret:
                self.codes.replace(creds.totp_bytes)
            for name in (OWNER, ACTIVITY, PLANS, HISTORY):
                self.revs[name] = docs[name][0] if name in docs else 0
            self.signins = _records(activity.get('signins'), self.MAX_SIGNINS) + self.signins
            self.audit = _records(activity.get('audit'), self.MAX_AUDIT) + self.audit
            self.signins.sort(key=lambda e: e.get('t', 0))
            self.audit.sort(key=lambda e: e.get('t', 0))
            self.plans = [p for p in plans.get('plans') or [] if isinstance(p, dict)][: self.MAX_PLANS]
            kept = [h for h in history.get('files') or [] if isinstance(h, dict)]
            self.history = _merge_history(kept, self.history)[: self.MAX_HISTORY]
            self.status = 'ready'
            self.problem = ''
            self.loaded_at = self.clock()
        log.info('owner state read from the state repository (%s)', 'saved account' if creds.saved else 'starting values')
        self._unlock_at_start()
        return True

    def refuse(self, problem: str) -> None:
        """Do not use the state repository: why (tried again later)."""

        with self._lock:
            self._last_try = self.clock()
            self.status = 'error'
            self.problem = problem
        log.warning('owner state not used: %s', problem)

    def due_for_load(self) -> bool:
        return self.store is not None and self.status != 'ready' and self.clock() - self._last_try >= self.RETRY

    def sign_in_closed(self) -> str:
        """'' when signing in may go on; else why not, for the sign-in page."""

        if self.store is not None and self.status != 'ready':
            return ('Signing in waits for your account, kept in the state repository, which could not be read just '
                    'now. It is tried again every 20 seconds: try again in a minute.')
        lock = self.locked()
        if lock:
            until = lock.get('until')
            when = f' until {time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(until))}' if until else ''
            return f'Signing in is switched off by the owner{when}.'
        return ''

    # --- Signing in -----------------------------------------------------------

    def first_step(self, user: str, password: str, phrase: str) -> bool:
        creds = self.creds
        # All three are always checked, so the time taken says nothing
        # about which was wrong.
        user_ok = security.same_text(user, creds.user)
        pass_ok = security.check_secret(password, security.parse_hash(creds.pass_hash))
        phrase_ok = security.check_secret(phrase, security.parse_hash(creds.phrase_hash), phrase=True)
        return user_ok & pass_ok & phrase_ok

    def check_password(self, password: str) -> bool:
        return security.check_secret(password, security.parse_hash(self.creds.pass_hash))

    def check_phrase(self, phrase: str) -> bool:
        return security.check_secret(phrase, security.parse_hash(self.creds.phrase_hash), phrase=True)

    def recovery_left(self) -> int:
        return sum(1 for item in self.creds.recovery if not item.get('used'))

    def use_recovery(self, typed: str) -> Optional[int]:
        """Which recovery code *typed* is, if it is one not used yet; it is
        then marked used (here at once, and in the state repository by
        save_used, which the caller runs next)."""

        parsed = security.parse_recovery(typed)
        if parsed is None:
            return None
        which, key = parsed
        with self._lock:
            entry = next((item for item in self.creds.recovery if item['i'] == which and not item.get('used')), None)
            if entry is None:
                # Still a hash's worth of time, so the answer's timing says nothing.
                security.check_secret(key, security.parse_hash(_hash_text(security.ScryptHash(b'\0' * 16, b'\0' * 32))))
                return None
            if not security.check_secret(key, security.parse_hash(entry['h'])):
                return None
            new = copy.deepcopy(self.creds.recovery)
            for item in new:
                if item['i'] == which:
                    item['used'] = self.clock()
            self.creds = replace(self.creds, recovery=new)
            return which

    def save_used(self) -> None:
        """Keep the recovery codes' used marks (in a thread, after a use)."""

        try:
            self._save_owner(self.creds, 'a recovery code was used')
        except AccountError as exc:
            log.warning('a used recovery code could not be marked in the state repository: %s', exc)

    def locked(self) -> Optional[dict[str, Any]]:
        lock = self.creds.lock
        if not lock:
            return None
        until = lock.get('until')
        if until and until <= self.clock():
            return None
        return lock

    # --- Changes: saved first, used once saved --------------------------------

    def _save_owner(self, new: Creds, what: str) -> None:
        if not self.persistent:
            raise AccountError(self.setup_message())
        with self._lock:
            try:
                rev = self.store.save(OWNER, new.to_doc(), self.revs[OWNER], f'Owner account: {what}')
            except Stale:
                self.load()
                raise AccountError('Your account was changed somewhere else meanwhile. Look again, then try once more.') from None
            except StateError as exc:
                raise AccountError(f'Nothing was changed: the state repository could not be written ({exc}).') from None
            self.revs[OWNER] = rev
            self.creds = replace(new, saved=True)

    def change_password(self, new: str, repeat: str) -> None:
        if new != repeat:
            raise AccountError('The two new passwords are not the same.')
        new = security.normalize(new)
        if len(new) < MIN_PASSWORD:
            raise AccountError(f'Use at least {MIN_PASSWORD} characters.')
        if len(new) > 1024:
            raise AccountError('That is far too long.')
        if len(set(new)) < 6 or new.lower() in COMMON:
            raise AccountError('That password is too easy to guess.')
        if len(self.creds.user) >= 4 and self.creds.user.lower() in new.lower():
            raise AccountError('Leave your username out of your password.')
        if self.check_password(new):
            raise AccountError('That is your password now: choose a new one.')
        if self.check_phrase(new):
            raise AccountError('The password and the security phrase must not be the same.')
        creds = replace(self.creds, pass_hash=security.hash_secret(new), since={**self.creds.since, 'password': self.clock()})
        self._save_owner(creds, 'password changed')

    def change_phrase(self, new: str, repeat: str) -> None:
        if security.normalize(new, phrase=True) != security.normalize(repeat, phrase=True):
            raise AccountError('The two new phrases are not the same.')
        new = security.normalize(new, phrase=True)
        if len(new) < MIN_PHRASE or len(new.split()) < 3:
            raise AccountError(f'Use at least three words and {MIN_PHRASE} characters.')
        if len(new) > 1024:
            raise AccountError('That is far too long.')
        if self.check_phrase(new):
            raise AccountError('That is your phrase now: choose a new one.')
        if self.check_password(new):
            raise AccountError('The password and the security phrase must not be the same.')
        creds = replace(self.creds, phrase_hash=security.hash_secret(new, phrase=True),
                        since={**self.creds.since, 'phrase': self.clock()})
        self._save_owner(creds, 'security phrase changed')

    def change_user(self, new: str) -> None:
        import unicodedata

        new = unicodedata.normalize('NFC', str(new or '').strip())
        if not _NAME.match(new):
            raise AccountError('A username is 1 to 64 characters, with no < or >.')
        if security.same_text(new, self.creds.user):
            raise AccountError('That is your username now.')
        creds = replace(self.creds, user=new, since={**self.creds.since, 'user': self.clock()})
        self._save_owner(creds, 'username changed')

    def change_totp(self, secret_b32: str) -> None:
        secret = security.parse_totp_secret(secret_b32)
        creds = replace(self.creds, totp=base64.b32encode(secret).decode('ascii').rstrip('='),
                        since={**self.creds.since, 'totp': self.clock()})
        self._save_owner(creds, 'two-factor secret replaced')
        self.codes.replace(secret)

    def new_recovery(self) -> list[str]:
        """Ten new codes (the old ones stop working): shown once, kept only
        as scrypt hashes."""

        if not self.persistent:
            raise AccountError(self.setup_message())
        codes = security.new_recovery_codes()
        hashed = [{'i': security.parse_recovery(c)[0], 'h': security.hash_secret(security.parse_recovery(c)[1]), 'used': None}
                  for c in codes]
        creds = replace(self.creds, recovery=hashed, since={**self.creds.since, 'recovery': self.clock()})
        self._save_owner(creds, 'ten new recovery codes')
        return codes

    def lock_site(self, until: Optional[float]) -> str:
        code = ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ234567') for _ in range(10))
        creds = replace(self.creds, lock={'code': code, 'since': self.clock(), 'until': until})
        self._save_owner(creds, 'sign-in locked')
        return code

    def unlock_site(self) -> None:
        if not self.creds.lock:
            raise AccountError('The site is not locked.')
        self._save_owner(replace(self.creds, lock=None), 'sign-in unlocked')

    def _unlock_at_start(self) -> None:
        code = self.settings.unlock_code
        lock = self.creds.lock
        if code and lock and security.same_text(code, lock['code']):
            try:
                self._save_owner(replace(self.creds, lock=None), 'sign-in unlocked at start with UNLOCK_SITE')
            except AccountError as exc:
                log.warning('UNLOCK_SITE matched, but the lock could not be lifted: %s', exc)
                return
            self.record('The site lock was lifted at start (UNLOCK_SITE)')
            log.warning('the site lock was lifted at start by UNLOCK_SITE: remove it from the environment now')

    # --- What the owner did ----------------------------------------------------

    def record_signin(self, address: str, browser: str, result: str) -> None:
        with self._lock:
            self.signins.append({'t': int(self.clock()), 'ip': address[:64], 'ua': browser[:80], 'r': result[:60]})
            del self.signins[: -self.MAX_SIGNINS]
            self.activity_dirty = True

    def record(self, what: str, address: str = '', browser: str = '') -> None:
        log.info('audit: %s', what)
        with self._lock:
            self.audit.append({'t': int(self.clock()), 'w': what[:200], 'ip': address[:64], 'ua': browser[:80]})
            del self.audit[: -self.MAX_AUDIT]
            self.activity_dirty = True

    def flush_activity(self) -> bool:
        """Save the sign-ins and the changes (in a thread). Whether they
        are saved (or there is nowhere to save them)."""

        if not self.persistent or not self.activity_dirty:
            return True
        with self._lock:
            for _ in range(2):
                doc = {'signins': self.signins[-self.MAX_SIGNINS:], 'audit': self.audit[-self.MAX_AUDIT:]}
                self.activity_dirty = False
                try:
                    self.revs[ACTIVITY] = self.store.save(ACTIVITY, doc, self.revs[ACTIVITY], 'Owner activity')
                    self.activity_saved = self.clock()
                    return True
                except Stale:
                    rev, data = self.store.current(ACTIVITY)
                    data = data or {}
                    self.signins = _union(_records(data.get('signins'), self.MAX_SIGNINS), self.signins)[-self.MAX_SIGNINS:]
                    self.audit = _union(_records(data.get('audit'), self.MAX_AUDIT), self.audit)[-self.MAX_AUDIT:]
                    self.revs[ACTIVITY] = rev
                    self.activity_dirty = True
                except StateError as exc:
                    self.activity_dirty = True
                    log.warning('activity not saved yet: %s', exc)
                    return False
        return False

    # --- Plans: changes the owner publishes at their time -------------------

    def add_plan(self, plan: dict[str, Any]) -> None:
        if not self.persistent:
            raise AccountError(self.setup_message())
        with self._lock:
            plans = [p for p in self.plans if p.get('id') != plan.get('id')] + [plan]
            plans.sort(key=lambda p: p.get('due', 0))
            if len(plans) > self.MAX_PLANS:
                raise AccountError(f'At most {self.MAX_PLANS} plans at a time: remove some first.')
            self._save_plans(plans, f'plan added: {plan.get("title", "")[:60]}')

    def drop_plan(self, pid: str) -> Optional[dict[str, Any]]:
        with self._lock:
            found = next((p for p in self.plans if p.get('id') == pid), None)
            if found is None:
                return None
            self._save_plans([p for p in self.plans if p.get('id') != pid], 'plan removed')
            return found

    def plan(self, pid: str) -> Optional[dict[str, Any]]:
        return next((copy.deepcopy(p) for p in self.plans if p.get('id') == pid), None)

    def _save_plans(self, plans: list[dict[str, Any]], what: str) -> None:
        if not self.persistent:
            raise AccountError(self.setup_message())
        try:
            self.revs[PLANS] = self.store.save(PLANS, {'plans': plans}, self.revs[PLANS], f'Owner plans: {what}')
        except Stale:
            self.load()
            raise AccountError('Your plans were changed somewhere else meanwhile. Look again.') from None
        except StateError as exc:
            raise AccountError(f'Nothing was changed: the state repository could not be written ({exc}).') from None
        self.plans = plans

    # --- The files this site published -----------------------------------------

    def add_history(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self.history = _merge_history([entry], self.history)[: self.MAX_HISTORY]
            self.history_dirty = True

    def flush_history(self) -> bool:
        if not self.persistent or not self.history_dirty:
            return True
        with self._lock:
            for _ in range(2):
                self.history_dirty = False
                try:
                    self.revs[HISTORY] = self.store.save(
                        HISTORY, {'files': self.history[: self.MAX_HISTORY]}, self.revs[HISTORY], 'Published control files',
                    )
                    return True
                except Stale:
                    rev, data = self.store.current(HISTORY)
                    kept = [h for h in (data or {}).get('files') or [] if isinstance(h, dict)]
                    self.history = _merge_history(kept, self.history)[: self.MAX_HISTORY]
                    self.revs[HISTORY] = rev
                    self.history_dirty = True
                except StateError as exc:
                    self.history_dirty = True
                    log.warning('history not saved yet: %s', exc)
                    return False
        return False


def _records(items: Any, limit: int) -> list[dict[str, Any]]:
    out = []
    for item in items or []:
        if isinstance(item, dict) and isinstance(item.get('t'), (int, float)):
            out.append({k: (str(v)[:200] if k != 't' else int(v)) for k, v in item.items() if k in ('t', 'ip', 'ua', 'r', 'w')})
    return out[-limit:]


def _union(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    out = []
    for item in sorted(a + b, key=lambda e: e.get('t', 0)):
        key = tuple(sorted(item.items()))
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _merge_history(*lists: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Newest first, one entry per version."""

    by_version: dict[int, dict[str, Any]] = {}
    for items in lists:
        for item in items:
            version = item.get('v')
            if isinstance(version, int) and version > 0 and version not in by_version:
                by_version[version] = item
    return [by_version[v] for v in sorted(by_version, reverse=True)]
