"""Your devices: one person's copies of Dannify seeing each other, choosing
where music plays and moving it between them (device control,
docs/superpowers/plans/2026-10-28-device-control.md).

This is the backend's half. It keeps the household (household.py), has the
live line (hub.py) join or leave the household's route, seals what the
window says to another device and opens what comes back, and runs pairing:

1. the door (a device already in the household, or the first one, which
   makes the key there and then) opens a mailbox on the relay and shows a
   16-letter code and a QR of the website's pair link;
2. the visitor sends its name and a nonce, sealed with the code's key;
3. both screens work out the same number from the two; the door shows it
   among three, and the person taps the one the new device shows;
4. only then does the door send the household's key, sealed with the code's
   key. A wrong number ends the pairing on both sides, and the code with it.

Every message from another device is checked here before the window hears
of it: sealed with the household's key, not seen before, fresh, for this
device or for all, and of a kind the window knows. A command or a move older
than a minute goes no further; its sender is told 'stale'. The window drives
the player itself (frontend model/devices).

What the window is told (``{'type': 'device', 'ev': ...}``, over its live
channel; from the line's thread):

* ``frame``: another device said ``msg`` (the opened payload): ``d`` its id,
  ``c`` its tag on the relay, ``at`` when it came here (ms);
* ``left``: device ``d`` went off the line;
* ``line``: ``status`` (status()), after the line or the household changed;
  ``status.error`` names what the relay refused, if it did;
* ``pair``: ``pair``, how a pairing is going;
* ``removed``: another device (``by``, its name) removed this one.

Devices find each other by saying ``here``: when they join the route, again
soon if someone is there and has not answered, and every few minutes after
that (a beat, not answered by those who know them), so one word lost is not
a device unseen for good. A device removed is remembered: it cannot list
itself again, and is told so as soon as it is heard. One that leaves keeps a
sealed goodbye for a while (farewells), said on the old route now and then,
for the devices that were off when it left.

Nothing secret is logged or given to the window: not the key, the route's
proof, a code's key or a box.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from . import household, osenv

# Where a QR code sends a camera: the website's pair page, which hands the
# code (after #, so never to a server) to Dannify.
PAIR_SITE = 'https://dannify.kavangi.co.ke'
PAIR_LIFE = 300
DEV_BOX = 16 * 1024
# What this copy says it can do, may be ready for, and its part in a room.
CAPS = ('cmd', 'vol', 'move', 'queue')
READY = ('yes', 'open-app')
ROOM = ('', 'host', 'guest')
# What the window is told of, and what it may send.
HEARD = ('here', 'look', 'state', 'cmd', 'move', 'ack', 'bye', 'drop')
SENT = ('here', 'look', 'state', 'cmd', 'move', 'ack')
STAMPS = ('v', 'i', 'f', 'ts', 'k', 'to')
PLATFORMS = ('windows', 'macos', 'linux', 'android', 'web')
NAMES = {'windows': 'Windows PC', 'macos': 'Mac', 'linux': 'Linux PC', 'android': 'Android phone'}
# A pairing still going.
ACTIVE = ('open', 'choose', 'joining')
# How often "last seen" is written down, at most, and how many devices are
# remembered.
SAVE_EVERY = 60.0
SEEN_KEPT = 64
# Saying here: how often at most when nothing has changed (the relay counts
# every byte), and how soon again after joining with someone there unheard.
BEAT = 180.0
SAY_AGAIN = (3.0, 10.0, 30.0)
TICK = 5.0
# One that beat and has gone quiet this long is no longer online (the relay
# usually says so first).
QUIET = BEAT * 3.5
# Telling a removed device so, at most this often.
TELL_GAP = 30.0
GONE_SAID = 16
# A device that left: how long its goodbye is kept, and how often said.
FAREWELL_FILE = 'household-farewell'
# What the person named this device: its own, whatever household it is in.
NAME_FILE = 'device-name'
FAREWELL_DAYS = 30
FAREWELL_EVERY = 1800.0
FAREWELL_SOON = 600.0  # nobody was there: sooner
FAREWELLS_KEPT = 8

_HEX16 = re.compile(r'^[0-9a-f]{16}\Z')
_HEX32 = re.compile(r'^[0-9a-f]{32}\Z')
_TAG = re.compile(r'^[0-9a-f]{8}\Z')
_VERSION = re.compile(r'^\d{1,3}(\.\d{1,4}){1,3}\Z')
_HIDDEN = re.compile(r'[\x00-\x1f\x7f‪-‮⁦-⁩]')


def _now_ms() -> int:
    return int(time.time() * 1000)


def clean_name(value: Any) -> str:
    return _HIDDEN.sub('', str(value or '')).strip()[:32]


def _plat(value: Any) -> str:
    return value if isinstance(value, str) and value in PLATFORMS else ''


def farewells(data_dir: Path) -> list[dict[str, Any]]:
    """The goodbyes this device still has to say: {r, b, until}. No key: the
    route's proof, and a box sealed when it left."""

    try:
        kept = json.loads((Path(data_dir) / FAREWELL_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    now = time.time()
    return [f for f in kept if isinstance(f, dict) and isinstance(f.get('r'), str) and isinstance(f.get('b'), str)
            and isinstance(f.get('until'), (int, float)) and f['until'] > now] if isinstance(kept, list) else []


@dataclass
class Pairing:
    """A pairing under way, on either side."""

    role: str  # 'door' or 'visitor'
    p: str
    kp: bytes = field(repr=False)
    ends: float
    state: str  # door: 'open', 'choose'; visitor: 'joining'; then 'done' or 'failed'
    code: str = field(default='', repr=False)
    # The visitor's number: the one it shows, and the one the door's person must tap.
    number: int = 0
    choices: list[int] = field(default_factory=list)
    # Who is on the other side.
    name: str = ''
    plat: str = ''
    why: str = ''


class Devices:
    """Device control for one copy: its household, its line, its window.

    *line* is hub.py (or a stand-in with its names: connected(), features(),
    say_now(), on_frame(), rejoin()); *tell* says a message to the window."""

    def __init__(self, data_dir: Path, line: Any, tell: Callable[[dict[str, Any]], None], *,
                 name: str = '', platform: str = '', version: str = '') -> None:
        self.data_dir = Path(data_dir)
        self.line = line
        self.tell = tell
        self.platform = platform or osenv.PLATFORM
        self.version = version
        self.default_name = clean_name(name)
        self.lock = threading.RLock()
        self.house = household.load(self.data_dir)
        # On the household's route now (the relay said dev-subbed).
        self.joined = False
        # The relay's tag of each device heard on the route -> its id.
        self.tags: dict[str, str] = {}
        # What the window said of this device (attach).
        self.facts: dict[str, Any] = {'caps': list(CAPS), 'ready': 'yes', 'room': ''}
        self.pairing: Optional[Pairing] = None
        self.error = ''
        self.saved_at = time.monotonic()
        # How many others the relay said were on the route, when this device
        # joined; when to say here again; when it last did.
        self.others = 0
        self.say_again: list[float] = []
        self.beat_at = time.monotonic()
        # Those who beat, and when each was last heard.
        self.beating: set[str] = set()
        self.heard_at: dict[str, float] = {}
        self.told_at: dict[str, float] = {}
        self.farewell_at = 0.0
        line.on_frame(self.on_frame)

    # --- What this device is --------------------------------------------------------

    def ver(self) -> str:
        if self.version:
            return self.version
        from . import __version__  # noqa: PLC0415

        return __version__

    def name(self) -> str:
        house = self.house
        own = house.seen.get(house.me) if house is not None else None
        if own and own.get('name'):
            return own['name']
        try:
            kept = clean_name((self.data_dir / NAME_FILE).read_text(encoding='utf-8'))
        except OSError:
            kept = ''
        if kept:
            return kept
        if self.default_name:
            return self.default_name
        found = ''
        if self.platform in ('android', 'macos'):
            from . import device_name  # noqa: PLC0415

            found = device_name.name()
        return found or NAMES.get(self.platform, 'Dannify')

    def _here(self) -> dict[str, Any]:
        said = {
            'name': self.name(), 'plat': self.platform, 'ver': self.ver(),
            'caps': list(self.facts['caps']), 'ready': self.facts['ready'], 'room': self.facts['room'],
        }
        house = self.house
        if house is not None and house.gone:
            said['gone'] = list(house.gone)[-GONE_SAID:]
        return said

    def _clock(self) -> int:
        """The time devices compare: the hub's, when the line knows it."""

        now = getattr(self.line, 'now_ms', None)
        return int(now()) if callable(now) else _now_ms()

    def _reload(self) -> None:
        """The household, if it would not open before: a key store not ready
        at the start must not leave a device out of its household until it is
        restarted (on the route, hearing everything and answering nothing)."""

        if self.house is None:
            self.house = household.load(self.data_dir)

    def _take_facts(self, facts: dict[str, Any]) -> None:
        ready, room, caps = facts.get('ready'), facts.get('room'), facts.get('caps')
        if isinstance(ready, str) and ready in READY:
            self.facts['ready'] = ready
        if isinstance(room, str) and room in ROOM:
            self.facts['room'] = room
        if isinstance(caps, list):
            self.facts['caps'] = [cap for cap in CAPS if cap in caps]

    # --- What the window asks ------------------------------------------------------------

    def line_state(self) -> str:
        """'down' (no line), 'old' (a relay without device control) or 'up'."""

        if not self.line.connected():
            return 'down'
        return 'up' if 'dev' in self.line.features() else 'old'

    def status(self) -> dict[str, Any]:
        with self.lock:
            self._reload()
            return self._status()

    def _status(self) -> dict[str, Any]:
        line, house = self.line_state(), self.house
        online = set(self.tags.values())
        listed = []
        if house is not None:
            for d, entry in house.seen.items():
                if d != house.me:
                    listed.append({
                        'd': d, 'name': entry.get('name', ''), 'plat': entry.get('plat', ''),
                        'last': entry.get('last', 0.0), 'online': d in online,
                    })
        listed.sort(key=lambda entry: (not entry['online'], entry['name'].lower(), entry['d']))
        return {
            'on': line == 'up', 'paired': house is not None, 'line': line, 'joined': self.joined,
            'me': {'d': house.me if house is not None else '', 'name': self.name(), 'plat': self.platform,
                   'ver': self.ver()},
            'list': listed, 'pair': self._pair_view(), 'error': self.error,
        }

    def attach(self, facts: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """The window says what this device is ready for (``ready``,
        ``room``, ``caps``); the household hears it. The status."""

        check = getattr(self.line, 'check_line', None)
        if callable(check):
            check()  # it may have died while nobody looked
        with self.lock:
            self._reload()
            self._take_facts(facts if isinstance(facts, dict) else {})
            if self.joined:
                self._post('*', 'here', self._here())
                self.beat_at = time.monotonic()
            return self._status()

    def post(self, to: Any, k: Any, body: Any = None) -> str:
        """Seal *body* as a *k* for device *to* (or '*', all) and send it on
        the line now. Its id, or '' when it was not sent (no household, the
        line down, or not something the window may send)."""

        if k not in SENT or not (to == '*' or (isinstance(to, str) and _HEX16.match(to))):
            return ''
        body = {key: value for key, value in body.items() if key not in STAMPS} if isinstance(body, dict) else {}
        with self.lock:
            if k == 'here':
                self._take_facts(body)
                body = self._here()
            return self._post(to, k, body)

    def send(self, to: Any, k: Any, body: Any = None) -> bool:
        return bool(self.post(to, k, body))

    def _post(self, to: str, k: str, body: dict[str, Any]) -> str:
        house = self.house
        if house is None or not self.joined:
            return ''
        stamped = household.stamp(house, {**body, 'k': k, 'to': to}, self._clock())
        box = household.seal_with(house.key, stamped)
        if len(box) > DEV_BOX:
            return ''
        return stamped['i'] if self.line.say_now({'t': 'dev', 'b': box}) else ''

    # --- The household -----------------------------------------------------------------

    def _make_house(self) -> household.Household:
        """The household, made now (with a new key) if there is none."""

        if self.house is None:
            self.house = household.load(self.data_dir)
            if self.house is None:
                # Never over one that would not open: it may yet, and writing
                # over it would split this device from the others for good.
                household.set_aside(self.data_dir)
                self.house = household.create(self.data_dir)
            self.joined = False
            self.line.rejoin()
        return self.house

    def _save(self, force: bool = False) -> None:
        if self.house is None:
            return
        if force or time.monotonic() - self.saved_at > SAVE_EVERY:
            household.save(self.data_dir, self.house)
            self.saved_at = time.monotonic()

    def rename(self, name: str) -> bool:
        cleaned = clean_name(name)
        if not cleaned:
            return False
        with self.lock:
            try:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                (self.data_dir / NAME_FILE).write_text(cleaned, encoding='utf-8')
            except OSError:
                pass
            house = self.house
            if house is not None:
                house.seen[house.me] = {'name': cleaned, 'plat': self.platform, 'last': time.time()}
                self._save(force=True)
                self._post('*', 'here', self._here())
            self._tell_line()
        return True

    def leave(self) -> bool:
        """This device out of its household: the rest are told, the key forgotten."""

        with self.lock:
            if self.house is None:
                return False
            self._post('*', 'bye', {})
            self._keep_farewell()
            self._forget_house()
        return True

    def drop(self, d: Any) -> bool:
        """Device *d* no longer listed here, whether or not anyone hears it
        now: remembered, so it cannot list itself again, and told as soon as
        it is heard. Not a lock on a device stolen (start_over() is)."""

        with self.lock:
            house = self.house
            if house is None or not (isinstance(d, str) and _HEX16.match(d)) or d == house.me:
                return False
            house.gone[d] = time.time()
            self._post('*', 'drop', {'d': d})
            self._forget_device(d)
            self._save(force=True)
            self._tell_line()
        return True

    def start_over(self) -> bool:
        """A new key and a new id for this device: every other device has to
        be added again, and one lost or sold is left on the old key."""

        with self.lock:
            old = self.house
            if old is not None:
                self._post('*', 'bye', {})
                self._keep_farewell()
            own = old.seen.get(old.me) if old is not None else None
            self.house = household.create(self.data_dir)
            if own:
                self.house.seen[self.house.me] = dict(own)
                self._save(force=True)
            self.joined = False
            self.tags.clear()
            self.line.rejoin()
            self._tell_line()
        return True

    def _keep_farewell(self) -> None:
        """For the devices off the line now: a goodbye sealed once and said on
        this household's route now and then, with no key kept (visit())."""

        house = self.house
        if house is None or not [d for d in house.seen if d != house.me]:
            return
        kept = farewells(self.data_dir)
        kept.append({
            'r': household.route_proof(house),
            'b': household.seal_with(house.key, household.stamp(house, {'k': 'bye', 'to': '*'}, self._clock())),
            'until': time.time() + FAREWELL_DAYS * 86400,
        })
        try:
            (self.data_dir / FAREWELL_FILE).write_text(json.dumps(kept[-FAREWELLS_KEPT:]), encoding='utf-8')
        except OSError:
            pass
        self.farewell_at = 0.0

    def _forget_house(self) -> None:
        household.forget(self.data_dir)
        self.house = None
        self.joined = False
        self.tags.clear()
        self.say_again = []
        self.beating.clear()
        self.heard_at.clear()
        self.line.rejoin()
        self._tell_line()

    def _removed(self, by: str) -> None:
        """Another device removed this one."""

        house = self.house
        name = (house.seen.get(by) or {}).get('name', '') if house is not None else ''
        self.tell({'type': 'device', 'ev': 'removed', 'by': name})
        self._forget_house()

    def _take_gone(self, ids: Any, by: str) -> None:
        """What another device says was removed. Whether this one was."""

        house = self.house
        if house is None or not isinstance(ids, list):
            return
        changed = False
        for d in ids[:GONE_SAID]:
            if not (isinstance(d, str) and _HEX16.match(d)):
                continue
            if d == house.me:
                self._removed(by)
                return
            if d not in house.gone:
                house.gone[d] = time.time()
                self._forget_device(d)
                changed = True
        if changed:
            self._save(force=True)
            self._tell_line()

    def _forget_device(self, d: str) -> None:
        house = self.house
        if house is not None and house.seen.pop(d, None) is not None:
            self._save(force=True)
        for tag in [tag for tag, who in self.tags.items() if who == d]:
            self.tags.pop(tag, None)

    def _touch(self, d: str) -> None:
        house = self.house
        if house is None:
            return
        entry = house.seen.setdefault(d, {'name': '', 'plat': '', 'last': 0.0})
        entry['last'] = time.time()
        while len(house.seen) > SEEN_KEPT:
            oldest = min((x for x in house.seen if x not in (d, house.me)), key=lambda x: house.seen[x]['last'])
            house.seen.pop(oldest, None)
        self._save()

    # --- Pairing ---------------------------------------------------------------------

    def _line_has(self, what: str) -> bool:
        return self.line.connected() and what in self.line.features()

    def _end_pairing(self) -> None:
        pairing = self.pairing
        if pairing is not None and pairing.state in ACTIVE:
            self.line.say_now({'t': 'pair-close', 'p': pairing.p})
        self.pairing = None

    def open_pairing(self) -> Optional[dict[str, Any]]:
        """As the door: a new code for adding a device, its link and QR, and
        when it ends (ms). None while the line is down or has no pairing."""

        if not self._line_has('pair'):
            return None
        code = household.new_code()
        kp = household.pair_key(code)  # slow on purpose: not under the lock
        ends = time.time() + PAIR_LIFE
        with self.lock:
            self._end_pairing()
            self._make_house()
            self.pairing = Pairing(role='door', p=household.pair_id(code), kp=kp, ends=ends, state='open', code=code)
            if not self.line.say_now({'t': 'pair-open', 'p': self.pairing.p}):
                self.pairing = None
                return None
            self._tell_pair()
        from . import qr  # noqa: PLC0415

        link = f'{PAIR_SITE}/pair/#{code}'
        return {'code': code, 'link': link, 'svg': qr.svg(link, label='Code to add a device'), 'ends': int(ends * 1000)}

    def join_pairing(self, code: str) -> dict[str, Any]:
        """As the visitor: join the pairing *code* (typed, or a pair link).
        ``{ok, number}``, the number this screen shows; or ``{ok: False,
        why}`` ('code', 'offline')."""

        cleaned = household.clean_code(code)
        if not cleaned:
            return {'ok': False, 'why': 'code'}
        if not self._line_has('pair'):
            return {'ok': False, 'why': 'offline'}
        kp = household.pair_key(cleaned)
        nonce = secrets.token_hex(16)
        number = household.match_number(kp, nonce)
        with self.lock:
            self._end_pairing()
            pairing = Pairing(role='visitor', p=household.pair_id(cleaned), kp=kp, ends=time.time() + PAIR_LIFE,
                              state='joining', number=number)
            box = household.seal_with(kp, {'k': 'join', 'name': self.name(), 'plat': self.platform,
                                           'ver': self.ver(), 'n': nonce})
            if not self.line.say_now({'t': 'pair', 'p': pairing.p, 'b': box}):
                return {'ok': False, 'why': 'offline'}
            self.pairing = pairing
            self._tell_pair()
        return {'ok': True, 'number': number}

    def answer(self, number: Any) -> bool:
        """As the door: the number the person tapped. Right, the household's
        key goes to the visitor; wrong, the pairing ends on both sides. One
        try either way. Whether the key went."""

        with self.lock:
            pairing = self.pairing
            if pairing is None or pairing.role != 'door' or pairing.state != 'choose' or time.time() > pairing.ends:
                return False
            right = secrets.compare_digest(str(number).encode(), str(pairing.number).encode())
            house = self.house
            if right and house is not None:
                welcome = household.seal_with(pairing.kp, {
                    'k': 'welcome', 'key': base64.urlsafe_b64encode(house.key).decode('ascii').rstrip('='),
                    'name': self.name(), 'd': house.me, 'plat': self.platform, 'gone': list(house.gone)[-GONE_SAID:],
                })
                went = self.line.say_now({'t': 'pair', 'p': pairing.p, 'b': welcome})
                pairing.state, pairing.why = ('done', '') if went else ('failed', 'line')
            else:
                went = False
                self.line.say_now({'t': 'pair', 'p': pairing.p, 'b': household.seal_with(pairing.kp, {'k': 'no'})})
                pairing.state, pairing.why = 'failed', 'wrong'
            self.line.say_now({'t': 'pair-close', 'p': pairing.p})
            self._tell_pair()
        return went

    def close_pairing(self) -> bool:
        with self.lock:
            self._end_pairing()
        return True

    def _pair_view(self) -> Optional[dict[str, Any]]:
        pairing = self.pairing
        if pairing is None:
            return None
        if pairing.state in ACTIVE and time.time() > pairing.ends:
            pairing.state, pairing.why = 'failed', 'ended'
        view: dict[str, Any] = {
            'role': pairing.role, 'state': pairing.state, 'why': pairing.why, 'ends': int(pairing.ends * 1000),
            'name': pairing.name, 'plat': pairing.plat,
        }
        if pairing.role == 'visitor':
            view['number'] = pairing.number
        elif pairing.state in ('open', 'choose'):
            view['code'] = pairing.code
            if pairing.state == 'choose':
                view['choices'] = list(pairing.choices)
        return view

    def _on_pair(self, frame: dict[str, Any]) -> None:
        pairing = self.pairing
        if pairing is None or frame.get('p') != pairing.p:
            return
        kind = frame.get('t')
        if kind == 'pair-open':
            if pairing.role == 'door' and pairing.state == 'open' and frame.get('ok') is not True:
                pairing.state, pairing.why = 'failed', 'taken' if frame.get('why') == 'taken' else 'busy'
                self._tell_pair()
            return
        if kind == 'pair-close':
            if pairing.state in ACTIVE:
                pairing.state, pairing.why = 'failed', 'ended' if frame.get('why') == 'ended' else 'closed'
                self._tell_pair()
            return
        said = household.open_with(pairing.kp, frame.get('b'))
        if said is None:
            return
        if pairing.role == 'door' and pairing.state == 'open' and said.get('k') == 'join':
            nonce = said.get('n')
            if not (isinstance(nonce, str) and _HEX32.match(nonce)):
                return
            pairing.number = household.match_number(pairing.kp, nonce)
            chance = secrets.SystemRandom()
            choices = [pairing.number, *chance.sample([n for n in range(10, 100) if n != pairing.number], 2)]
            chance.shuffle(choices)
            pairing.choices = choices
            pairing.name, pairing.plat = clean_name(said.get('name')), _plat(said.get('plat'))
            pairing.state = 'choose'
            self._tell_pair()
        elif pairing.role == 'visitor' and pairing.state == 'joining':
            if said.get('k') == 'welcome':
                self._welcomed(pairing, said)
            elif said.get('k') == 'no':
                pairing.state, pairing.why = 'failed', 'wrong'
                self._tell_pair()

    def _welcomed(self, pairing: Pairing, said: dict[str, Any]) -> None:
        """As the visitor: the household's key came. This device joins it
        (leaving the one it was in, if another)."""

        given = str(said.get('key') or '')
        try:
            key = base64.urlsafe_b64decode(given + '=' * (-len(given) % 4))
        except (binascii.Error, ValueError):
            key = b''
        if len(key) != 32:
            pairing.state, pairing.why = 'failed', 'error'
            self._tell_pair()
            return
        old = self.house
        same = old is not None and secrets.compare_digest(old.key, key)
        if old is not None and not same:
            self._post('*', 'bye', {})
        own = old.seen.get(old.me) if old is not None else None
        said_gone = said.get('gone')
        said_gone = [d for d in said_gone if isinstance(d, str) and _HEX16.match(d)] if isinstance(said_gone, list) else []
        # Added again after being removed: a new device to the others.
        me = old.me if same and old.me not in said_gone else secrets.token_hex(8)
        seen: dict[str, dict] = {d: e for d, e in old.seen.items() if d not in said_gone} if same else {}
        if own:
            seen[me] = dict(own)
        door, stamp = said.get('d'), time.time()
        if isinstance(door, str) and _HEX16.match(door) and door != me:
            seen[door] = {'name': clean_name(said.get('name')), 'plat': _plat(said.get('plat')), 'last': stamp}
        self.house = household.Household(key=key, me=me, made=stamp, seen=seen,
                                         gone={d: stamp for d in said_gone if d != me})
        household.save(self.data_dir, self.house)
        self.saved_at = time.monotonic()
        self.joined = False
        self.tags.clear()
        pairing.state, pairing.why = 'done', ''
        pairing.name, pairing.plat = clean_name(said.get('name')), _plat(said.get('plat'))
        self.line.rejoin()
        self._tell_pair()
        self._tell_line()

    # --- What the line brings ------------------------------------------------------------

    def on_frame(self, frame: dict[str, Any]) -> None:
        """A frame from the line (hub.on_frame): on the line's thread."""

        if not isinstance(frame, dict):
            return
        kind = frame.get('t')
        with self.lock:
            if kind == 'dev-line':
                self._on_line(frame)
            elif kind == 'dev-subbed':
                self._on_subbed(frame)
            elif kind == 'dev':
                self._on_dev(frame)
            elif kind == 'dev-left':
                self._on_left(frame)
            elif kind in ('pair-open', 'pair', 'pair-close'):
                self._on_pair(frame)
            elif kind == 'error':
                self._on_error(frame)

    def _on_line(self, frame: dict[str, Any]) -> None:
        if not frame.get('up'):
            self.joined = False
            self.tags.clear()
            self.say_again = []
            self.others = 0
            pairing = self.pairing
            if pairing is not None and pairing.state in ACTIVE:
                pairing.state, pairing.why = 'failed', 'line'
                self._tell_pair()
        self.error = ''
        self._tell_line()

    def _on_subbed(self, frame: Optional[dict[str, Any]] = None) -> None:
        self._reload()
        if self.house is None:
            self.line.rejoin()  # nothing here to be on that route with
            return
        self.joined = True
        self.error = ''
        n = (frame or {}).get('n')
        self.others = n if isinstance(n, int) and not isinstance(n, bool) else 0
        self._post('*', 'here', self._here())
        stamp = time.monotonic()
        self.beat_at = stamp
        self.say_again = [stamp + after for after in SAY_AGAIN] if self.others else []
        self._tell_line()

    def tick(self, now: Optional[float] = None) -> None:
        """Every few seconds: say here again if it is time, and let go of one
        that has gone quiet."""

        stamp = time.monotonic() if now is None else now
        with self.lock:
            self._reload()
            house = self.house
            if house is None or not self.joined:
                return
            heard = set(self.tags.values())
            if self.say_again and stamp >= self.say_again[0]:
                while self.say_again and stamp >= self.say_again[0]:
                    self.say_again.pop(0)
                if len(heard) < self.others:
                    self._post('*', 'here', self._here())
                    self.beat_at = stamp
            if stamp - self.beat_at >= BEAT and any(d != house.me for d in house.seen):
                self.beat_at = stamp
                self._post('*', 'here', {**self._here(), 'hb': 1})
            for d in [d for d in heard if d in self.beating and stamp - self.heard_at.get(d, stamp) > QUIET]:
                for tag in [tag for tag, who in self.tags.items() if who == d]:
                    self.tags.pop(tag, None)
                self.beating.discard(d)
                self.tell({'type': 'device', 'ev': 'left', 'd': d})

    def visit(self, now: Optional[float] = None) -> None:
        """Say the goodbyes still kept, now and then. Not under the lock: it
        opens a line of its own for a moment."""

        stamp = time.monotonic() if now is None else now
        kept = farewells(self.data_dir)
        go = getattr(self.line, 'visit_route', None)
        if not kept or not callable(go) or (self.farewell_at and stamp < self.farewell_at):
            return
        heard = 0
        for farewell in kept:
            try:
                heard = max(heard, go(farewell['r'], farewell['b']))
            except Exception:  # noqa: BLE001 - said again later
                pass
        self.farewell_at = stamp + (FAREWELL_EVERY if heard > 0 else FAREWELL_SOON)

    def _on_dev(self, frame: dict[str, Any]) -> None:
        house, tag, box = self.house, frame.get('c'), frame.get('b')
        if house is None or not isinstance(box, str):
            return
        # When it came, by this device's clock: the window measures from it.
        now = _now_ms()
        payload, why = household.read_box(house, box, self._clock())
        if payload is None:
            return
        sender, kind, to = payload['f'], payload['k'], payload.get('to')
        if sender == house.me:
            return  # its own, sent back
        stamp = time.monotonic()
        if sender in house.gone:
            # Removed while it was away, and back: it is told, and not listed.
            if stamp - self.told_at.get(sender, -TELL_GAP) >= TELL_GAP:
                self.told_at[sender] = stamp
                self._post(sender, 'drop', {'d': sender})
            return
        known = sender in self.tags.values()
        if isinstance(tag, str) and _TAG.match(tag):
            self.tags[tag] = sender
        self.heard_at[sender] = stamp
        if payload.get('hb'):
            self.beating.add(sender)
        self._touch(sender)
        mine = to == house.me
        if not (mine or to == '*'):
            return  # for another device
        if why:
            # Too old (or from too far ahead) to act on: never run late.
            if kind in household.URGENT and mine:
                self._post(sender, 'ack', {'re': payload['i'], 'ok': False, 'why': 'stale'})
            return
        if kind not in HEARD:
            return
        if kind == 'look':
            # Answered here, not by the window: a phone whose page is frozen is
            # still there. One that does not answer is shown as away.
            if mine or to == '*':
                self._post(sender, 'here', self._here())
        elif kind == 'here':
            entry = house.seen.setdefault(sender, {'name': '', 'plat': '', 'last': 0.0})
            entry.update(name=clean_name(payload.get('name')) or entry['name'],
                         plat=_plat(payload.get('plat')) or entry['plat'], last=time.time())
            self._save(force=True)
            self._take_gone(payload.get('gone'), sender)
            if self.house is None:
                return
            # So a newcomer knows who is here; a beat from one known needs no
            # answer.
            if to == '*' and not (payload.get('hb') and known):
                self._post(sender, 'here', self._here())
        elif kind == 'bye':
            house.gone[sender] = time.time()
            self._forget_device(sender)
            self._save(force=True)
        elif kind == 'drop':
            dropped = payload.get('d')
            if dropped == house.me:
                self._removed(sender)
                return
            if isinstance(dropped, str) and _HEX16.match(dropped):
                house.gone[dropped] = time.time()
                self._forget_device(dropped)
                self._save(force=True)
        self.tell({'type': 'device', 'ev': 'frame', 'd': sender, 'c': tag, 'at': now, 'msg': payload})

    def _on_left(self, frame: dict[str, Any]) -> None:
        tag = frame.get('c')
        gone = self.tags.pop(tag, None) if isinstance(tag, str) else None
        if gone is None:
            return
        house = self.house
        if house is not None and gone in house.seen:
            house.seen[gone]['last'] = time.time()
            self._save(force=True)
        if gone not in self.tags.values():
            self.tell({'type': 'device', 'ev': 'left', 'd': gone})

    def _on_error(self, frame: dict[str, Any]) -> None:
        code, what = str(frame.get('code') or '')[:20], frame.get('do')
        if what == 'pair' or code.startswith('pair-'):
            pairing = self.pairing
            if pairing is not None and pairing.state in ACTIVE and frame.get('p') in (None, pairing.p):
                pairing.state = 'failed'
                pairing.why = {'pair-used': 'used', 'pair-gone': 'ended', 'slow-down': 'busy'}.get(code, 'error')
                self._tell_pair()
        elif what == 'dev':
            self.error = code
            if code == 'route-full':
                self.joined = False
            self._tell_line()

    # --- To the window ----------------------------------------------------------------

    def _tell_line(self) -> None:
        self.tell({'type': 'device', 'ev': 'line', 'status': self._status()})

    def _tell_pair(self) -> None:
        self.tell({'type': 'device', 'ev': 'pair', 'pair': self._pair_view()})


# --- This copy's (main.py starts it; routes/devices.py asks it) --------------------------

_default: Optional[Devices] = None

OFF: dict[str, Any] = {
    'on': False, 'paired': False, 'line': 'down', 'joined': False, 'me': None, 'list': [], 'pair': None,
    'error': '',
}


# Who else hears what the window is told: the Android app, which puts it into
# a page out of sight at once (shell/android/host.py watch_devices).
_also: list[Callable[[dict[str, Any]], None]] = []


def also_tell(listener: Callable[[dict[str, Any]], None]) -> None:
    """*listener* is told every message the window is, from the line's thread."""

    if listener not in _also:
        _also.append(listener)


def _to_window(message: dict[str, Any]) -> None:
    """*message* to the window, from the line's thread."""

    from .routes.common import state  # noqa: PLC0415

    for listener in list(_also):
        try:
            listener(message)
        except Exception:  # noqa: BLE001 - one listener's trouble is not the window's
            pass
    loop = state.loop
    if loop is None:
        return
    try:
        asyncio.run_coroutine_threadsafe(state.connections.broadcast(message), loop)
    except RuntimeError:
        pass  # the app is closing


def _keep_up(dev: Devices) -> None:
    """Devices finding each other, for as long as Dannify runs."""

    while True:
        time.sleep(TICK)
        try:
            dev.tick()
            dev.visit()
        except Exception:  # noqa: BLE001 - next time round
            pass


def start(data_dir: Path) -> Devices:
    """Device control for this copy, on its live line (hub.py)."""

    global _default
    if _default is None:
        from . import hub  # noqa: PLC0415

        _default = Devices(data_dir, hub, _to_window)
        threading.Thread(target=_keep_up, args=(_default,), name='devices', daemon=True).start()
    return _default


def status() -> dict[str, Any]:
    return _default.status() if _default is not None else dict(OFF)


def attach(facts: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    return _default.attach(facts) if _default is not None else dict(OFF)


def post(to: Any, k: Any, body: Any = None) -> str:
    return _default.post(to, k, body) if _default is not None else ''


def send(to: Any, k: Any, body: Any = None) -> bool:
    return bool(post(to, k, body))


def open_pairing() -> Optional[dict[str, Any]]:
    return _default.open_pairing() if _default is not None else None


def join_pairing(code: str) -> dict[str, Any]:
    return _default.join_pairing(code) if _default is not None else {'ok': False, 'why': 'offline'}


def answer(number: Any) -> bool:
    return _default.answer(number) if _default is not None else False


def close_pairing() -> bool:
    return _default.close_pairing() if _default is not None else False


def leave() -> bool:
    return _default.leave() if _default is not None else False


def drop(d: Any) -> bool:
    return _default.drop(d) if _default is not None else False


def start_over() -> bool:
    return _default.start_over() if _default is not None else False


def rename(name: str) -> bool:
    return _default.rename(name) if _default is not None else False
