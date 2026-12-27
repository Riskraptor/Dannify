"""Dannify's listening rooms: the relay every room goes through.

A room is a host and up to MAX_MEMBERS guests. The host's Dannify says what
is playing (which song, where in it, playing or not, what comes next) and
this passes it on; every device plays the song itself, from YouTube or from
its own saved copy. No sound goes through here, nothing is written to disk,
and a room is gone when its people are.

It also tells the time: every device measures how far its clock is from this
one (``ping``/``pong``), so "the host was at 1:02 at 12:00:00.000" means the
same moment everywhere.

And it passes on what people in a room say to each other (``say``): to
those in the room at that moment, and to nobody else. Nothing said is kept,
here or anywhere: someone who comes in later never sees it. Who is typing
(``typing``) and the marks put on a message (``mark``) are passed on the
same way, and kept no more than the messages are. Words for one person
(``private``) go to them and back to the sender, to nobody else, and are not
kept even for the room's own who come back (Relay.private). The device they
reach says so (``private-got``), which is how the sender learns a line that
died unnoticed did not carry them.

How long a code lasts: a room's code lets new people in for CODE_LIFE after
it was made; those already in come back with their own token whatever its
age. The host can make a new code at any time (``renew``), and the old one
lets nobody in from then on. A room nobody is in closes AWAY_GRACE after the
last one went, and its host's key (which brings a room back after this server
restarted) is good for KEY_FRESH after it was last handed out. A member's
token is signed too, and says who they were: for a while after a room is
brought back, they come back as themselves (Relay.signed_in), which is what
lets private chats and co-admins outlive a restart. Codes are not for guessing: an address that tries too many wrong ones waits. Nor can one
address make every room or hold every connection (CREATE_LIMIT,
MAX_PER_ADDRESS); an address is read past the proxies in front
(client_address), never from what a client writes in the header itself.

    python server.py            (PORT from the environment, 8080 by default)

Messages are JSON objects with a ``t`` naming them: ``create`` and ``join``
to come in, then those in ``Relay.act``. A device that says ``"v": 2`` when
it comes in hears the newer messages (``typing``, ``mark``, ``code``) and the
newer reasons a code is refused; one that does not is told what Dannify 4.17
understands, and nothing else. Runs on Render's free plan as the service
dannify-rooms (docs/ROOMS.md, docs/CONTROL.md): it sleeps when nobody is in
a room, and the first device to come wakes it with a plain GET.

The owner's control site (control/) reads how busy it is from ``GET /stats``
with the shared ROOMS_STATS_TOKEN: counts only, never a code or a name.

Every running Dannify from 5.0 also keeps a line open here (``hello``), for
the owner's switches and for device control: one person's devices find each
other on a route named by a hash of a proof only they can make, and what they
say is sealed with a key this never has (``dev-sub``, ``dev``; adding a
device goes through a pairing mailbox, ``pair-open`` and ``pair``).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import time
import urllib.parse
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

log = logging.getLogger('rooms')

ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'  # no 0/O, 1/I
CODE_LEN = 6
MAX_ROOMS = 5000
MAX_MEMBERS = 20
MAX_MESSAGE = 64 * 1024
MAX_QUEUE = 30
# A dropped connection keeps its place this long, to come back with its token.
AWAY_GRACE = 90.0
# After a restart every room is gone, and every device comes back to one at
# once with its token: for this long such tries are not counted as guesses
# (a household behind one address was locked out for minutes).
RESTART_GRACE = 3 * AWAY_GRACE
# Messages a connection may send in RATE_WINDOW seconds.
RATE_LIMIT = 60
RATE_WINDOW = 10.0
# The parts of a picture or a file on its way (media-part) are counted apart:
# a file is many of them in a few seconds, each few answered before the next
# go, and counted with the rest a file of about 2.6 MB closed its sender's
# line half way. Only the parts of an upload the sender has open are counted
# here (what an upload may hold is capped by its size); any other counts as a
# message. The most the owner can let a file be, 50 MB, is about 1100.
PART_LIMIT = 1500
# A room its admin ended is remembered this long (its code and who it was,
# never a name), so its own people coming back are told it ended rather than
# that there is no such room.
ENDED_FOR = 3600
# Joins one address may try in a minute.
JOIN_LIMIT = 20
# Rooms one address may make in CREATE_WINDOW seconds, connections one
# address may hold open at once, and connections everyone together may: so
# nobody can take every room there is, or every connection, alone.
CREATE_LIMIT = 12
CREATE_WINDOW = 600.0
# Mobile networks put many people behind one public address (carrier NAT),
# so an address may hold many connections; it may not open them in a flood.
MAX_PER_ADDRESS = 500
NEW_PER_MINUTE = 120
MAX_CONNECTIONS = 4000
# What may wait to be sent to one connection. A connection that falls this
# far behind loses what can be lost (who is typing, a reaction, a clock
# answer) and is closed if something that cannot be lost has no room: one
# slow phone never holds up the rest of its room.
OUTBOX_SIZE = 256
# Every connection is pinged this often (and closed when no answer comes in
# PING_WAIT): often enough for Cloudflare's 100 s idle limit and to notice a
# phone gone from its room, seldom enough for the free plan's 5 GB a month
# with every running app on the line (about 6.5 MB per app always on).
PING_EVERY = 60
PING_WAIT = 30
DROPPABLE = frozenset({'typing', 'react', 'mark', 'pong', 'private-got'})
# Wrong codes one address may try in FAIL_WINDOW seconds; past that it waits
# until the oldest of them is that old. While everyone together gets more
# than BUSY_FAILS wrong in a minute (somebody guessing from many places), an
# address may get only BUSY_FAIL_LIMIT wrong.
FAIL_LIMIT = 10
FAIL_WINDOW = 600.0
BUSY_FAILS = 300
BUSY_FAIL_LIMIT = 3
REACTIONS = {'🔥', '❤️', '👏', '😂', '😮', '🎉', '💃', '🎶', '🙌', '😍'}
# What a message may be marked with.
MARKS = REACTIONS | {'👍', '😢'}
# Words for one person in the room (``private``): passed to them and echoed to
# whoever sent them, by the same limits as the chat. They go nowhere else: not
# to the others, not into the room's log, not among the messages a member can
# change, and they are never written down or counted. A device says it can
# show them when it comes in ("caps": ["private"]), so nothing is passed to one
# that would drop it without a word; ``ref`` is the sender's own mark, to tell
# which message came back or was refused.
_PRIVATE_REF = re.compile(r'^[A-Za-z0-9_-]{1,24}\Z')
# A device that also says "receipts" tells the sender when it has them
# (``private-got``), and shows the same message once however often it is sent.
# One that does not cannot tell, so it is passed the same message once, from
# what is remembered of it here: its id, this many, never its words.
PRIVATE_IDS_KEPT = 64
# A message sent with a ``ref`` from a reply typed outside the room (a phone's
# notification): if the phone was stopped before it heard the message come
# back, it sends it again. This many are remembered of a room, by who and which.
SAY_REFS_KEPT = 200
# A picture's description for those who cannot see it.
MAX_ALT = 200
# What one message in a room's chat may be, and how often one may be sent.
MAX_SAY = 300
SAY_EVERY = 0.8
# A few said together ("ok", "haha", "wait") pass at once: this many, then
# one each SAY_EVERY. A device from 5.0 is told to wait (too-fast) instead
# of its message being lost.
SAY_BURST = 5
MAX_MENTIONS = 20
# "Typing": passed on at most this often for one person (a device repeats
# it while typing goes on, and every other device lets it go after a few
# seconds without one).
TYPING_EVERY = 2.0
MARK_EVERY = 0.25
# How long a room's code lets new people in, after it was made.
CODE_LIFE = 12 * 3600
# A host's key brings back a room this server forgot (it slept or restarted)
# for this long after it was handed out. The host is handed a new one every
# KEY_REFRESH while it is here.
KEY_FRESH = 30 * 60
KEY_REFRESH = 10 * 60
# Keys from before keys were signed: believed for this long after this server
# started, so the rooms that were going when it was deployed come back.
LEGACY_KEYS_FOR = 30 * 60
# Somebody waiting at a room's door this long is told no.
DOOR_WAIT = 5 * 60
# A code a host replaced with a new one is remembered this long, to tell
# whoever tries it that it was replaced (and to let the room's own people,
# away when it changed, back in).
RETIRED_FOR = 6 * 3600
RENEW_EVERY = 5.0
VERSION = 3
FEATURES = ('typing', 'marks', 'mentions', 'renew', 'expiry', 'roles', 'commands', 'idle', 'edit', 'reply', 'stickers', 'media',
            'beat', 'private', 'captions', 'receipts', 'steady')
# Device control (5.0): one person's devices (a household) share a key made
# on one of them and never sent here. Each copy's line joins its household's
# route with a proof made from that key (dev-sub); the route is known here only
# by a hash of the proof, and what its devices say to each other (dev) is
# sealed with the key: passed on, never read. A new device is added through a
# mailbox the door opens (pair-open) for PAIR_LIFE, carrying PAIR_FRAMES
# sealed frames between it and the first visitor. All of it is in memory only
# and never logged. What the line offers is said in its hi (LINE_FEATURES).
LINE_FEATURES = ('dev', 'pair', 'alive')
# Pings from here are answered on the way by Render's network and never reach
# the app (measured 2026-11-04), so they say nothing of whether it is there: a
# phone frozen or gone stayed on the line, and on its household's route, for as
# long as the network kept answering for it. A line that says it is alive
# (`alive`, from the release after 5.0.0, about once a minute) and then stops is
# closed after ALIVE_WAIT, and its devices are told.
ALIVE_WAIT = 200
# 5.0.0 closes a line it has heard nothing on for 150 s, and our pings not
# reaching it, it closed a healthy one every few minutes, and devices came and
# went from each other's lists. A word every so often keeps those lines open.
QUIET_VERSIONS = ('5.0.0',)
TICK_EVERY = 120
DEV_PER_ROUTE = 12
DEV_BOX = 16 * 1024
# What one connection may send of all this: DEV_RATE frames a second, with a
# burst of DEV_BURST; past that it is told to slow down, and its line stays
# open (well under the 60 in 10 s that close it).
DEV_RATE = 4.0
DEV_BURST = 12
PAIR_LIFE = 300
PAIR_FRAMES = 6
# Pairings one address may open in PAIR_OPEN_WINDOW seconds, and all of them
# open at once.
PAIR_OPENS = 10
PAIR_OPEN_WINDOW = 600.0
MAX_PAIRS = 2000
DEV_KINDS = ('dev-sub', 'dev-unsub', 'dev', 'pair-open', 'pair', 'pair-close')
LINE_KINDS = ('hello', 'applied', 'owner', 'push', 'lyrics', 'fault') + DEV_KINDS
# Errors apps meet (faults.py in the app: what and where, nothing about the
# person), counted here for the owner's site: the same error from many copies
# is one row, with how many copies, on which versions and platforms. Held in
# memory only; each app says at most FAULTS_EACH an hour.
FAULTS_KEPT = 300
FAULTS_SHOWN = 40
FAULTS_EACH = 30
_FAULT_SIG = re.compile(r'^[0-9a-f]{16}\Z')
_FAULT_WHERE = re.compile(r'^[A-Za-z0-9_.:/<>#-]{0,120}\Z')
# 5.0 (devices that say "v": 3): who may do what in a room, set by its admin:
# 'everyone', 'co' (co-admins and the admin) or 'admin'.
PERM_LEVELS = ('everyone', 'co', 'admin')
DEFAULT_PERMS = {'control': 'co', 'queue': 'everyone', 'chat': 'everyone', 'media': 'everyone', 'invite': 'everyone'}
# What a member may ask the admin's device to do, and the permission each needs.
COMMANDS = {'play': 'control', 'pause': 'control', 'next': 'control', 'prev': 'control', 'seek': 'control',
            'queue': 'queue'}
# Music paused this long: everyone is reminded; this long, the music session
# ends to free the room (the room and its chat stay). The owner's control
# file can set both (``limits``), and the edit window below.
IDLE_REMIND = 10 * 60
IDLE_END = 30 * 60
# How long after it was sent a message may be edited or unsent by its writer.
EDIT_WINDOW = 60
# Messages a room remembers (who wrote each, and when), for edits and replies.
SAID_KEPT = 300
# Pictures and files sent to a room (from 5.0): sent in parts on the room's
# line, held in memory for MEDIA_KEPT, and fetched by those in the room at
# /m/<id> (an id nobody can guess). The owner's limits say how big each may
# be (image_max, file_max); all of them together, and a room's, are capped.
MEDIA_PART = 45_000
MEDIA_KEPT = 30 * 60
MEDIA_STALL = 120
MEDIA_TOTAL = 96 * 1024 * 1024
MEDIA_PER_ROOM = 24 * 1024 * 1024
IMAGE_MAX = 1_500_000
FILE_MAX = 8_000_000
IMAGE_TYPES = {
    'image/jpeg': (b'\xff\xd8\xff',),
    'image/png': (b'\x89PNG\r\n\x1a\n',),
    'image/gif': (b'GIF87a', b'GIF89a'),
    'image/webp': (b'RIFF',),
}
_MIME = re.compile(r'^[a-z0-9][a-z0-9.+-]{0,40}/[a-z0-9][a-z0-9.+-]{0,60}$')
_PREVIEW = re.compile(r'^data:image/(?:jpeg|webp|png);base64,[A-Za-z0-9+/]+={0,2}$')
_MEDIA_ID = re.compile(r'^[A-Za-z0-9_-]{24}$')
_FILE_NAME_BAD = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]')
# The words of the latest messages, held in memory while the room is open,
# for a device of the room's own coming back after its line dropped (a
# phone put away): it is given what it missed. Nobody new is shown them.
CHAT_LOG = 100
# The owner's control site reads the counts with this (GET /stats); unset,
# there are none to read.
STATS_TOKEN = 'ROOMS_STATS_TOKEN'
# What hosts' keys are signed with. Unset, a secret made from the stats
# token, so keys still hold across a restart; with neither, one made at
# start (a room is then not brought back after a restart: its host gets a
# new code).
SECRET = 'ROOMS_SECRET'

# Every running Dannify (5.0 on) keeps a line open here (``hello``): the
# owner's switches reach it the moment they are published (``push``, sent by
# the owner's site with the shared token), and it says what it applied
# (``applied``), so the owner sees how many have it. What is pushed is the
# signed file itself: each app checks the signature, as it does for a file it
# fetched, so this passes files on and believes none of them.
PUSH_KINDS = ('control', 'base', 'support')
# Lyrics an app sends for the owner to look over: passed on to the owner's
# site (CONTROL_URL, /api/lyrics, with the stats token), one a minute from
# each app, and only so many on their way at once. The site may be asleep:
# it is asked again while it wakes.
CONTROL_URL = 'CONTROL_URL'
CONTROL_DEFAULT = 'https://dannify-control.onrender.com'
LYRICS_EVERY = 60.0
LYRICS_ON_THE_WAY = 20
LYRICS_TRIES = (0, 45, 120)
_VIDEO_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
_HEX32 = re.compile(r'^[0-9a-f]{32}$')
PLATFORMS = ('windows', 'macos', 'linux', 'android', 'web')
# Versions of each kind whose "applied" counts are kept.
APPLIED_KEPT = 5
LIVE_SITE = 'https://dannify-live.onrender.com'

_YT_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
_APP_ID = re.compile(r'^[A-Za-z0-9_-]{16,64}$')
_APP_VERSION = re.compile(r'^\d{1,3}(\.\d{1,4}){1,3}$')
_B64 = re.compile(r'^[A-Za-z0-9+/=_-]{1,60000}$')
_CODE = re.compile(rf'^[{ALPHABET}]{{{CODE_LEN}}}$')
_MSG_ID = re.compile(r'^[0-9a-f]{8}$')
# A member's signed token: which room (it keeps this through a new code), who,
# and the signature. Anything else is a token from before these, or none.
_TOKEN = re.compile(r'^m1\.([0-9a-f]{12})\.([0-9a-f]{8})\.([0-9a-f]{32})\Z')
_STICKER = re.compile(r'^[a-z0-9_-]{1,20}/[a-z0-9_-]{1,40}$')
_HIDDEN = re.compile(r'[\x00-\x1f\x7f‪-‮⁦-⁩]')
# A route's proof and a pairing's mailbox: 16 bytes in lower-case hex. A box:
# base64url, as sealed by the app.
_DEV_ID = re.compile(r'^[0-9a-f]{32}\Z')
_DEV_BOX = re.compile(r'^[A-Za-z0-9_-]+={0,2}\Z')


def now_ms() -> int:
    return int(time.time() * 1000)


# The proxies a request passes on its way here: Cloudflare in front of
# Render (www.cloudflare.com/ips), and Render's own, on private addresses.
# Each adds the address it was reached from to X-Forwarded-For, so read
# from the right, the first address that is none of these is the client's.
# What a client writes into the header itself sits to the left of that, and
# is never reached.
_PROXIES = tuple(ipaddress.ip_network(net) for net in (
    '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10', '127.0.0.0/8', '169.254.0.0/16',
    '::1/128', 'fc00::/7', 'fe80::/10',
    '173.245.48.0/20', '103.21.244.0/22', '103.22.200.0/22', '103.31.4.0/22', '141.101.64.0/18',
    '108.162.192.0/18', '190.93.240.0/20', '188.114.96.0/20', '197.234.240.0/22', '198.41.128.0/17',
    '162.158.0.0/15', '104.16.0.0/13', '104.24.0.0/14', '172.64.0.0/13', '131.0.72.0/22',
    '2400:cb00::/32', '2606:4700::/32', '2803:f800::/32', '2405:b500::/32', '2405:8100::/32',
    '2a06:98c0::/29', '2c0f:f248::/32',
))


def _proxy(address: Any) -> bool:
    return any(address in net for net in _PROXIES if net.version == address.version)


def client_address(forwarded: str, peer: str) -> str:
    """Who is asking: the right-most address in X-Forwarded-For (and the
    connection itself) that is not a proxy on the way. With none, the
    connection's own address. The first entry was used before, and that is
    whatever the client chose to send."""

    hops = [part.strip() for part in str(forwarded or '').split(',') if part.strip()][-20:]
    for i, text in enumerate(reversed([*hops, peer])):
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            if i == 0:
                continue  # a connection with no address of its own (a test's)
            break
        if not _proxy(address):
            return str(address)
    return peer or '?'


def clean_name(value: Any) -> str:
    text = _HIDDEN.sub('', str(value or '')).strip()
    return text[:32] or 'Listener'


def clean_text(value: Any) -> str:
    """A chat message: one paragraph of plain text, the length of a few
    sentences."""

    text = re.sub(r'[\x00-\x08\x0b-\x1f\x7f‪-‮⁦-⁩]', '', str(value or ''))
    text = re.sub(r'\n{3,}', '\n\n', text).strip()
    return text[:MAX_SAY]


def clean_code(value: Any) -> str:
    return re.sub(r'[\s-]', '', str(value or '')).upper()


def can_private(msg: dict[str, Any]) -> bool:
    caps = msg.get('caps')
    return isinstance(caps, list) and 'private' in caps


def can_receipts(msg: dict[str, Any]) -> bool:
    caps = msg.get('caps')
    return isinstance(caps, list) and 'receipts' in caps


def can_changes(msg: dict[str, Any]) -> bool:
    """A device that, coming back, takes the edits and unsends of messages it
    already has (and leaves out those it never had)."""

    caps = msg.get('caps')
    return isinstance(caps, list) and 'changes' in caps


# Half of a pair of UTF-16 surrogates, alone: JSON lets a client write one
# (\ud83d), and a text with one in it cannot be sent on as UTF-8. The library
# then closed every connection it was passed to (a name or a message cut in
# the middle of an emoji broke the room for everyone in it, and again for each
# one coming back to its log). Replaced where it comes in.
_ESCAPED_SURROGATE = re.compile(r'\\u[dD][89a-fA-F]')
_SURROGATE = re.compile('[\ud800-\udfff]')


def scrub(value: Any) -> Any:
    """*value* with every lone surrogate in its strings made U+FFFD."""

    if isinstance(value, str):
        return _SURROGATE.sub('\ufffd', value) if _SURROGATE.search(value) else value
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if isinstance(value, dict):
        return {scrub(k): scrub(v) for k, v in value.items()}
    return value


def version_of(msg: dict[str, Any]) -> int:
    v = msg.get('v')
    if isinstance(v, int) and not isinstance(v, bool):
        return 3 if v >= 3 else 2 if v >= 2 else 1
    return 1


def clean_track(value: Any) -> Optional[dict[str, Any]]:
    """A song as rooms pass it on, with nothing else in it."""

    if not isinstance(value, dict):
        return None
    vid = value.get('id')
    title = str(value.get('title') or '')[:200]
    if not (isinstance(vid, str) and _YT_ID.match(vid)) and not title:
        return None
    cover = value.get('cover')
    duration = value.get('duration')
    return {
        'id': vid if isinstance(vid, str) and _YT_ID.match(vid) else '',
        'title': title,
        'artist': str(value.get('artist') or '')[:200],
        'album': str(value.get('album') or '')[:200],
        'cover': cover if isinstance(cover, str) and cover.startswith('https://') and len(cover) < 600 else '',
        'duration': float(duration) if isinstance(duration, (int, float)) and 0 <= duration < 86400 else 0,
    }


def clean_state(value: Any) -> Optional[dict[str, Any]]:
    if not isinstance(value, dict):
        return None
    pos = value.get('pos')
    at = value.get('at')
    rate = value.get('rate')
    queue = value.get('queue')
    return {
        'track': clean_track(value.get('track')),
        'playing': bool(value.get('playing')),
        'pos': float(pos) if isinstance(pos, (int, float)) and 0 <= pos < 86400 else 0.0,
        'at': int(at) if isinstance(at, (int, float)) and at > 0 else now_ms(),
        'rate': float(rate) if isinstance(rate, (int, float)) and 0.25 <= rate <= 4 else 1.0,
        'queue': [t for t in (clean_track(q) for q in (queue if isinstance(queue, list) else [])[:MAX_QUEUE]) if t],
        'rev': int(value.get('rev') or 0) if isinstance(value.get('rev'), int) else 0,
    }


def clean_beat(msg: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Where the room's song is now (a host from 5.0 says it every few
    seconds; the song and the queue only when they change)."""

    pos, at, rate, rev = msg.get('pos'), msg.get('at'), msg.get('rate', 1), msg.get('rev')
    if not (isinstance(pos, (int, float)) and not isinstance(pos, bool) and 0 <= pos < 86400):
        return None
    return {
        'playing': bool(msg.get('playing')),
        'pos': float(pos),
        'at': int(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and at > 0 else now_ms(),
        'rate': float(rate) if isinstance(rate, (int, float)) and not isinstance(rate, bool) and 0.25 <= rate <= 4 else 1.0,
        'rev': int(rev) if isinstance(rev, int) and not isinstance(rev, bool) else 0,
    }


def _key_secret() -> bytes:
    given = os.environ.get(SECRET, '').strip() or os.environ.get(STATS_TOKEN, '').strip()
    if given:
        return hashlib.sha256(b'dannify-rooms-key\0' + given.encode('utf-8')).digest()
    return secrets.token_bytes(32)


def _b36(n: int) -> str:
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    out = ''
    while True:
        n, r = divmod(n, 36)
        out = digits[r] + out
        if not n:
            return out


@dataclass
class _Close:
    code: int
    reason: str


class Outbox:
    """What is to be sent to one connection, sent in order by a task of its
    own, so whoever sends never waits on how fast this one reads."""

    def __init__(self, ws: Any, size: int = 0) -> None:
        self.ws = ws
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=size or OUTBOX_SIZE)
        self.dropped = 0
        self.task = asyncio.get_running_loop().create_task(self._write())

    def put(self, message: Any, droppable: bool = False) -> bool:
        """Queue *message* (a dict, or JSON text); whether it was queued."""

        text = message if isinstance(message, str) else json.dumps(message, ensure_ascii=False)
        try:
            self.queue.put_nowait(text)
            return True
        except asyncio.QueueFull:
            if droppable:
                self.dropped += 1
            else:
                self._close_now(1013, 'too slow')
            return False

    def close(self, code: int, reason: str) -> None:
        """Close once what is already queued has gone."""

        try:
            self.queue.put_nowait(_Close(code, reason))
        except asyncio.QueueFull:
            self._close_now(code, reason)

    def _close_now(self, code: int, reason: str) -> None:
        self.task.cancel()
        asyncio.get_running_loop().create_task(self._safe_close(code, reason))

    async def _safe_close(self, code: int, reason: str) -> None:
        try:
            await self.ws.close(code, reason)
        except Exception:
            pass

    async def _write(self) -> None:
        while True:
            item = await self.queue.get()
            try:
                if isinstance(item, _Close):
                    await self.ws.close(item.code, item.reason)
                    return
                await self.ws.send(item)
            except ConnectionClosed:
                return
            except Exception:
                log.debug('a message could not be sent', exc_info=True)
                return

    def stop(self) -> None:
        self.task.cancel()


