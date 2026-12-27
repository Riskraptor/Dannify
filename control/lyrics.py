"""Lyrics people send from the app, for the owner to approve or reject.

The hub (the rooms relay) posts each submission to ``POST /api/lyrics`` on
this site, with ``Authorization: Bearer <ROOMS_STATS_TOKEN>`` and a JSON
body, exactly:

    {"video_id": "dQw4w9WgXcQ",          YouTube's id: 11 of A-Z a-z 0-9 _ -
     "title": "Song", "artist": "Who",   1-200 and 0-200 characters
     "lines": [{"t": 12.5, "text": "First line"}, ...],
                                         1-400 lines; t in seconds (0 to 6 h,
                                         never going back when synced; may be
                                         left out or null when not synced),
                                         text 0-300 characters, one line
     "synced": true,                     true or false
     "from_app": "<install id>",         32 hex characters
     "submitted_at": 1800000000}         Unix seconds (from 30 days ago to a
                                         day ahead)

Nothing else is taken: an unknown field is refused. The answer is JSON:
202 ``{"ok": true, "id": "<12 hex>"}``; 400 ``{"ok": false, "error":
"<field>", "why": "..."}``; 401 for a wrong token; 413 for a body over
128 KiB; 415 when it is not JSON; 429 when too many come at once; 503
``{"error": "state"}`` when the state repository is not set up or cannot be
written, ``{"error": "full"}`` when the queue has no room.

At most 200 are taken in a day (LyricsBox.MAX_PER_DAY); the hub sends at
most one a minute from each app.

Kept in the state repository, sealed like the rest of the owner's state,
apart from the owner's account and under a lock of their own. Submissions
are taken into memory and saved together, at most every ten minutes (and at
once when the owner decides, and as the site stops):

* ``lyrics.json``: ``{"items": [...]}``, the submissions waiting (each as
  above, with ``id``, ``received_at`` and ``status`` "waiting") and the last
  ones rejected (without their lines);
* ``approved.json``: ``{"lyrics": [...], "version": n, "changed_at": t}``,
  one per ``video_id`` (the newest approval wins), each as submitted with
  ``id``, ``received_at`` and ``approved_at``; ``version`` goes up with every
  approval or taking back.

What the apps get is the feed, ``GET /feed/lyrics.json`` (and ``.dsig``),
public like the control feed, made from approved.json (render_feed):

    {"version": n, "signed_at": t,
     "lyrics": {"<video_id>": {"title", "artist", "synced": bool,
                               "lines": [{"t": seconds or null, "text"}],
                               "approved_at": t}}}

compact JSON in UTF-8 with a newline at the end, the newest approvals first,
at most 2,000 songs and 4,000,000 bytes (the oldest left out). Nothing about
who sent them. ``signed_at`` is when it last changed, so one version is
always the same bytes. Its ``.dsig`` is the control key's Ed25519 signature,
as hex and a newline, over::

    dannify-release-v1\nlyrics\n<version>\n<sha256 of the exact bytes, hex>

(livefile.statement with kind ``lyrics``, never ``live-control``: it can
never be taken for a control file). After each approval or taking back, the
live host is asked to build again (at most once a minute); its build serves
the newest of this feed and what it serves, as ``lyrics.json``, and says its
version in ``v.json`` (``"lyrics"``).

One app has at most one submission waiting per song (a new one replaces
it), and at most ten in all.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import re
import secrets
import threading
import time
from collections import deque
from typing import Any, Callable, Optional

from .livefile import INSTALL_ID
from .statestore import StateError, Stale

log = logging.getLogger('control')

QUEUE = 'lyrics.json'
APPROVED = 'approved.json'
FIELDS = ('video_id', 'title', 'artist', 'lines', 'synced', 'from_app', 'submitted_at')
LINE_FIELDS = ('t', 'text')
MAX_BODY = 128 * 1024
MAX_LINES = 400
MAX_LINE = 300
MAX_TITLE = 200
MAX_AT = 6 * 3600
MAX_WAITING = 150
MAX_PER_APP = 10
MAX_REJECTED = 100
MAX_APPROVED = 300
# The signed feed of approved lyrics the apps read (render_feed): at most so
# many songs and bytes, the newest approvals first.
FEED_MAX_SONGS = 2000
FEED_MAX_BYTES = 4_000_000
# A sealed file grows by a third (base64): each is kept well under the
# state repository's 2 MiB.
MAX_DOC = 1_400_000
_VIDEO = re.compile(r'^[A-Za-z0-9_-]{11}\Z')
_ID = re.compile(r'^[0-9a-f]{12}\Z')
_UNSEEN = re.compile(r'[\x00-\x1f\x7f​-‏‪-‮⁦-⁩﻿]')


class LyricsError(ValueError):
    """A submission refused: which field, and why."""

    def __init__(self, field: str, why: str) -> None:
        super().__init__(why)
        self.field = field
        self.why = why


class Full(Exception):
    """No room for it now."""


class NotKept(Exception):
    """The state repository is not set up, or could not be written."""


def _clean(value: Any, field: str, most: int, *, least: int = 0) -> str:
    if not isinstance(value, str):
        raise LyricsError(field, 'text')
    text = ' '.join(_UNSEEN.sub(' ', value).split())
    if len(text) > most:
        raise LyricsError(field, f'at most {most} characters')
    if len(text) < least:
        raise LyricsError(field, 'missing')
    return text


def _number(value: Any) -> bool:
    """A number JSON may give: a whole one of any size (never turned into
    a float here, which could overflow), or a finite float."""

    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def parse(data: Any, now: float) -> dict[str, Any]:
    """The submission, checked and cleaned, ready to keep; LyricsError when
    anything in it is not as the shape above says."""

    if not isinstance(data, dict):
        raise LyricsError('body', 'a JSON object')
    unknown = sorted(str(k)[:20] for k in data if k not in FIELDS)
    if unknown:
        raise LyricsError(unknown[0], 'not a field this site takes')
    for name in FIELDS:
        if name not in data:
            raise LyricsError(name, 'missing')
    video = data['video_id']
    if not isinstance(video, str) or not _VIDEO.match(video):
        raise LyricsError('video_id', "YouTube's 11-character id")
    synced = data['synced']
    if not isinstance(synced, bool):
        raise LyricsError('synced', 'true or false')
    app = data['from_app']
    if not isinstance(app, str) or not INSTALL_ID.match(app.lower()):
        raise LyricsError('from_app', 'an install id: 32 hex characters')
    sent = data['submitted_at']
    if not isinstance(sent, int) or isinstance(sent, bool) or not now - 30 * 86400 <= sent <= now + 86400:
        raise LyricsError('submitted_at', 'Unix seconds, within the last 30 days')
    lines = data['lines']
    if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_LINES:
        raise LyricsError('lines', f'1 to {MAX_LINES} lines')
    out_lines = []
    last = 0.0
    for index, line in enumerate(lines):
        where = f'lines[{index}]'
        if not isinstance(line, dict) or any(k not in LINE_FIELDS for k in line) or 'text' not in line:
            raise LyricsError(where, '{"t": seconds, "text": "..."}')
        at = line.get('t')
        if at is None and not synced:
            at = None
        elif not _number(at) or not 0 <= at <= MAX_AT:
            raise LyricsError(f'{where}.t', 'seconds, 0 to 6 hours')
        elif synced and at < last:
            raise LyricsError(f'{where}.t', 'synced lines never go back in time')
        if at is not None:
            last = at
            at = round(float(at), 3)
            at = int(at) if at.is_integer() else at
        out_lines.append({'t': at, 'text': _clean(line['text'], f'{where}.text', MAX_LINE)})
    if not any(line['text'] for line in out_lines):
        raise LyricsError('lines', 'every line is empty')
    entry = {
        'id': secrets.token_hex(6), 'video_id': video,
        'title': _clean(data['title'], 'title', MAX_TITLE, least=1),
        'artist': _clean(data['artist'], 'artist', MAX_TITLE),
        'lines': out_lines, 'synced': synced, 'from_app': app.lower(), 'submitted_at': sent,
        'received_at': int(now), 'status': 'waiting',
    }
    return entry


def _entries(items: Any, most: int) -> list[dict[str, Any]]:
    """What a kept file says, taken only as this site writes it."""

    out = []
    for item in items if isinstance(items, list) else []:
        if (isinstance(item, dict) and isinstance(item.get('id'), str) and _ID.match(item['id'])
                and isinstance(item.get('video_id'), str) and _VIDEO.match(item['video_id'])
                and item.get('status') in ('waiting', 'rejected', 'approved')):
            out.append(item)
    return out[-most:]


def queue_from(doc: Any) -> list[dict[str, Any]]:
    return _entries((doc or {}).get('items') if isinstance(doc, dict) else None, MAX_WAITING + MAX_REJECTED)


def approved_from(doc: Any) -> list[dict[str, Any]]:
    return _entries((doc or {}).get('lyrics') if isinstance(doc, dict) else None, MAX_APPROVED)


def _fits(doc: dict[str, Any]) -> bool:
    return len(json.dumps(doc, ensure_ascii=False, separators=(',', ':')).encode('utf-8')) <= MAX_DOC


class PartlyKept(Exception):
    """A decision kept in approved.json, whose waiting list could not be
    saved just then (it is, with the next save): said as it is."""

    def __init__(self, done: list[dict[str, Any]], why: str) -> None:
        super().__init__(why)
        self.done = done


def _decided(queue: list[dict[str, Any]], done: list[dict[str, Any]], decision: str, now: float) -> list[dict[str, Any]]:
    """*queue* with the decision on *done* applied: the waiting ones taken
    out, and for a rejection or a taking back, what is kept of each. The
    same twice over changes nothing more."""

    ids = {e['id'] for e in done}
    out = [e for e in queue if not (e.get('id') in ids and e.get('status') == 'waiting')]
    if decision in ('reject', 'withdraw'):
        stubbed = {e.get('id') for e in out if e.get('status') == 'rejected'}
        why = 'rejected' if decision == 'reject' else 'taken back'
        out += [_stub(e, now, why) for e in done if e['id'] not in stubbed]
    rejected = sorted((e for e in out if e.get('status') == 'rejected'), key=lambda e: int(e.get('decided_at') or 0))
    old = {id(e) for e in rejected[:-MAX_REJECTED]}
    return [e for e in out if id(e) not in old]


class LyricsBox:
    """The queue and the approved lyrics, kept sealed in the state
    repository apart from the owner's account.

    Submissions are taken into memory and saved together, at most every ten
    minutes (FLUSH_EVERY, after a minute's wait for more, BATCH_WAIT); a
    decision saves at once, with whatever came in meanwhile; the site saves
    what is left as it stops. All of it under this box's own lock, never the
    account's: a sign-in never waits on lyrics. At most MAX_PER_DAY are taken
    in a day (the hub sends at most one a minute from each app)."""

    FLUSH_EVERY = 600
    BATCH_WAIT = 60
    RETRY = 20
    MAX_PER_DAY = 200

    def __init__(self, account: Any, clock: Callable[[], float] = time.time) -> None:
        self.account = account
        self.clock = clock
        # Memory and saving both: held for a save's few seconds, which only
        # a submission or a decision waits on. Readers never take it (the
        # lists are replaced, never changed in place).
        self._lock = threading.RLock()
        self.queue: list[dict[str, Any]] = []
        self.approved_items: list[dict[str, Any]] = []
        # What the feed says: (version, when it changed, the approved ones),
        # replaced as one, so a reader never sees one without the other.
        self.published: tuple[int, int, tuple] = (0, 0, ())
        self.revs = {QUEUE: 0, APPROVED: 0}
        self.loaded = False
        self._last_try = -1e9
        self.dirty_since: Optional[float] = None
        self.saved_at = -1e9
        self.taken: deque = deque()

    # --- What is there ---------------------------------------------------------

    @property
    def kept(self) -> bool:
        return self.account.persistent

    def waiting(self) -> list[dict[str, Any]]:
        return sorted((e for e in self.queue if e.get('status') == 'waiting'), key=lambda e: -int(e.get('received_at') or 0))

    def rejected(self) -> list[dict[str, Any]]:
        return sorted((e for e in self.queue if e.get('status') == 'rejected'), key=lambda e: -int(e.get('decided_at') or 0))

    def approved(self) -> list[dict[str, Any]]:
        return sorted(self.approved_items, key=lambda e: -int(e.get('approved_at') or 0))

    def find(self, lid: str) -> Optional[dict[str, Any]]:
        if not isinstance(lid, str) or not _ID.match(lid):
            return None
        for entry in list(self.queue) + list(self.approved_items):
            if entry.get('id') == lid:
                return copy.deepcopy(entry)
        return None

    # --- Reading -----------------------------------------------------------------

    def due_for_load(self) -> bool:
        return self.account.persistent and not self.loaded and self.clock() - self._last_try >= self.RETRY

    def load(self) -> bool:
        """Read both files (in a thread), once: whether it worked."""

        with self._lock:
            if self.loaded:
                return True
            self._last_try = self.clock()
            try:
                found = self.account.store.current_all((QUEUE, APPROVED))
            except StateError as exc:
                log.warning('lyrics not read: %s', exc)
                return False
            (q_rev, q_doc), (a_rev, a_doc) = found[QUEUE], found[APPROVED]
            self.queue = queue_from(q_doc)
            self.approved_items = approved_from(a_doc)
            self.published = _published(a_doc, self.approved_items)
            self.revs = {QUEUE: q_rev, APPROVED: a_rev}
            self.loaded = True
        return True

    # --- Taking one in --------------------------------------------------------------

    def submit(self, entry: dict[str, Any]) -> str:
        """Take a parsed submission into memory (saved with the next
        batch): its id. Full, or NotKept."""

        with self._lock:
            if not self.loaded:
                raise NotKept('the lyrics are not read yet: try again in a minute')
            now = self.clock()
            while self.taken and self.taken[0] <= now - 86400:
                self.taken.popleft()
            if len(self.taken) >= self.MAX_PER_DAY:
                raise Full(f'{self.MAX_PER_DAY} in a day is enough: try again tomorrow')
            queue = [e for e in self.queue
                     if not (e.get('status') == 'waiting' and e.get('from_app') == entry['from_app']
                             and e.get('video_id') == entry['video_id'])]
            waiting = [e for e in queue if e.get('status') == 'waiting']
            if sum(1 for e in waiting if e.get('from_app') == entry['from_app']) >= MAX_PER_APP:
                raise Full('this app has sent enough for now: wait for the owner to look at them')
            if len(waiting) >= MAX_WAITING:
                raise Full('the queue is full: wait for the owner to look at it')
            queue.append(entry)
            if not _fits({'items': queue}):
                raise Full('there is no more room in the state repository for these')
            self.queue = queue
            self.taken.append(now)
            if self.dirty_since is None:
                self.dirty_since = now
        return entry['id']

    # --- Saving ---------------------------------------------------------------------

    def due_at(self) -> Optional[float]:
        """When the submissions in memory are next saved; None: none are."""

        if self.dirty_since is None:
            return None
        return max(self.saved_at + self.FLUSH_EVERY, self.dirty_since + self.BATCH_WAIT)

    def due(self) -> bool:
        when = self.due_at()
        return when is not None and self.clock() >= when

    def flush(self) -> bool:
        """Save the submissions in memory, if any (in a thread): whether
        everything is saved."""

        with self._lock:
            if self.dirty_since is None:
                return True
            try:
                self._save_queue('new submissions')
            except (NotKept, Full) as exc:
                log.warning('lyrics not saved yet: %s', exc)
                return False
        return True

    def _save_queue(self, what: str) -> None:
        saved = self._save(QUEUE, {'items': self.queue}, what)
        self.queue = saved['items']
        self.dirty_since = None
        self.saved_at = self.clock()

    def _save(self, name: str, doc: dict[str, Any], what: str) -> dict[str, Any]:
        """Write *doc* as the next revision of *name*: what was written
        (with what another writer saved meanwhile, after a stale save).
        NotKept or Full; held under the lock."""

        account = self.account
        if not account.persistent:
            raise NotKept(account.setup_message())
        if not _fits(doc):
            raise Full('there is no more room in the state repository for these')
        store = account.store
        try:
            try:
                self.revs[name] = store.save(name, doc, self.revs[name], f'Lyrics: {what}')
                return doc
            except Stale:
                # Saved somewhere else meanwhile (another instance, during a
                # deploy): what is there, with ours on top, once more.
                rev, there = store.current(name)
                doc = self._merged(name, doc, there)
                self.revs[name] = store.save(name, doc, rev, f'Lyrics: {what}')
                return doc
        except StateError as exc:
            raise NotKept(f'the state repository could not be written ({exc})') from None

    def _merged(self, name: str, ours: dict[str, Any], there: Any) -> dict[str, Any]:
        if name == QUEUE:
            mine = ours['items']
            known = {e.get('id') for e in mine} | {e.get('id') for e in self.approved_items}
            return {'items': mine + [e for e in queue_from(there) if e.get('id') not in known]}
        mine = ours['lyrics']
        known = {e.get('id') for e in mine} | {e.get('id') for e in self.queue}
        videos = {e.get('video_id') for e in mine}
        theirs = _published(there, approved_from(there))[0]
        return {'lyrics': [e for e in approved_from(there) if e.get('id') not in known and e.get('video_id') not in videos]
                + mine, 'version': max(int(ours.get('version') or 0), theirs + 1), 'changed_at': ours.get('changed_at', 0)}

    # --- The owner's decisions ---------------------------------------------------------

    def decide(self, ids: list[str], decision: str, now: float) -> list[dict[str, Any]]:
        """Approve or reject waiting submissions, or take back approved
        ones ('withdraw'), saved at once with any submissions in memory: the
        entries it was done to.

        Full or NotKept: nothing was changed. PartlyKept: approved.json has
        it, and the waiting list is saved with the next save."""

        if decision not in ('approve', 'reject', 'withdraw'):
            raise ValueError('unknown decision')
        picked = {i for i in ids if isinstance(i, str) and _ID.match(i)}
        with self._lock:
            if not self.loaded:
                raise NotKept('the lyrics are not read yet: try again in a minute')
            if decision == 'withdraw':
                done = [copy.deepcopy(e) for e in self.approved_items if e.get('id') in picked]
                approved = [e for e in self.approved_items if e.get('id') not in picked]
            else:
                done = [copy.deepcopy(e) for e in self.queue if e.get('id') in picked and e.get('status') == 'waiting']
                approved = list(self.approved_items)
                if decision == 'approve':
                    for entry in done:
                        kept = {k: v for k, v in entry.items() if k != 'status'}
                        kept.update({'status': 'approved', 'approved_at': int(now)})
                        approved = [a for a in approved if a.get('video_id') != entry['video_id']] + [kept]
            if not done:
                return []
            if len(approved) > MAX_APPROVED:
                raise Full(f'at most {MAX_APPROVED} approved lyrics are kept: take some back first')
            titles = ', '.join(e.get('title', '')[:30] for e in done)[:80]
            queue = _decided(self.queue, done, decision, now)
            if decision == 'reject':
                saved = self._save(QUEUE, {'items': queue}, f'reject {titles}')
                self.queue = saved['items']
                self.dirty_since = None
                self.saved_at = self.clock()
                return done
            # approved.json first: if that is not written, nothing changed.
            # Every approval or taking back is a new version of the feed.
            doc = {'lyrics': approved, 'version': self.published[0] + 1, 'changed_at': int(now)}
            saved = self._save(APPROVED, doc, f'{decision} {titles}')
            self.approved_items = saved['lyrics']
            self.published = (int(saved['version']), int(saved['changed_at']), tuple(saved['lyrics']))
            self.queue = queue
            if self.dirty_since is None:
                self.dirty_since = self.clock()
            try:
                self._save_queue(f'{decision} {titles}')
            except (NotKept, Full) as exc:
                verb = 'approved' if decision == 'approve' else 'taken back'
                raise PartlyKept(done, f'{verb} and kept, but the list of what waits could not be saved just now ({exc}); '
                                       'it is saved again shortly') from None
        return done


def _published(doc: Any, items: list[dict[str, Any]]) -> tuple[int, int, tuple]:
    """(version, changed at, items) of the feed, from approved.json. One
    from before the feed had a version is version 1 when it has lyrics."""

    doc = doc if isinstance(doc, dict) else {}
    version = doc.get('version')
    version = version if isinstance(version, int) and not isinstance(version, bool) and 0 <= version < 2 ** 53 else 0
    if not version and items:
        version = 1
    changed = doc.get('changed_at')
    if not isinstance(changed, int) or isinstance(changed, bool) or not 0 <= changed < 2 ** 40:
        changed = max([int(e.get('approved_at') or 0) for e in items] or [0])
    return version, changed, tuple(items)


def feed_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """What the apps are told of one approved song: no ids, no install id,
    nothing about who sent it."""

    lines = []
    for line in entry.get('lines') or []:
        if isinstance(line, dict):
            at = line.get('t')
            lines.append({'t': at if isinstance(at, (int, float)) and not isinstance(at, bool) else None,
                          'text': str(line.get('text') or '')})
    return {'title': str(entry.get('title') or ''), 'artist': str(entry.get('artist') or ''),
            'synced': bool(entry.get('synced')), 'lines': lines, 'approved_at': int(entry.get('approved_at') or 0)}


def render_feed(items: Any, version: int, signed_at: int) -> bytes:
    """The feed's exact bytes, compact JSON in UTF-8 with a newline:
    ``{"version", "signed_at", "lyrics": {video_id: {title, artist, synced,
    lines, approved_at}}}``, the newest approvals first, at most
    FEED_MAX_SONGS songs and FEED_MAX_BYTES bytes (the oldest left out)."""

    ordered = sorted((e for e in items if isinstance(e, dict) and isinstance(e.get('video_id'), str)
                      and _VIDEO.match(e['video_id'])),
                     key=lambda e: (-int(e.get('approved_at') or 0), e['video_id']))
    head = f'{{"version":{int(version)},"signed_at":{int(signed_at)},"lyrics":{{'.encode('utf-8')
    tail = b'}}\n'
    size = len(head) + len(tail)
    pieces: list[bytes] = []
    seen: set[str] = set()
    for entry in ordered:
        if len(pieces) >= FEED_MAX_SONGS:
            break
        if entry['video_id'] in seen:
            continue
        piece = (json.dumps(entry['video_id']) + ':'
                 + json.dumps(feed_entry(entry), ensure_ascii=False, separators=(',', ':'))).encode('utf-8')
        extra = len(piece) + (1 if pieces else 0)
        if size + extra > FEED_MAX_BYTES:
            break
        seen.add(entry['video_id'])
        pieces.append(piece)
        size += extra
    return head + b','.join(pieces) + tail


def _stub(entry: dict[str, Any], now: float, why: str) -> dict[str, Any]:
    """What is kept of a rejected submission: not its lines."""

    return {
        'id': entry['id'], 'video_id': entry['video_id'], 'title': entry.get('title', ''), 'artist': entry.get('artist', ''),
        'synced': bool(entry.get('synced')), 'from_app': entry.get('from_app', ''), 'lines_count': len(entry.get('lines') or []),
        'submitted_at': entry.get('submitted_at', 0), 'received_at': entry.get('received_at', 0),
        'status': 'rejected', 'decided_at': int(now), 'why': why,
    }