@dataclass
class App:
    """A running Dannify on the line: who it is (a random id it made for
    itself, never a person's), what it runs on, and what it applied."""

    id: str
    platform: str
    version: str
    device: str = ''
    since: float = field(default_factory=time.time)


@dataclass
class Pairing:
    """A mailbox for adding a device to a household: the door that opened
    it, the first visitor to write to it, the frames that went between them,
    and when it was opened. Spent once used, and kept till its life ends only
    to tell whoever tries the code again that it was used."""

    door: Any
    at: float = field(default_factory=time.time)
    visitor: Any = None
    frames: int = 0
    spent: bool = False


def clean_app(value: Any) -> Optional[App]:
    if not isinstance(value, dict):
        return None
    app_id = value.get('id')
    platform = str(value.get('platform') or '').lower()
    version = str(value.get('version') or '')
    if not (isinstance(app_id, str) and _APP_ID.match(app_id)) or platform not in PLATFORMS:
        return None
    if not _APP_VERSION.match(version):
        version = '?'
    device = _HIDDEN.sub('', str(value.get('device') or '')).strip()[:40]
    return App(id=app_id, platform=platform, version=version, device=device)


def clean_lyrics(msg: dict[str, Any], app_id: str) -> Optional[dict[str, Any]]:
    """Lyrics as the owner's site takes them (control/lyrics.py), or None."""

    video_id, title, artist = msg.get('video_id'), msg.get('title'), msg.get('artist', '')
    lines, synced = msg.get('lines'), msg.get('synced')
    if not (isinstance(video_id, str) and _VIDEO_ID.match(video_id) and _HEX32.match(app_id)):
        return None
    if not isinstance(title, str) or not isinstance(artist, str) or not isinstance(synced, bool):
        return None
    title, artist = _HIDDEN.sub('', title).strip()[:200], _HIDDEN.sub('', artist).strip()[:200]
    if not title or not isinstance(lines, list) or not 1 <= len(lines) <= 400:
        return None
    out: list[dict[str, Any]] = []
    last = 0.0
    for line in lines:
        if not isinstance(line, dict) or not isinstance(line.get('text', ''), str):
            return None
        at = line.get('t')
        if synced:
            if not isinstance(at, (int, float)) or isinstance(at, bool) or not last <= at <= 21600:
                return None
            last = float(at)
        elif at is not None:
            return None
        out.append({'t': round(float(at), 3) if synced else None, 'text': _HIDDEN.sub('', line['text'])[:300]})
    if not any(line['text'].strip() for line in out):
        return None
    return {
        'video_id': video_id, 'title': title, 'artist': artist, 'lines': out, 'synced': synced,
        'from_app': app_id, 'submitted_at': int(time.time()),
    }


def post_json(url: str, body: bytes, token: str) -> int:
    """POST *body* to *url* with the token; the status, or 0 for none."""

    import urllib.error
    import urllib.request

    request = urllib.request.Request(url, data=body, method='POST', headers={
        'Content-Type': 'application/json', 'Authorization': f'Bearer {token}', 'User-Agent': 'dannify-hub',
    })
    try:
        with urllib.request.urlopen(request, timeout=90) as answer:
            return answer.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:
        return 0


def clean_push(msg: dict[str, Any]) -> Optional[dict[str, Any]]:
    kind, version, raw, sig = msg.get('kind'), msg.get('version'), msg.get('raw'), msg.get('sig')
    if kind not in PUSH_KINDS or not isinstance(version, int) or isinstance(version, bool) or version < 1:
        return None
    if not (isinstance(raw, str) and _B64.match(raw) and isinstance(sig, str) and _B64.match(sig)):
        return None
    return {'kind': kind, 'version': version, 'raw': raw, 'sig': sig}


@dataclass
class Member:
    id: str
    name: str
    token: str
    ws: Optional[ServerConnection] = None
    v: int = 1
    joined: float = field(default_factory=time.time)
    away_since: Optional[float] = None
    last_reaction: float = 0.0
    last_said: float = 0.0
    say_left: float = float(SAY_BURST)
    last_mark: float = 0.0
    typing: bool = False
    typing_at: float = 0.0
    can_private: bool = False
    receipts: bool = False
    changes: bool = False
    # Which private messages this device was passed, when it cannot tell itself.
    private_ids: deque[str] = field(default_factory=lambda: deque(maxlen=PRIVATE_IDS_KEPT))

    def public(self, host_id: str, cos: Any = ()) -> dict[str, Any]:
        role = 'admin' if self.id == host_id else 'co' if self.id in cos else 'member'
        out = {'id': self.id, 'name': self.name, 'host': self.id == host_id, 'away': self.ws is None, 'role': role}
        if self.can_private:
            out['private'] = True
        if self.receipts:
            out['receipts'] = True
        return out


@dataclass
class Media:
    """A picture or a file on its way to a room, or there to be fetched."""

    def __init__(self, mid: str, room: 'Room', owner: str, kind: str, name: str, mime: str, size: int,
                 w: int, h: int, preview: str, re_id: str, caption: str = '', alt: str = '') -> None:
        self.id, self.room, self.owner, self.kind, self.name, self.mime = mid, room, owner, kind, name, mime
        self.size, self.w, self.h, self.preview, self.re = size, w, h, preview, re_id
        self.caption, self.alt = caption, alt
        self.data = bytearray()
        self.parts = 0
        self.done = False
        self.at = time.time()
        self.said = ''

    def meta(self) -> dict[str, Any]:
        out: dict[str, Any] = {'id': self.id, 'kind': self.kind, 'name': self.name, 'mime': self.mime, 'size': self.size}
        if self.w and self.h:
            out['w'], out['h'] = self.w, self.h
        if self.preview:
            out['preview'] = self.preview
        if self.alt:
            out['alt'] = self.alt
        return out


def clean_file_name(value: Any) -> str:
    name = _FILE_NAME_BAD.sub('', str(value or '')).strip().strip('.')
    return name[-120:]


@dataclass
class Room:
    code: str
    host: str
    # When this code was made: it lets new people in for CODE_LIFE from then.
    code_at: float = field(default_factory=time.time)
    members: dict[str, Member] = field(default_factory=dict)
    pending: dict[str, Member] = field(default_factory=dict)
    state: Optional[dict[str, Any]] = None
    ask: bool = False
    chat: bool = True  # the host can turn the room's chat off
    created: float = field(default_factory=time.time)
    key_sent: float = 0.0
    renewed: float = 0.0
    # A key from before keys were signed, that brought this room back.
    legacy_key: str = ''
    # 5.0: what members may do, the co-admins, since when the music is
    # paused (and whether everyone was reminded), and the recent messages.
    perms: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_PERMS))
    cos: set[str] = field(default_factory=set)
    paused_since: Optional[float] = None
    reminded: bool = False
    said: dict[str, tuple[str, float]] = field(default_factory=dict)
    log: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=CHAT_LOG))
    # Who this room is through a new code and a restart, as its members' signed
    # tokens say; when it was brought back after this server forgot it (its
    # people come back as themselves for RESTART_GRACE after that); who may not
    # (they left or were removed); and the ``ref`` of each message that gave one.
    uid: str = field(default_factory=lambda: secrets.token_hex(6))
    back_at: float = 0.0
    barred: set[str] = field(default_factory=set)
    say_refs: dict[str, str] = field(default_factory=dict)
    # Of the barred, those the admin removed: one away when it happened (a
    # phone put away) used to come straight back in on its token.
    removed: set[str] = field(default_factory=set)


class Relay:
    def __init__(self) -> None:
        self.started = time.time()
        self.rooms: dict[str, Room] = {}
        self.joins: dict[str, list[float]] = {}
        self.fails: dict[str, list[float]] = {}
        self.creates: dict[str, list[float]] = {}
        # Connections open now, per address.
        self.open: dict[str, int] = {}
        self.busy: list[float] = []
        # Codes replaced by a host's new one: code -> (when, the room).
        self.retired: dict[str, tuple[float, Room]] = {}
        # Codes of rooms their admin ended: code -> (when, the room's uid).
        self.ended: dict[str, tuple[float, str]] = {}
        self.secret = _key_secret()
        self.started = time.time()
        # Each connection's queue of what is to be sent to it, and when each
        # address opened its connections in the last minute.
        self.outboxes: dict[Any, Outbox] = {}
        self.opened: dict[str, list[float]] = {}
        # The apps on the line, the owner's site when it is, the newest file
        # of each kind, and which apps applied which version of each.
        self.apps: dict[Any, App] = {}
        self.owners: set[Any] = set()
        self.latest: dict[str, dict[str, Any]] = {}
        self.applied: dict[str, dict[int, set[str]]] = {}
        # Errors apps met, by signature, and how many each app said this hour.
        self.faults: dict[str, dict[str, Any]] = {}
        self.fault_counts: dict[str, list[float]] = {}
        # When each app last sent lyrics, and how many are on their way.
        self.lyrics_at: dict[str, float] = {}
        self.lyrics_going = 0
        # Pictures and files sent to rooms, and the bytes they hold.
        self.media: dict[str, Media] = {}
        self.media_bytes = 0
        # Device control: each route's connections with their tags, each
        # connection's route and tag, what each may still send (credit, and
        # when it was counted), the pairings, and when each address opened
        # them.
        self.routes: dict[str, dict[Any, str]] = {}
        self.on_route: dict[Any, tuple[str, str]] = {}
        self.dev_credit: dict[Any, tuple[float, float]] = {}
        # When each line that says it is alive last said so.
        self.alive: dict[Any, float] = {}
        self.ticked_at = time.time()
        self.pairs: dict[str, Pairing] = {}
        self.pair_opens: dict[str, list[float]] = {}

    # --- Sending -----------------------------------------------------------
    # Nothing here waits on a connection: each has its own queue (Outbox).

    def out(self, ws: Any, message: dict[str, Any]) -> None:
        box = self.outboxes.get(ws)
        if box is not None:
            box.put(message, droppable=message.get('t') in DROPPABLE)

    def close_after(self, ws: Any, code: int, reason: str) -> None:
        """Close *ws* once what is queued for it has gone."""

        box = self.outboxes.get(ws)
        if box is not None:
            box.close(code, reason)

    async def send(self, member: Optional[Member], message: dict[str, Any]) -> None:
        if member is not None and member.ws is not None:
            self.out(member.ws, message)

    async def broadcast(self, room: Room, message: dict[str, Any], skip: Optional[str] = None, v: int = 1) -> None:
        """*message* to everyone in *room* (from version *v*), encoded once."""

        text = json.dumps(message, ensure_ascii=False)
        droppable = message.get('t') in DROPPABLE
        for m in list(room.members.values()):
            if m.id != skip and m.v >= v and m.ws is not None:
                box = self.outboxes.get(m.ws)
                if box is not None:
                    box.put(text, droppable=droppable)

    async def tell_members(self, room: Room) -> None:
        await self.broadcast(room, {
            't': 'members',
            'host': room.host,
            'members': [m.public(room.host, room.cos) for m in room.members.values()],
            'ask': room.ask,
            'chat': room.chat,
            'perms': room.perms,
        })

    def code_ends(self, room: Room) -> int:
        return int((room.code_at + CODE_LIFE) * 1000)

    def welcome(self, room: Room, member: Member) -> dict[str, Any]:
        out = {
            't': 'room',
            'v': VERSION,
            'features': list(FEATURES),
            'code': room.code,
            'codeEnds': self.code_ends(room),
            'grace': int(AWAY_GRACE),
            'you': {'id': member.id, 'name': member.name},
            'token': member.token,
            'host': room.host,
            'members': [m.public(room.host, room.cos) for m in room.members.values()],
            'state': room.state,
            'ask': room.ask,
            'chat': room.chat,
            'perms': room.perms,
            'now': now_ms(),
        }
        if member.id == room.host:
            out['key'] = self.key_for(room)
        if self.brought_back(room):
            out['restored'] = True
        return out

    # --- Keys ----------------------------------------------------------------
    # A host's key says which code it is for, when that code was made and
    # when the key was handed out, signed: it brings that room back, with
    # that code, for KEY_FRESH, and nothing else.

    def sign(self, code: str, code_at: int, issued: int) -> str:
        return hmac.new(self.secret, f'{code}.{code_at}.{issued}'.encode(), hashlib.sha256).hexdigest()[:32]

    def key_for(self, room: Room) -> str:
        issued = int(time.time())
        room.key_sent = time.time()
        code_at = int(room.code_at)
        return f'k2.{_b36(code_at)}.{_b36(issued)}.{self.sign(room.code, code_at, issued)}'

    def key_made_at(self, code: str, key: str) -> Optional[float]:
        """When the code *key* is for was made, if it is a good key for
        *code* and fresh enough; else None."""

        parts = key.split('.')
        if len(parts) != 4 or parts[0] != 'k2':
            return None
        try:
            code_at, issued = int(parts[1], 36), int(parts[2], 36)
        except ValueError:
            return None
        if not secrets.compare_digest(parts[3], self.sign(code, code_at, issued)):
            return None
        now = time.time()
        if now - issued > KEY_FRESH or issued > now + 300 or code_at > now + 300:
            return None
        return float(code_at)

    def legacy(self, key: str) -> bool:
        return not key.startswith('k2.') and len(key) >= 16 and time.time() - self.started < LEGACY_KEYS_FOR

    # --- Who came back -------------------------------------------------------
    # A member's token is signed, and names the room and the member. When this
    # server forgets (a restart, a deploy), a token it signed still proves who
    # it was handed to, where a name never could: so everyone comes back under
    # their own id, and what was between them (a private chat, being a
    # co-admin) means what it did. Devices keep a token as they always have,
    # without reading it. With no lasting secret (see SECRET) a signature does
    # not outlive a restart, and they come back as new people, as before.

    def token_for(self, room_uid: str, member_id: str) -> str:
        return f'm1.{room_uid}.{member_id}.{self.token_sign(room_uid, member_id)}'

    def token_sign(self, room_uid: str, member_id: str) -> str:
        return hmac.new(self.secret, f'member.{room_uid}.{member_id}'.encode(), hashlib.sha256).hexdigest()[:32]

    def token_says(self, token: str) -> Optional[tuple[str, str]]:
        """The room and the member a token was signed for; else None."""

        found = _TOKEN.match(token)
        if found is None or not secrets.compare_digest(found[3], self.token_sign(found[1], found[2])):
            return None
        return found[1], found[2]

    def brought_back(self, room: Room) -> bool:
        return room.back_at > 0 and time.time() - room.back_at < RESTART_GRACE

    def signed_in(self, room: Room, token: str) -> Optional[str]:
        """The id of a member of *room* this server forgot, if *token* proves
        it, the room came back a moment ago, and they did not leave since."""

        said = self.token_says(token)
        if said is None or said[0] != room.uid or not self.brought_back(room) or said[1] in room.barred:
            return None
        return said[1] if said[1] not in room.members else None

    # --- Rooms ---------------------------------------------------------------

    def new_code(self) -> str:
        for _ in range(50):
            code = ''.join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
            if code not in self.rooms and code not in self.retired and code not in self.ended:
                return code
        raise RuntimeError('no free room code')

    def wait_before_trying(self, address: str) -> int:
        """Seconds *address* must wait before it may try a code; 0 when it
        may now (and this try is counted)."""

        now = time.time()
        tries = [t for t in self.joins.get(address, []) if t > now - 60]
        fails = [t for t in self.fails.get(address, []) if t > now - FAIL_WINDOW]
        if fails:
            self.fails[address] = fails
        else:
            self.fails.pop(address, None)
        self.busy = [t for t in self.busy if t > now - 60]
        limit = BUSY_FAIL_LIMIT if len(self.busy) >= BUSY_FAILS else FAIL_LIMIT
        if len(fails) >= limit:
            return int(fails[-limit] + FAIL_WINDOW - now) + 1
        if len(tries) >= JOIN_LIMIT:
            self.joins[address] = tries
            return int(tries[-JOIN_LIMIT] + 60 - now) + 1
        tries.append(now)
        self.joins[address] = tries
        if len(self.joins) > 10000:
            self.joins = {a: t for a, t in self.joins.items() if t and t[-1] > now - 60}
        return 0

    def wait_before_making(self, address: str) -> int:
        """Seconds *address* must wait before it may make a room; 0 when it
        may now (and this one is counted)."""

        now = time.time()
        made = [t for t in self.creates.get(address, []) if t > now - CREATE_WINDOW]
        if len(made) >= CREATE_LIMIT:
            self.creates[address] = made
            return int(made[-CREATE_LIMIT] + CREATE_WINDOW - now) + 1
        made.append(now)
        self.creates[address] = made
        if len(self.creates) > 10000:
            self.creates = {a: t for a, t in self.creates.items() if t and t[-1] > now - CREATE_WINDOW}
        return 0

    def failed(self, address: str) -> None:
        now = time.time()
        self.fails.setdefault(address, []).append(now)
        self.busy.append(now)
        if len(self.fails) > 10000:
            self.fails = {a: t for a, t in self.fails.items() if t and t[-1] > now - FAIL_WINDOW}

    async def refuse(self, ws: ServerConnection, v: int, code: str, **extra: Any) -> None:
        # What a device from before these reasons understands: no such room.
        if v < 2 and code in ('old-code', 'code-ended'):
            code = 'no-room'
        self.out(ws, {'t': 'error', 'code': code, **extra})

    async def create(self, ws: ServerConnection, msg: dict[str, Any], address: str = '') -> Optional[tuple[Room, Member]]:
        name = clean_name(msg.get('name'))
        v = version_of(msg)
        code = clean_code(msg.get('code'))
        key = str(msg.get('key') or '')[:200]
        room = self.rooms.get(code) if code else None
        if room is not None:
            # The host coming back to its room.
            host = room.members.get(room.host)
            token = str(msg.get('token') or '')
            # Its key, and either the host's own token or a host that is
            # away: a host that handed the room on does not take it back
            # from whoever has it now.
            good_key = self.key_made_at(code, key) is not None or (
                bool(room.legacy_key) and secrets.compare_digest(key, room.legacy_key)
            )
            ok = good_key and (
                host is None or host.ws is None or (bool(token) and secrets.compare_digest(token, host.token))
            )
            if not ok:
                self.out(ws, {'t': 'error', 'code': 'taken'})
                return None
            if host is None:
                host = Member(id=room.host, name=name, token=self.token_for(room.uid, room.host))
                room.members[host.id] = host
            host.v = v
            host.can_private = can_private(msg)
            host.receipts = can_receipts(msg)
            host.changes = can_changes(msg)
            back = bool(token) and secrets.compare_digest(token, host.token)
            await self.replace(room, host, ws)
            self.out(ws, self.welcome(room, host))
            if back:
                self.missed(ws, room, host, msg)
            await self.tell_members(room)
            return room, host
        wait = self.wait_before_making(address)
        if wait:
            self.out(ws, {'t': 'error', 'code': 'slow-down', 'wait': wait})
            return None
        if len(self.rooms) >= MAX_ROOMS:
            self.out(ws, {'t': 'error', 'code': 'full'})
            return None
        # A host whose room this server forgot (it slept, or restarted)
        # gets the same code back while its key is fresh, so its guests'
        # code still works; otherwise a new code.
        code_at: Optional[float] = None
        legacy_key = ''
        if code and _CODE.match(code) and code not in self.retired:
            code_at = self.key_made_at(code, key)
            if code_at is None and self.legacy(key):
                code_at, legacy_key = time.time(), key
        if code_at is None:
            code, code_at = self.new_code(), time.time()
        # And with its host's signed token, the room it was: everyone in it
        # comes back as themselves.
        token = str(msg.get('token') or '')
        was = self.token_says(token) if code == clean_code(msg.get('code')) else None
        room = Room(code=code, host='', code_at=code_at, ask=bool(msg.get('ask')), legacy_key=legacy_key)
        if was is not None:
            room.uid, room.back_at = was[0], time.time()
        host_id = was[1] if was is not None else secrets.token_hex(4)
        host = Member(id=host_id, name=name, token=self.token_for(room.uid, host_id), ws=ws, v=v, can_private=can_private(msg), receipts=can_receipts(msg),
                      changes=can_changes(msg))
        room.host = host.id
        room.members[host.id] = host
        self.rooms[code] = room
        self.out(ws, self.welcome(room, host))
        log.info('room made (%d rooms)', len(self.rooms))
        return room, host

    def missed(self, ws: ServerConnection, room: Room, member: Member, msg: dict[str, Any]) -> None:
        """What was said after *since* (the relay's ms of the last message
        the device saw), for a device from 5.0 coming back."""

        since = msg.get('since')
        if member.v < 3 or isinstance(since, bool) or not isinstance(since, (int, float)) or since <= 0:
            return
        # A device that takes them is given the edits and unsends made since,
        # of messages it saw before (an unsent one stayed on its screen). One
        # that does not would show them as new: it gets what it always did.
        items = [
            {k: val for k, val in item.items() if k != 'changed'}
            for item in room.log
            if item['at'] > since or (member.changes and item.get('changed', 0) > since)
        ]
        if items:
            self.out(ws, {'t': 'history', 'items': items})

    def room_for(self, code: str) -> tuple[Optional[Room], bool]:
        """The room *code* opens, and whether that code was replaced by a
        newer one (which lets in only the room's own people)."""

        room = self.rooms.get(code)
        if room is not None:
            return room, False
        old = self.retired.get(code)
        if old is not None and self.rooms.get(old[1].code) is old[1]:
            return old[1], True
        return None, code in self.retired

    async def join(self, ws: ServerConnection, msg: dict[str, Any], address: str) -> Optional[tuple[Room, Member]]:
        code = clean_code(msg.get('code'))
        v = version_of(msg)
        room, replaced = self.room_for(code)
        token = str(msg.get('token') or '')
        # Somebody of the room's own, coming back: whatever the code's age,
        # and however many wrong codes others at this address tried.
        if room is not None and token:
            for member in room.members.values():
                if secrets.compare_digest(token, member.token):
                    member.v = v
                    member.can_private = can_private(msg)
                    member.receipts = can_receipts(msg)
                    member.changes = can_changes(msg)
                    await self.replace(room, member, ws)
                    self.out(ws, self.welcome(room, member))
                    self.missed(ws, room, member, msg)
                    await self.tell_members(room)
                    return room, member
            said = self.token_says(token)
            # Removed by the admin while away (a phone put away): told so, as
            # it would have been there, instead of being let straight back in.
            # Every Dannify since rooms began understands "kicked".
            if said is not None and said[0] == room.uid and said[1] in room.removed:
                self.out(ws, {'t': 'kicked'})
                return None
            # One of them from before this server forgot the room: as themselves.
            back = self.signed_in(room, token) if len(room.members) + len(room.pending) < MAX_MEMBERS else None
            if back is not None:
                member = Member(id=back, name=clean_name(msg.get('name')), token=token, ws=ws, v=v, can_private=can_private(msg), receipts=can_receipts(msg),
                                changes=can_changes(msg))
                room.members[back] = member
                self.out(ws, self.welcome(room, member))
                await self.tell_members(room)
                return room, member
        if room is None and token:
            # Coming back to a room its admin ended meanwhile: told it ended
            # (which every Dannify understands), not that there is no such
            # room, and not counted as a guess.
            gone = self.ended.get(code)
            said = self.token_says(token) if gone is not None else None
            if gone is not None and said is not None and said[0] == gone[1]:
                self.out(ws, {'t': 'ended'})
                return None
        wait = self.wait_before_trying(address)
        if wait:
            self.out(ws, {'t': 'error', 'code': 'slow-down', 'wait': wait})
            return None
        if room is None or replaced:
            if not (token and time.time() - self.started < RESTART_GRACE):
                self.failed(address)
            await self.refuse(ws, v, 'old-code' if replaced else 'no-room')
            return None
        if time.time() > room.code_at + CODE_LIFE:
            self.failed(address)
            await self.refuse(ws, v, 'code-ended')
            return None
        if len(room.members) + len(room.pending) >= MAX_MEMBERS:
            self.out(ws, {'t': 'error', 'code': 'room-full'})
            return None
        member_id = secrets.token_hex(4)
        member = Member(id=member_id, name=clean_name(msg.get('name')), token=self.token_for(room.uid, member_id), ws=ws, v=v,
                        can_private=can_private(msg), receipts=can_receipts(msg), changes=can_changes(msg))
        if room.ask:
            room.pending[member.id] = member
            self.out(ws, {'t': 'waiting', 'code': room.code})
            await self.send(room.members.get(room.host), {'t': 'knock', 'id': member.id, 'name': member.name})
            return room, member
        room.members[member.id] = member
        self.out(ws, self.welcome(room, member))
        await self.tell_members(room)
        return room, member

    def drop_uploads(self, room: Room, member: Member) -> None:
        """What *member* was sending on a line that has gone: never carried on
        (the app starts a picture again from its first part), and kept it would
        have refused their next one as too soon for two minutes."""

        for media in [m for m in self.media.values() if m.owner == member.id and m.room is room and not m.done]:
            self.media_drop(media)

    async def replace(self, room: Room, member: Member, ws: ServerConnection) -> None:
        old = member.ws
        member.ws, member.away_since = ws, None
        if old is not None and old is not ws:
            self.drop_uploads(room, member)
            try:
                await old.close(4000, 'replaced')
            except Exception:
                pass

    async def stop_typing(self, room: Room, member: Member) -> None:
        if member.typing:
            member.typing = False
            await self.broadcast(room, {'t': 'typing', 'from': member.id, 'name': member.name, 'on': False}, skip=member.id, v=2)

    async def quiet_typing(self, room: Room) -> None:
        """Those who may no longer write (the chat turned off, a right taken
        away) are no longer shown typing: it stayed on everyone's screen."""

        for member in list(room.members.values()):
            if member.typing and ((not room.chat and member.id != room.host) or not self.allowed(room, member, 'chat')):
                await self.stop_typing(room, member)

    async def drop(self, room: Room, member: Member, why: str = 'left') -> None:
        """Gone for good: left, kicked, or away too long."""

        room.members.pop(member.id, None)
        room.pending.pop(member.id, None)
        room.cos.discard(member.id)
        room.barred.add(member.id)
        if not room.members:
            self.rooms.pop(room.code, None)
            log.info('room closed (%d rooms)', len(self.rooms))
            return
        await self.stop_typing(room, member)
        if member.id == room.host:
            # A co-admin takes over first, then the longest here; the new
            # admin gets the room's key, and everyone is told why.
            heir = min(room.members.values(), key=lambda m: (m.ws is None, m.id not in room.cos, m.joined))
            await self.hand_over(room, heir, why)
        await self.tell_members(room)

    async def hand_over(self, room: Room, heir: Member, why: str) -> None:
        room.host = heir.id
        room.cos.discard(heir.id)
        await self.send(heir, {'t': 'key', 'key': self.key_for(room)})
        await self.broadcast(room, {'t': 'host', 'host': heir.id, 'name': heir.name, 'why': why}, v=3)

    # --- Pictures and files ---------------------------------------------------------

    def media_drop(self, media: Media) -> None:
        if self.media.pop(media.id, None) is not None:
            self.media_bytes -= media.size
            media.data = bytearray()

    def media_sweep(self, now: float) -> None:
        """Gone: those held long enough, those whose room closed, and uploads
        that stopped half way."""

        for media in list(self.media.values()):
            closed = self.rooms.get(media.room.code) is not media.room
            if closed or now - media.at > (MEDIA_KEPT if media.done else MEDIA_STALL):
                self.media_drop(media)

    async def media_start(self, room: Room, me: Member, msg: dict[str, Any]) -> None:
        async def refuse(code: str, **extra: Any) -> None:
            await self.send(me, {'t': 'error', 'code': code, 'do': 'media', **extra})

        if me.v < 3:
            return
        if (not room.chat and me.id != room.host) or not self.allowed(room, me, 'media'):
            await refuse('not-allowed')
            return
        kind, size = msg.get('kind'), msg.get('size')
        mime = str(msg.get('mime') or '').lower()[:100]
        if kind not in ('image', 'file') or not isinstance(size, int) or isinstance(size, bool) or size <= 0:
            await refuse('bad-media')
            return
        if kind == 'image' and mime not in IMAGE_TYPES:
            await refuse('bad-media')
            return
        most = int(self.limit('image_max', IMAGE_MAX) if kind == 'image' else self.limit('file_max', FILE_MAX))
        if size > most:
            await refuse('too-big', most=most)
            return
        stamp = time.time()
        me.say_left = min(float(SAY_BURST), me.say_left + (stamp - me.last_said) / SAY_EVERY)
        me.last_said = stamp
        if me.say_left < 1 or any(m.owner == me.id and not m.done for m in self.media.values()):
            await refuse('too-fast', wait=round(max(0.2, (1 - me.say_left) * SAY_EVERY), 2))
            return
        self.media_sweep(stamp)
        in_room = sum(m.size for m in self.media.values() if m.room is room)
        if self.media_bytes + size > MEDIA_TOTAL or in_room + size > MEDIA_PER_ROOM:
            await refuse('full')
            return
        me.say_left -= 1
        name = clean_file_name(msg.get('name')) or ('picture' if kind == 'image' else 'file')
        if kind == 'file' and not _MIME.match(mime):
            mime = 'application/octet-stream'
        preview = msg.get('preview') if kind == 'image' else ''
        preview = preview if isinstance(preview, str) and len(preview) <= 6000 and _PREVIEW.match(preview) else ''
        w, h = msg.get('w'), msg.get('h')
        sized = all(isinstance(v, int) and not isinstance(v, bool) and 0 < v <= 20000 for v in (w, h))
        answered = msg.get('re')
        re_id = answered if isinstance(answered, str) and answered in room.said else ''
        media = Media(secrets.token_urlsafe(18), room, me.id, kind, name, mime, size,
                      w if sized else 0, h if sized else 0, preview, re_id,
                      clean_text(msg.get('caption')), clean_text(msg.get('alt'))[:MAX_ALT])
        self.media[media.id] = media
        self.media_bytes += size
        await self.send(me, {'t': 'media-go', 'id': media.id, 'part': MEDIA_PART})

    async def media_part(self, room: Room, me: Member, msg: dict[str, Any]) -> None:
        import base64
        import binascii

        media = self.media.get(str(msg.get('id') or ''))
        if media is None or media.owner != me.id or media.done or media.room is not room:
            await self.send(me, {'t': 'error', 'code': 'gone', 'do': 'media'})
            return
        try:
            data = base64.b64decode(str(msg.get('data') or ''), validate=True)
        except (binascii.Error, ValueError):
            data = b''
        if msg.get('n') != media.parts or not data or len(data) > MEDIA_PART or len(media.data) + len(data) > media.size:
            self.media_drop(media)
            await self.send(me, {'t': 'error', 'code': 'bad-media', 'do': 'media'})
            return
        media.data += data
        media.parts += 1
        media.at = time.time()
        if len(media.data) < media.size:
            await self.send(me, {'t': 'media-ok', 'id': media.id, 'n': msg['n']})
            return
        if media.kind == 'image' and not bytes(media.data[:12]).startswith(IMAGE_TYPES[media.mime]) or (
            media.mime == 'image/webp' and bytes(media.data[8:12]) != b'WEBP'
        ):
            self.media_drop(media)
            await self.send(me, {'t': 'error', 'code': 'bad-media', 'do': 'media'})
            return
        # The admin turned pictures (or the chat) off while it was on its way:
        # it does not appear after all, and its sender is told why.
        if (not room.chat and me.id != room.host) or not self.allowed(room, me, 'media'):
            self.media_drop(media)
            await self.send(me, {'t': 'error', 'code': 'not-allowed', 'do': 'media'})
            return
        media.done = True
        media.data = bytes(media.data)  # kept as one copy, served as it is
        await self.send(me, {'t': 'media-ok', 'id': media.id, 'n': msg['n']})
        said = {'t': 'said', 'id': secrets.token_hex(4), 'from': me.id, 'name': me.name, 'text': media.caption, 'at': now_ms()}
        if media.re:
            said['re'] = media.re
        media.said = said['id']
        self.remember_said(room, said['id'], me.id)
        new = {**said, 'media': media.meta()}
        room.log.append(dict(new))
        words = '(picture)' if media.kind == 'image' else f'(file) {media.name}'
        old = {**said, 'text': f'{words} {media.caption}' if media.caption else words}
        await self.broadcast_split(room, new, old)

    def serve_media(self, connection: ServerConnection, path: str) -> Response:
        mid = path[len('/m/'):]
        media = self.media.get(mid) if _MEDIA_ID.match(mid) else None
        if media is None or not media.done or time.time() - media.at > MEDIA_KEPT or self.rooms.get(media.room.code) is not media.room:
            response = connection.respond(404, 'Not here any more\n')
            response.headers['Cache-Control'] = 'no-store'
            return response
        image = media.kind == 'image'
        quoted = urllib.parse.quote(media.name, safe='')
        headers = Headers([
            ('Content-Type', media.mime if image else 'application/octet-stream'),
            ('Content-Length', str(len(media.data))),
            ('Content-Disposition', f"{'inline' if image else 'attachment'}; filename*=UTF-8''{quoted}"),
            ('Cache-Control', 'private, max-age=1800'),
            ('X-Content-Type-Options', 'nosniff'),
            ('Content-Security-Policy', "default-src 'none'; sandbox"),
            ('Access-Control-Allow-Origin', '*'),
            ('Referrer-Policy', 'no-referrer'),
        ])
        return Response(200, 'OK', headers, media.data)

    async def sweep_once(self) -> None:
        """The away for too long are let go, those at the door too long are
        told no, hosts get fresh keys, and old codes are forgotten."""

        now = time.time()
        self.media_sweep(now)
        self.pair_sweep(now)
        self.line_sweep(now)
        cutoff = now - AWAY_GRACE
        for room in list(self.rooms.values()):
            for member in list(room.members.values()):
                if member.ws is None and member.away_since and member.away_since < cutoff:
                    await self.drop(room, member, 'away')
            if self.rooms.get(room.code) is room:
                await self.idle_check(room, now)
            for member in list(room.pending.values()):
                if now - member.joined > DOOR_WAIT:
                    room.pending.pop(member.id, None)
                    await self.send(member, {'t': 'denied', 'why': 'wait'})
                    await self.send(room.members.get(room.host), {'t': 'knock-gone', 'id': member.id})
                    if member.ws is not None:
                        self.close_after(member.ws, 4002, 'waited too long')
            host = room.members.get(room.host)
            if self.rooms.get(room.code) is room and host is not None and host.ws is not None and now - room.key_sent > KEY_REFRESH:
                await self.send(host, {'t': 'key', 'key': self.key_for(room)})
        self.retired = {
            code: (at, room) for code, (at, room) in self.retired.items()
            if now - at < RETIRED_FOR and self.rooms.get(room.code) is room
        }
        if self.ended:
            self.ended = {code: (at, uid) for code, (at, uid) in self.ended.items() if now - at < ENDED_FOR}

    def line_sweep(self, now: float) -> None:
        """Lines that stopped saying they are alive are closed; lines that
        need a word to stay open get one."""

        for ws, said in list(self.alive.items()):
            if now - said > ALIVE_WAIT:
                self.alive.pop(ws, None)
                self.close_after(ws, 4003, 'quiet')
        if now - self.ticked_at >= TICK_EVERY:
            self.ticked_at = now
            for ws, app in list(self.apps.items()):
                if app.version in QUIET_VERSIONS:
                    self.out(ws, {'t': 'tick'})

    async def sweep(self) -> None:
        while True:
            await asyncio.sleep(5)
            try:
                await self.sweep_once()
            except Exception:
                log.exception('sweep')

    # --- One connection -------------------------------------------------------

    def opening_too_fast(self, address: str) -> bool:
        """Whether *address* opened NEW_PER_MINUTE connections in the last
        minute already (this one is counted when it may)."""

        now = time.time()
        recent = [t for t in self.opened.get(address, []) if t > now - 60]
        if len(recent) >= NEW_PER_MINUTE:
            self.opened[address] = recent
            return True
        recent.append(now)
        self.opened[address] = recent
        if len(self.opened) > 10000:
            self.opened = {a: t for a, t in self.opened.items() if t and t[-1] > now - 60}
        return False

    async def handle(self, ws: ServerConnection) -> None:
        forwarded = (ws.request.headers.get('X-Forwarded-For') or '') if ws.request else ''
        address = client_address(forwarded, str((ws.remote_address or ('?',))[0]))
        if (self.open.get(address, 0) >= MAX_PER_ADDRESS or sum(self.open.values()) >= MAX_CONNECTIONS
                or self.opening_too_fast(address)):
            await ws.close(1013, 'too many connections')
            return
        self.open[address] = self.open.get(address, 0) + 1
        self.outboxes[ws] = Outbox(ws)
        try:
            await self.serve_one(ws, address)
        finally:
            self.line_gone(ws)
            self.apps.pop(ws, None)
            self.owners.discard(ws)
            box = self.outboxes.pop(ws, None)
            if box is not None:
                box.stop()
            left = self.open.get(address, 1) - 1
            if left > 0:
                self.open[address] = left
            else:
                self.open.pop(address, None)

    async def shutdown(self) -> None:
        """Going down (a deploy, or the free plan's sleep): every connection
        is told to come back (1012), and comes back to its room with its
        token."""

        async def one(ws: Any, box: Outbox) -> None:
            box.stop()
            try:
                await ws.close(1012, 'restarting')
            except Exception:
                pass

        await asyncio.gather(*(one(ws, box) for ws, box in list(self.outboxes.items())))

    async def serve_one(self, ws: ServerConnection, address: str) -> None:
        room: Optional[Room] = None
        me: Optional[Member] = None
        sent: list[float] = []
        parts: list[float] = []
        try:
            async for raw in ws:
                stamp = time.time()
                try:
                    msg = json.loads(raw)
                except (ValueError, TypeError, RecursionError):
                    # Not JSON, or nested past what the parser goes into.
                    msg = None
                # A part of this sender's own upload counts apart (PART_LIMIT);
                # everything else, what is not JSON too, as a message.
                part = (isinstance(msg, dict) and msg.get('t') == 'media-part' and room is not None and me is not None
                        and any(m.owner == me.id and m.room is room and not m.done for m in self.media.values()))
                if part:
                    parts = [t for t in parts if t > stamp - RATE_WINDOW]
                    parts.append(stamp)
                    over = len(parts) > PART_LIMIT
                else:
                    sent = [t for t in sent if t > stamp - RATE_WINDOW]
                    sent.append(stamp)
                    over = len(sent) > RATE_LIMIT
                if over:
                    await ws.close(4008, 'too many messages')
                    return
                if not isinstance(msg, dict):
                    continue
                if isinstance(raw, str) and _ESCAPED_SURROGATE.search(raw):
                    msg = scrub(msg)
                kind = msg.get('t')
                if kind == 'ping':
                    self.out(ws, {'t': 'pong', 'c': msg.get('c'), 's': now_ms()})
                    continue
                if kind == 'alive':
                    if ws in self.apps:
                        self.alive[ws] = time.time()
                    continue
                if kind in LINE_KINDS:
                    self.on_line(ws, kind, msg, address)
                    continue
                if room is None or me is None:
                    if kind == 'create':
                        got = await self.create(ws, msg, address)
                    elif kind == 'join':
                        got = await self.join(ws, msg, address)
                    else:
                        got = None
                    if got:
                        room, me = got
                    continue
                await self.act(room, me, kind, msg)
                # Out of the room: this line may make or join another. Only
                # once really out: a line let go while its member stayed in
                # the room left them there for good, looking present.
                if kind in ('leave', 'end') and (self.rooms.get(room.code) is not room
                                                 or (me.id not in room.members and me.id not in room.pending)):
                    room = me = None
        except ConnectionClosed:
            pass
        finally:
            if room is not None and me is not None and me.ws is ws:
                me.ws = None
                self.drop_uploads(room, me)
                if me.id in room.pending:
                    room.pending.pop(me.id, None)
                    await self.send(room.members.get(room.host), {'t': 'knock-gone', 'id': me.id})
                elif self.rooms.get(room.code) is room:
                    me.away_since = time.time()
                    await self.stop_typing(room, me)
                    await self.tell_members(room)

    # --- The line every app keeps open ----------------------------------------

    def on_line(self, ws: Any, kind: str, msg: dict[str, Any], address: str = '') -> None:
        if kind in DEV_KINDS:
            self.on_dev(ws, kind, msg, address)
        elif kind == 'hello':
            app = clean_app(msg.get('app'))
            if app is None:
                self.out(ws, {'t': 'error', 'code': 'bad-hello'})
                return
            self.apps[ws] = app
            have = msg.get('have') if isinstance(msg.get('have'), dict) else {}
            push = [
                dict(found) for k, found in self.latest.items()
                if not isinstance(have.get(k), int) or have[k] < found['version']
            ]
            self.out(ws, {'t': 'hi', 'now': now_ms(), 'push': push, 'features': [*LINE_FEATURES, 'private']})
        elif kind == 'applied':
            app = self.apps.get(ws)
            what, version = msg.get('kind'), msg.get('version')
            if app is None or what not in PUSH_KINDS or not isinstance(version, int) or isinstance(version, bool):
                return
            by_version = self.applied.setdefault(what, {})
            by_version.setdefault(version, set()).add(app.id)
            for old in sorted(by_version)[:-APPLIED_KEPT]:
                by_version.pop(old, None)
        elif kind == 'owner':
            token = os.environ.get(STATS_TOKEN, '').strip()
            given = str(msg.get('token') or '').encode('utf-8', 'replace')
            ok = bool(token) and secrets.compare_digest(given, token.encode('utf-8'))
            if ok:
                self.owners.add(ws)
            self.out(ws, {'t': 'owner', 'ok': ok})
        elif kind == 'fault':
            app = self.apps.get(ws)
            if app is not None:
                self.count_fault(app, msg)
        elif kind == 'lyrics':
            app = self.apps.get(ws)
            if app is None:
                return
            stamp = time.time()
            if stamp - self.lyrics_at.get(app.id, 0.0) < LYRICS_EVERY or self.lyrics_going >= LYRICS_ON_THE_WAY:
                self.out(ws, {'t': 'error', 'code': 'slow-down'})
                return
            item = clean_lyrics(msg, app.id)
            if item is None:
                self.out(ws, {'t': 'error', 'code': 'bad-lyrics'})
                return
            self.lyrics_at[app.id] = stamp
            if len(self.lyrics_at) > 5000:
                self.lyrics_at = {k: v for k, v in self.lyrics_at.items() if stamp - v < LYRICS_EVERY}
            self.lyrics_going += 1
            asyncio.get_running_loop().create_task(self.pass_on_lyrics(ws, item))
        elif kind == 'push' and ws in self.owners:
            found = clean_push(msg)
            if found is None:
                self.out(ws, {'t': 'error', 'code': 'bad-push'})
                return
            current = self.latest.get(found['kind'])
            if current is not None and found['version'] <= current['version']:
                self.out(ws, {'t': 'error', 'code': 'older', 'version': current['version']})
                return
            self.latest[found['kind']] = found
            message = json.dumps({'t': 'push', **found})
            for app_ws in list(self.apps):
                box = self.outboxes.get(app_ws)
                if box is not None:
                    box.put(message)
            self.out(ws, {'t': 'pushed', 'to': len(self.apps)})
            log.info('%s %d pushed to %d apps', found['kind'], found['version'], len(self.apps))

    async def pass_on_lyrics(self, ws: Any, item: dict[str, Any]) -> None:
        """*item* to the owner's site; the app is told once it is there."""

        try:
            token = os.environ.get(STATS_TOKEN, '').strip()
            if not token:
                return
            url = (os.environ.get(CONTROL_URL, '').strip() or CONTROL_DEFAULT).rstrip('/') + '/api/lyrics'
            body = json.dumps(item).encode('utf-8')
            for wait in LYRICS_TRIES:
                await asyncio.sleep(wait)
                status = await asyncio.to_thread(post_json, url, body, token)
                if status == 202:
                    self.out(ws, {'t': 'lyrics-taken', 'video_id': item['video_id']})
                    return
                if status in (400, 401, 413, 415):
                    log.warning('lyrics not taken by the owner\'s site (%s)', status)
                    return
        finally:
            self.lyrics_going -= 1

    # --- Device control: a household's route, and pairing mailboxes -------------
    # Nothing here is read, kept on disk or logged: a route is a hash of a
    # proof, a box is passed on as it came, and a pairing is a mailbox id.

    def on_dev(self, ws: Any, kind: str, msg: dict[str, Any], address: str) -> None:
        if ws not in self.apps:
            return  # on the line (hello) first
        what = 'pair' if kind.startswith('pair') else 'dev'
        p = msg.get('p') if what == 'pair' else None
        p = p if isinstance(p, str) and _DEV_ID.match(p) else None
        if not self.dev_take(ws):
            self.out(ws, {'t': 'error', 'code': 'slow-down', 'do': what, **({'p': p} if p else {})})
            return
        if kind == 'dev-sub':
            self.dev_sub(ws, msg)
        elif kind == 'dev-unsub':
            self.dev_leave(ws)
        elif kind == 'dev':
            self.dev_pass(ws, msg)
        elif p is None:
            self.out(ws, {'t': 'error', 'code': 'bad-pair', 'do': 'pair'})
        elif kind == 'pair-open':
            self.pair_open(ws, p, address)
        elif kind == 'pair':
            self.pair_pass(ws, p, msg)
        elif kind == 'pair-close':
            pairing = self.pairs.get(p)
            if pairing is not None and (ws is pairing.door or ws is pairing.visitor):
                self.pair_end(p, pairing, ws)

    def dev_take(self, ws: Any) -> bool:
        """Whether *ws* may send one more frame now (and it is counted):
        DEV_RATE a second, DEV_BURST at once. Credit for the time since it
        was last counted is counted once, refused or not."""

        stamp = time.monotonic()
        left, at = self.dev_credit.get(ws, (float(DEV_BURST), stamp))
        left = min(float(DEV_BURST), left + (stamp - at) * DEV_RATE)
        allowed = left >= 1
        self.dev_credit[ws] = (left - 1 if allowed else left, stamp)
        return allowed

    def dev_sub(self, ws: Any, msg: dict[str, Any]) -> None:
        proof = msg.get('r')
        if not (isinstance(proof, str) and _DEV_ID.match(proof)):
            self.out(ws, {'t': 'error', 'code': 'bad-dev', 'do': 'dev'})
            return
        route = hashlib.sha256(bytes.fromhex(proof)).hexdigest()[:32]
        held = self.on_route.get(ws)
        if held is not None and held[0] == route:
            tag = held[1]
        else:
            if len(self.routes.get(route, {})) >= DEV_PER_ROUTE:
                self.out(ws, {'t': 'error', 'code': 'route-full', 'do': 'dev'})
                return
            self.dev_leave(ws)
            members = self.routes.setdefault(route, {})
            tag = secrets.token_hex(4)
            while tag in members.values():
                tag = secrets.token_hex(4)
            members[ws] = tag
            self.on_route[ws] = (route, tag)
        self.out(ws, {'t': 'dev-subbed', 'c': tag, 'n': len(self.routes[route]) - 1})

    def dev_leave(self, ws: Any) -> None:
        """*ws* off its route; the rest of it are told by its tag."""

        held = self.on_route.pop(ws, None)
        if held is None:
            return
        route, tag = held
        members = self.routes.get(route)
        if members is None:
            return
        members.pop(ws, None)
        if not members:
            self.routes.pop(route, None)
            return
        for other in members:
            self.out(other, {'t': 'dev-left', 'c': tag})

    def box_of(self, ws: Any, msg: dict[str, Any], what: str, p: Optional[str] = None) -> Optional[str]:
        """The sealed box in *msg*, or None (and *ws* is told why)."""

        box = msg.get('b')
        where = {'do': what, **({'p': p} if p else {})}
        if isinstance(box, str) and len(box) > DEV_BOX:
            self.out(ws, {'t': 'error', 'code': 'too-big', **where})
            return None
        if not (isinstance(box, str) and _DEV_BOX.match(box)):
            self.out(ws, {'t': 'error', 'code': 'bad-dev' if what == 'dev' else 'bad-pair', **where})
            return None
        return box

    def dev_pass(self, ws: Any, msg: dict[str, Any]) -> None:
        held = self.on_route.get(ws)
        if held is None:
            return  # not on a route: nobody to tell
        box = self.box_of(ws, msg, 'dev')
        if box is None:
            return
        route, tag = held
        text = json.dumps({'t': 'dev', 'c': tag, 'b': box})
        for other in self.routes.get(route, {}):
            if other is not ws:
                outbox = self.outboxes.get(other)
                if outbox is not None:
                    outbox.put(text)

    def live_pair(self, p: str, now: float) -> Optional[Pairing]:
        pairing = self.pairs.get(p)
        if pairing is not None and now - pairing.at > PAIR_LIFE:
            self.pair_end(p, pairing, why='ended')
            return None
        return pairing

    def pair_open(self, ws: Any, p: str, address: str) -> None:
        now = time.time()
        found = self.live_pair(p, now)
        if found is not None:
            if found.door is ws and not found.spent:
                self.out(ws, {'t': 'pair-open', 'p': p, 'ok': True, 'life': int(found.at + PAIR_LIFE - now)})
            else:
                self.out(ws, {'t': 'pair-open', 'p': p, 'ok': False, 'why': 'taken'})
            return
        opened = [t for t in self.pair_opens.get(address, []) if t > now - PAIR_OPEN_WINDOW]
        if len(opened) >= PAIR_OPENS:
            self.pair_opens[address] = opened
            wait = int(opened[-PAIR_OPENS] + PAIR_OPEN_WINDOW - now) + 1
            self.out(ws, {'t': 'pair-open', 'p': p, 'ok': False, 'why': 'slow-down', 'wait': wait})
            return
        if len(self.pairs) >= MAX_PAIRS:
            self.out(ws, {'t': 'pair-open', 'p': p, 'ok': False, 'why': 'full'})
            return
        opened.append(now)
        self.pair_opens[address] = opened
        if len(self.pair_opens) > 10000:
            self.pair_opens = {a: t for a, t in self.pair_opens.items() if t and t[-1] > now - PAIR_OPEN_WINDOW}
        self.pairs[p] = Pairing(door=ws, at=now)
        self.out(ws, {'t': 'pair-open', 'p': p, 'ok': True, 'life': PAIR_LIFE})

    def pair_pass(self, ws: Any, p: str, msg: dict[str, Any]) -> None:
        pairing = self.live_pair(p, time.time())
        if pairing is None:
            self.out(ws, {'t': 'error', 'code': 'pair-gone', 'do': 'pair', 'p': p})
            return
        used = {'t': 'error', 'code': 'pair-used', 'do': 'pair', 'p': p}
        if pairing.spent:
            self.out(ws, used)
            return
        box = self.box_of(ws, msg, 'pair', p)
        if box is None:
            return
        if ws is pairing.door:
            to = pairing.visitor
            if to is None:
                return  # nobody has come yet
        elif pairing.visitor is None or ws is pairing.visitor:
            pairing.visitor, to = ws, pairing.door
        else:
            self.out(ws, used)  # somebody else came first
            return
        if pairing.frames >= PAIR_FRAMES:
            self.out(ws, used)
            return
        pairing.frames += 1
        self.out(to, {'t': 'pair', 'p': p, 'b': box})

    def pair_end(self, p: str, pairing: Pairing, by: Any = None, why: str = '') -> None:
        """A pairing over: whoever of the door and the visitor did not end
        it is told. One a visitor came to is spent, and kept till its life
        ends to say so to anyone trying it again."""

        for side in (pairing.door, pairing.visitor):
            if side is not None and side is not by:
                self.out(side, {'t': 'pair-close', 'p': p, **({'why': why} if why else {})})
        if pairing.visitor is not None and not why:
            pairing.spent = True
            pairing.door = pairing.visitor = None
        else:
            self.pairs.pop(p, None)

    def pair_sweep(self, now: float) -> None:
        for p, pairing in list(self.pairs.items()):
            if now - pairing.at > PAIR_LIFE:
                self.pair_end(p, pairing, why='ended')

    def line_gone(self, ws: Any) -> None:
        """A line closed: off its route, and its pairings over."""

        self.dev_leave(ws)
        self.dev_credit.pop(ws, None)
        self.alive.pop(ws, None)
        for p, pairing in list(self.pairs.items()):
            if ws is pairing.door or ws is pairing.visitor:
                self.pair_end(p, pairing, ws)

    async def seed_from_live_site(self) -> None:
        """After a start, the files in force, from the live site: so an app
        that comes on the line before the owner pushes again still gets
        them."""

        import base64
        import urllib.request

        paths = {'base': '/live.json', 'control': '/control/live.json', 'support': '/support-live.json'}

        def fetch(path: str) -> bytes:
            request = urllib.request.Request(LIVE_SITE + path, headers={'User-Agent': 'Dannify hub'})
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.read(256 * 1024)

        for kind, path in paths.items():
            try:
                raw = await asyncio.to_thread(fetch, path)
                sig = (await asyncio.to_thread(fetch, path + '.dsig')).decode('ascii', 'replace').strip()
                version = json.loads(raw.decode('utf-8')).get('version')
            except Exception:
                log.info('the live site has no %s file to start with', kind)
                continue
            if not isinstance(version, int) or (kind in self.latest and self.latest[kind]['version'] >= version):
                continue
            self.latest[kind] = {
                'kind': kind, 'version': version,
                'raw': base64.b64encode(raw).decode('ascii'),
                'sig': base64.b64encode(sig.encode('ascii')).decode('ascii'),
            }

    # --- For the owner's site ----------------------------------------------------

    def count_fault(self, app: App, msg: dict[str, Any]) -> None:
        sig, where, said, kind = msg.get('sig'), msg.get('at', ''), msg.get('msg'), msg.get('k')
        if not (isinstance(sig, str) and _FAULT_SIG.match(sig) and isinstance(where, str) and _FAULT_WHERE.match(where)):
            return
        if not isinstance(said, str) or kind not in ('py', 'js', 'kt'):
            return
        now = time.time()
        times = [t for t in self.fault_counts.get(app.id, []) if now - t < 3600]
        if len(times) >= FAULTS_EACH:
            return
        times.append(now)
        self.fault_counts[app.id] = times
        if len(self.fault_counts) > 5000:
            self.fault_counts = {k: v for k, v in self.fault_counts.items() if v and now - v[-1] < 3600}
        found = self.faults.get(sig)
        if found is None:
            if len(self.faults) >= FAULTS_KEPT:
                oldest = min(self.faults, key=lambda k: self.faults[k]['last'])
                self.faults.pop(oldest, None)
            found = self.faults[sig] = {
                'sig': sig, 'kind': kind, 'msg': _HIDDEN.sub('', said)[:200], 'at': where,
                'count': 0, 'apps': set(), 'versions': {}, 'platforms': {}, 'first': int(now), 'last': int(now),
            }
        found['count'] += 1
        found['last'] = int(now)
        if len(found['apps']) < 10_000:
            found['apps'].add(app.id)
        found['versions'][app.version] = found['versions'].get(app.version, 0) + 1
        found['platforms'][app.platform] = found['platforms'].get(app.platform, 0) + 1

    def fault_rows(self) -> list[dict[str, Any]]:
        rows = sorted(self.faults.values(), key=lambda f: (len(f['apps']), f['last']), reverse=True)[:FAULTS_SHOWN]
        return [{**{k: v for k, v in f.items() if k != 'apps'}, 'apps': len(f['apps'])} for f in rows]

    def stats(self) -> dict[str, Any]:
        """Counts only: no codes, no names, no ids, nothing anyone said."""

        members = [m for room in self.rooms.values() for m in room.members.values()]
        platforms: dict[str, int] = {}
        versions: dict[str, int] = {}
        for app in self.apps.values():
            platforms[app.platform] = platforms.get(app.platform, 0) + 1
            versions[app.version] = versions.get(app.version, 0) + 1
        return {
            'rooms': len(self.rooms), 'people': len(members), 'away': sum(1 for m in members if m.ws is None),
            'apps': {'online': len(self.apps), 'platforms': platforms, 'versions': versions},
            'applied': {
                kind: {str(v): len(ids) for v, ids in by_version.items()} for kind, by_version in self.applied.items()
            },
            'latest': {kind: found['version'] for kind, found in self.latest.items()},
            'households': len(self.routes), 'devices': len(self.on_route),
            'pairs': sum(1 for pairing in self.pairs.values() if not pairing.spent),
            'faults': self.fault_rows(),
        }

    def process_request(self, connection: ServerConnection, request: Request) -> Optional[Response]:
        """``GET /stats`` for the owner's control site, with ``Authorization:
        Bearer <ROOMS_STATS_TOKEN>``; with that unset, stats are off and it
        is a health check like any other path. The room channel and the
        health check otherwise."""

        path = request.path.split('?')[0]
        if path.startswith('/m/'):
            return self.serve_media(connection, path)
        if path == '/health':
            response = connection.respond(200, '{"ok": true}\n')
            del response.headers['Content-Type']
            response.headers['Content-Type'] = 'application/json'
            response.headers['Cache-Control'] = 'no-store'
            return response
        token = os.environ.get(STATS_TOKEN, '').strip()
        if path != '/stats' or not token:
            return health(connection, request)
        given = (request.headers.get('Authorization') or '').encode('utf-8', 'replace')
        if not secrets.compare_digest(given, f'Bearer {token}'.encode('utf-8')):
            response = connection.respond(401, 'Not allowed\n')
            response.headers['WWW-Authenticate'] = 'Bearer'
            response.headers['Cache-Control'] = 'no-store'
            return response
        response = connection.respond(200, json.dumps(self.stats()) + '\n')
        del response.headers['Content-Type']
        response.headers['Content-Type'] = 'application/json'
        response.headers['Cache-Control'] = 'no-store'
        return response

    # --- 5.0: the owner's limits, what members may do, a pause too long --------------

    def limit(self, name: str, default: float) -> float:
        """A limit the owner set (``limits`` in the control file the owner's
        site pushed), else *default*."""

        found = self.latest.get('control')
        if found is None:
            return default
        cached = getattr(self, '_limits', (None, {}))
        if cached[0] != found['version']:
            import base64

            try:
                limits = json.loads(base64.b64decode(found['raw'])).get('limits')
            except (ValueError, TypeError, AttributeError):
                limits = None
            cached = (found['version'], limits if isinstance(limits, dict) else {})
            self._limits = cached
        value = cached[1].get(name)
        # Times up to a week; sizes (image_max, file_max) up to 50 MB.
        most = 50_000_000 if name.endswith('_max') else 7 * 86400
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= most:
            return float(value)
        return default

    @staticmethod
    def allowed(room: Room, member: Member, what: str) -> bool:
        if member.id == room.host:
            return True
        level = room.perms.get(what, 'everyone')
        return level == 'everyone' or (level == 'co' and member.id in room.cos)

    async def idle_check(self, room: Room, now: float) -> None:
        """Music paused too long: a reminder, then the music session ends
        (the room and its chat go on)."""

        if room.state is None or room.state.get('playing') or not room.paused_since:
            return
        idle = now - room.paused_since
        end = self.limit('idle_end', IDLE_END)
        if idle >= end:
            room.state, room.paused_since, room.reminded = None, None, False
            await self.broadcast(room, {'t': 'idle', 'stage': 'ended', 'now': now_ms()}, v=3)
        elif idle >= self.limit('idle_remind', IDLE_REMIND) and not room.reminded:
            room.reminded = True
            await self.broadcast(room, {
                't': 'idle', 'stage': 'remind', 'now': now_ms(), 'ends': int((room.paused_since + end) * 1000),
            }, v=3)

    async def broadcast_split(self, room: Room, new: dict[str, Any], old: dict[str, Any], skip: Optional[str] = None) -> None:
        """*new* to devices from 5.0, *old* (what they can show) to the rest;
        each encoded once."""

        texts = {3: json.dumps(new, ensure_ascii=False), 1: json.dumps(old, ensure_ascii=False)}
        for m in list(room.members.values()):
            if m.id != skip and m.ws is not None:
                box = self.outboxes.get(m.ws)
                if box is not None:
                    box.put(texts[3 if m.v >= 3 else 1])

    def remember_said(self, room: Room, mid: str, author: str) -> None:
        room.said[mid] = (author, time.time())
        while len(room.said) > SAID_KEPT:
            room.said.pop(next(iter(room.said)))

    async def private(self, room: Room, me: Member, msg: dict[str, Any]) -> None:
        """Words for one person in the room: to them and back to the sender,
        and nowhere else. Refused with a reason the sender is shown, never
        dropped without a word."""

        given = msg.get('ref')
        ref = given if isinstance(given, str) and _PRIVATE_REF.match(given) else ''
        to = msg.get('to')

        async def refuse(code: str, **extra: Any) -> None:
            await self.send(me, {'t': 'error', 'code': code, 'do': 'private', 'ref': ref, 'to': to if isinstance(to, str) else '', **extra})

        text = clean_text(msg.get('text'))
        if not text or not me.can_private:
            return
        stamp = time.time()
        me.say_left = min(float(SAY_BURST), me.say_left + (stamp - me.last_said) / SAY_EVERY)
        me.last_said = stamp
        if me.say_left < 1:
            await refuse('too-fast', wait=round((1 - me.say_left) * SAY_EVERY, 2))
            return
        if (not room.chat and me.id != room.host) or not self.allowed(room, me, 'chat'):
            await refuse('chat-off')
            return
        target = room.members.get(to) if isinstance(to, str) else None
        if target is None or target.id == me.id:
            await refuse('private-gone')
            return
        if not target.can_private:
            await refuse('private-old')
            return
        if target.ws is None:
            await refuse('private-away')
            return
        me.say_left -= 1
        # Sent again (no word came that it arrived) it has the same id, so the
        # person it is for sees it once. A device that cannot tell is not
        # passed it twice.
        mid = hashlib.sha256(f'{me.id}.{target.id}.{ref}'.encode()).hexdigest()[:8] if ref else secrets.token_hex(4)
        said = {'t': 'private', 'id': mid, 'from': me.id, 'name': me.name, 'to': target.id, 'text': text, 'at': now_ms()}
        if target.receipts:
            await self.send(target, said)
        elif mid not in target.private_ids:
            target.private_ids.append(mid)
            await self.send(target, said)
        await self.send(me, {**said, 'ref': ref} if ref else said)

    async def private_got(self, room: Room, me: Member, msg: dict[str, Any]) -> None:
        """The device of the person a private message was for has it: told to
        whoever sent it. Only ever to a device that said it understands."""

        mid, to = msg.get('id'), msg.get('to')
        target = room.members.get(to) if isinstance(to, str) else None
        if target is not None and target.receipts and target.id != me.id and isinstance(mid, str) and _MSG_ID.match(mid):
            await self.send(target, {'t': 'private-got', 'id': mid, 'from': me.id})

    async def own_message(self, room: Room, me: Member, msg: dict[str, Any]) -> Optional[str]:
        """The id of a message *me* wrote and may still change; else None,
        and *me* is told why."""

        mid = msg.get('id')
        found = room.said.get(mid) if isinstance(mid, str) else None
        if found is None:
            await self.send(me, {'t': 'error', 'code': 'gone'})
            return None
        if found[0] != me.id:
            await self.send(me, {'t': 'error', 'code': 'not-yours'})
            return None
        if time.time() - found[1] > self.limit('edit_window', EDIT_WINDOW):
            await self.send(me, {'t': 'error', 'code': 'too-late'})
            return None
        return mid

    # --- In a room ------------------------------------------------------------------

    async def renew(self, room: Room) -> None:
        """A new code for the room: the old one lets nobody new in from now
        on, and everyone in the room is told the new one."""

        stamp = time.time()
        old = room.code
        room.code, room.code_at, room.renewed, room.legacy_key = self.new_code(), stamp, stamp, ''
        self.rooms.pop(old, None)
        self.rooms[room.code] = room
        self.retired[old] = (stamp, room)
        for member in list(room.members.values()):
            if member.v >= 2:
                await self.send(member, {'t': 'code', 'code': room.code, 'codeEnds': self.code_ends(room)})
                if member.id == room.host:
                    await self.send(member, {'t': 'key', 'key': self.key_for(room)})
            else:
                # Dannify 4.17 knows a room by its welcome: a fresh one, with
                # the new code in it.
                await self.send(member, self.welcome(room, member))
        log.info('room code renewed (%d rooms)', len(self.rooms))

    async def act(self, room: Room, me: Member, kind: Any, msg: dict[str, Any]) -> None:
        is_host = me.id == room.host
        if self.rooms.get(room.code) is not room:
            return  # ended a moment ago: nobody is in it to hear
        if me.id in room.pending:
            # Waiting at the door: nothing to say yet, but going away is heard
            # (the host kept seeing the knock, and letting it in made a member
            # of a line already gone, looking present for good).
            if kind in ('leave', 'end'):
                room.pending.pop(me.id, None)
                await self.send(room.members.get(room.host), {'t': 'knock-gone', 'id': me.id})
            return
        if kind == 'state' and is_host:
            state = clean_state(msg.get('state'))
            if state:
                room.state = state
                if state['playing']:
                    room.paused_since, room.reminded = None, False
                elif room.paused_since is None:
                    room.paused_since = time.time()
                await self.broadcast(room, {'t': 'state', 'state': state}, skip=me.id)
        elif kind == 'beat' and is_host and room.state is not None:
            beat = clean_beat(msg)
            if beat:
                room.state.update(beat)
                if beat['playing']:
                    room.paused_since, room.reminded = None, False
                elif room.paused_since is None:
                    room.paused_since = time.time()
                # From 5.0 the beat alone; an older device the whole state, as before.
                await self.broadcast_split(room, {'t': 'beat', **beat}, {'t': 'state', 'state': room.state}, skip=me.id)
        elif kind == 'suggest' and not is_host:
            track = clean_track(msg.get('track'))
            if track:
                await self.send(room.members.get(room.host), {
                    't': 'suggest', 'from': {'id': me.id, 'name': me.name}, 'track': track,
                    'id': secrets.token_hex(4),
                })
                await self.send(me, {'t': 'suggested'})
        elif kind == 'react':
            emoji = msg.get('e')
            stamp = time.time()
            if emoji in REACTIONS and stamp - me.last_reaction >= 0.7:
                me.last_reaction = stamp
                await self.broadcast(room, {'t': 'react', 'from': me.id, 'name': me.name, 'e': emoji})
        elif kind == 'say':
            text = clean_text(msg.get('text'))
            sticker = msg.get('sticker') if me.v >= 3 else None
            sticker = sticker if isinstance(sticker, str) and _STICKER.match(sticker) and not text else None
            stamp = time.time()
            if not (text or sticker):
                return
            # Sent again by a device that could not know this one arrived: it
            # hears it did, and nobody hears it twice.
            given = msg.get('ref')
            say_ref = f'{me.id}.{given}' if text and isinstance(given, str) and _PRIVATE_REF.match(given) else ''
            if say_ref and say_ref in room.say_refs:
                await self.send(me, {'t': 'said-ok', 'ref': given, 'id': room.say_refs[say_ref]})
                return
            # A refusal names the message it refuses, by its mark (older
            # devices take the oldest unanswered, and pass the field by).
            which = {'ref': given} if say_ref else {}
            # Credit for the time since it was last counted, counted once.
            me.say_left = min(float(SAY_BURST), me.say_left + (stamp - me.last_said) / SAY_EVERY)
            me.last_said = stamp
            if me.say_left < 1:
                if me.v >= 3:
                    wait = round((1 - me.say_left) * SAY_EVERY, 2)
                    await self.send(me, {'t': 'error', 'code': 'too-fast', 'wait': wait, **which})
                return
            if (not room.chat and not is_host) or not self.allowed(room, me, 'chat'):
                await self.send(me, {'t': 'error', 'code': 'chat-off', **which})
                return
            me.say_left -= 1
            me.typing = False  # every device lets it go when the message comes
            said = {
                't': 'said', 'id': secrets.token_hex(4), 'from': me.id, 'name': me.name,
                'text': text, 'at': now_ms(),
            }
            asked = msg.get('mentions')
            mentions: list[str] = []
            for who in (asked if isinstance(asked, list) else [])[:MAX_MENTIONS]:
                if isinstance(who, str) and who in room.members and who != me.id and who not in mentions:
                    mentions.append(who)
            if mentions:
                said['mentions'] = mentions
            answered = msg.get('re')
            if isinstance(answered, str) and answered in room.said:
                said['re'] = answered
            self.remember_said(room, said['id'], me.id)
            room.log.append({**said, 'sticker': sticker} if sticker else dict(said))
            if say_ref:
                room.say_refs[say_ref] = said['id']
                while len(room.say_refs) > SAY_REFS_KEPT:
                    room.say_refs.pop(next(iter(room.say_refs)))
                await self.broadcast(room, said, skip=me.id)
                await self.send(me, {**said, 'ref': given})
            elif sticker:
                await self.broadcast_split(room, {**said, 'sticker': sticker}, {**said, 'text': '(sticker)'})
            else:
                await self.broadcast(room, said)
        elif kind == 'private':
            await self.private(room, me, msg)
        elif kind == 'private-got':
            await self.private_got(room, me, msg)
        elif kind == 'media-start':
            await self.media_start(room, me, msg)
        elif kind == 'media-part':
            await self.media_part(room, me, msg)
        elif kind == 'media-cancel':
            media = self.media.get(str(msg.get('id') or ''))
            if media is not None and media.owner == me.id and not media.done:
                self.media_drop(media)
        elif kind == 'edit':
            mid = await self.own_message(room, me, msg)
            text = clean_text(msg.get('text'))
            if mid and text:
                stamp_ms = now_ms()
                for item in room.log:
                    if item['id'] == mid:
                        # When it changed: given to a device coming back that saw it before.
                        item.update(text=text, edited=True, changed=stamp_ms)
                await self.broadcast(room, {'t': 'edited', 'id': mid, 'text': text, 'at': stamp_ms}, v=3)
        elif kind == 'unsend':
            mid = await self.own_message(room, me, msg)
            if mid:
                room.said.pop(mid, None)
                for media in [m for m in self.media.values() if m.said == mid]:
                    self.media_drop(media)
                for item in room.log:
                    if item['id'] == mid:
                        item.pop('sticker', None)
                        item.pop('media', None)
                        item.update(text='', unsent=True, changed=now_ms())
                await self.broadcast(room, {'t': 'unsent', 'id': mid}, v=3)
        elif kind == 'cmd' and not is_host:
            do = msg.get('do')
            if do not in COMMANDS:
                return
            if not self.allowed(room, me, COMMANDS[do]):
                await self.send(me, {'t': 'error', 'code': 'not-allowed', 'do': do})
                return
            ask: dict[str, Any] = {'t': 'cmd', 'do': do, 'from': me.id, 'name': me.name}
            if do == 'seek':
                pos = msg.get('pos')
                if not isinstance(pos, (int, float)) or isinstance(pos, bool) or not 0 <= pos < 86400:
                    return
                ask['pos'] = float(pos)
            if do == 'queue':
                track = clean_track(msg.get('track'))
                if track is None:
                    return
                ask['track'] = track
            await self.send(room.members.get(room.host), ask)
        elif kind == 'perms' and is_host:
            asked = msg.get('perms')
            if isinstance(asked, dict):
                for what, level in asked.items():
                    if what in DEFAULT_PERMS and level in PERM_LEVELS:
                        room.perms[what] = level
                await self.quiet_typing(room)
                await self.tell_members(room)
        elif kind == 'role' and is_host:
            target = room.members.get(str(msg.get('id') or ''))
            role = msg.get('role')
            if target is not None and target.id != me.id and role in ('co', 'member'):
                if role == 'co':
                    room.cos.add(target.id)
                else:
                    room.cos.discard(target.id)
                await self.quiet_typing(room)
                await self.tell_members(room)
        elif kind == 'restore' and is_host:
            # This server forgot the room, and its admin says again what only
            # the admin can: who is a co-admin (they may not be back yet) and
            # who was removed (who then does not come back on their token, and
            # is told so).
            for what, into in (('cos', (room.cos,)), ('out', (room.barred, room.removed))):
                asked = msg.get(what)
                for who in (asked if isinstance(asked, list) else [])[:100]:
                    if isinstance(who, str) and _MSG_ID.match(who) and who != me.id:
                        for kept in into:
                            kept.add(who)
            await self.tell_members(room)
        elif kind == 'typing':
            stamp = time.time()
            if msg.get('on'):
                if (not room.chat and not is_host) or not self.allowed(room, me, 'chat'):
                    return
                if me.typing and stamp - me.typing_at < TYPING_EVERY:
                    return
                me.typing, me.typing_at = True, stamp
                await self.broadcast(room, {'t': 'typing', 'from': me.id, 'name': me.name, 'on': True}, skip=me.id, v=2)
            else:
                await self.stop_typing(room, me)
        elif kind == 'mark':
            mid = msg.get('id')
            emoji = msg.get('e')
            stamp = time.time()
            if not (isinstance(mid, str) and _MSG_ID.match(mid)) or emoji not in MARKS:
                return
            if stamp - me.last_mark < MARK_EVERY or (not room.chat and not is_host):
                return
            me.last_mark = stamp
            await self.broadcast(room, {
                't': 'mark', 'id': mid, 'e': emoji, 'on': msg.get('on') is not False, 'from': me.id, 'name': me.name,
            }, v=2)
        elif kind == 'rename':
            name = clean_name(msg.get('name'))
            if name != me.name:
                me.name = name
                await self.tell_members(room)
        elif kind == 'chat' and is_host:
            room.chat = bool(msg.get('on'))
            await self.quiet_typing(room)
            await self.tell_members(room)
        elif kind == 'renew' and is_host:
            if time.time() - room.renewed >= RENEW_EVERY:
                await self.renew(room)
        elif kind == 'let' and is_host:
            guest = room.pending.pop(str(msg.get('id') or ''), None)
            if guest is None:
                return
            if msg.get('yes'):
                room.members[guest.id] = guest
                await self.send(guest, self.welcome(room, guest))
                await self.tell_members(room)
            else:
                await self.send(guest, {'t': 'denied'})
        elif kind == 'ask' and is_host:
            room.ask = bool(msg.get('on'))
            await self.tell_members(room)
        elif kind == 'kick' and is_host:
            target = room.members.get(str(msg.get('id') or ''))
            if target is not None and target.id != me.id:
                await self.send(target, {'t': 'kicked'})
                gone, target.ws = target.ws, None
                room.removed.add(target.id)
                await self.drop(room, target)
                if gone is not None:
                    self.close_after(gone, 4001, 'removed')
        elif kind == 'promote' and is_host:
            target = room.members.get(str(msg.get('id') or ''))
            if target is not None and target.id != me.id:
                await self.hand_over(room, target, 'handed')
                await self.tell_members(room)
        elif kind == 'leave':
            await self.drop(room, me)
        elif kind == 'end' and is_host:
            await self.broadcast(room, {'t': 'ended'}, skip=me.id)
            # Its own people away now are told it ended when they come back,
            # by whichever of its codes they have.
            stamp = time.time()
            for code in [room.code] + [old for old, (_, r) in self.retired.items() if r is room]:
                self.ended[code] = (stamp, room.uid)
            self.rooms.pop(room.code, None)
            log.info('room ended (%d rooms)', len(self.rooms))
        elif kind == 'end':
            # Ended by a device that was the admin a moment ago (it handed the
            # room on, or lost it while away): it goes, and the room goes on.
            await self.drop(room, me)


def health(connection: ServerConnection, request: Request) -> Optional[Response]:
    """Anything but the room channel is a health check (and what wakes a
    sleeping free instance)."""

    if request.path.split('?')[0] != '/ws':
        response = connection.respond(200, 'Dannify rooms\n')
        response.headers['Access-Control-Allow-Origin'] = '*'
        response.headers['Cache-Control'] = 'no-store'
        return response
    return None


class _QuietProbes(logging.Filter):
    """Render's health checks and plain GETs are not news: websockets'
    "connection rejected" for every answered GET, and "opening handshake
    failed" for a probe that only opens and closes the port or asks with
    HEAD, are left out, so real errors are not buried under them."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if message.startswith('connection rejected'):
            return False
        if message.startswith('opening handshake failed'):
            cause = record.exc_info[1] if record.exc_info else None
            while cause is not None and cause.__cause__ is not None:
                cause = cause.__cause__
            if isinstance(cause, (EOFError, ConnectionError)):
                return False
            # A HEAD (an uptime monitor, a link preview): it never was a room.
            return not (isinstance(cause, ValueError) and str(cause).startswith('unsupported HTTP method'))
        return True


async def main(port: int) -> None:
    import signal

    relay = Relay()
    sweeper = asyncio.create_task(relay.sweep())
    seeding = asyncio.create_task(relay.seed_from_live_site())
    stop = asyncio.Event()
    try:
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    except (NotImplementedError, AttributeError):
        pass  # Windows: Ctrl+C ends it as before
    async with serve(relay.handle, '0.0.0.0', port, process_request=relay.process_request, max_size=MAX_MESSAGE,
                     ping_interval=PING_EVERY, ping_timeout=PING_WAIT, compression=None) as server:
        log.info('Dannify rooms on port %d', port)
        try:
            await stop.wait()
            log.info('going down: telling everyone to come back')
            await relay.shutdown()
            server.close()
        finally:
            sweeper.cancel()
            seeding.cancel()


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    logging.getLogger('websockets.server').addFilter(_QuietProbes())
    asyncio.run(main(int(os.environ.get('PORT', '8080'))))
