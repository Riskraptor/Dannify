"""Which lyrics to show when several sources answered (lyrics.py).

The checks come from a measured comparison of the sources over 47 songs.
Each source's lyrics are a ``Candidate``; ``judge`` flags what is wrong with
each and picks one:

* its recording more than 3 s longer or shorter than the track, when the
  source says how long it is (``length``): another cut;
* timing that runs past the end of the song (``past_end``, lyrics.fits);
* a live take, a remix or the like where the track is not one, or the other
  way round (``kind``);
* look-alike Cyrillic or Greek letters inside Latin words (``look_alike``):
  an upload salted against copying, whose timing was found to drift too;
* under 25 % of its words shared with the majority (``other_song``);
* line starts, aligned word by word, that agree with the majority for under
  70 % of lines (``disagrees``: another cut), or that keep a steady offset of
  over a second (``offset``): the majority wins, and a word-timed version
  that is only late or early may be shown moved by that offset;
* on a music video, timing from the album recording (lrc.red, KuGou, QQ)
  that does not agree within a second with what is tied to the video itself
  (YouTube Music by its id, LRCLIB by its length) (``album_timing``).

Copies count once: LRCLIB uploads are often YouTube Music's or Apple's
words and timing, and KuGou and QQ Music share theirs.

Word-by-word timing is only used when its recording is within 3 s of the
track and its line starts sit within half a second of another source;
otherwise the same lyrics are shown line by line.
"""

from __future__ import annotations

import difflib
import re
import statistics
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Optional

# A recording this much longer or shorter than the track is another cut.
LENGTH_SLACK = 3.0
# The share of line starts within a second of each other for two timings to
# be of the same cut.
AGREE = 0.7
# A steady offset above this (seconds) is a timing of its own.
OFFSET = 1.0
# Fewer words than this in common with the majority: another song.
SAME_SONG = 0.25
# Words, or line starts within a tenth of a second, this alike: a copy.
COPY = 0.9
# Word timing is shown when its line starts sit this close (median, s) to
# another source's.
WORDS_CLOSE = 0.5
# Look-alike letters inside Latin words: at least this many, in at least
# this share of the Latin words, is a doctored text. (The one found had them
# in half its words; a stray few turn up in honest lyrics, Apple's too.)
LOOK_ALIKES = 5
LOOK_ALIKE_SHARE = 0.05
# Lyrics with fewer distinct words than this are too short to call another song.
MIN_TOKENS = 12

# Flags that make a candidate another recording: it has no vote on timing.
HARD = frozenset({'length', 'past_end', 'kind'})
# On a music video: the sources tied to the video, and the album ones.
TIED = frozenset({'ytm', 'lrclib'})
ALBUM = frozenset({'lrcred', 'kugou', 'qq'})

# Which of two equally good timings wins a tie, highest first. YouTube
# Music's is for the very recording (by its id); lrc.red's was right every
# time it answered; LRCLIB's exact match beats its search.
_TRUST = {'ytm': 6, 'lrcred': 5, 'lrclib!': 4, 'kugou': 3, 'lrclib': 2, 'qq': 1}

# Cyrillic and Greek letters that look Latin, and the letters they pass for.
_LOOKS = 'аеорсухіјѕԁӏАВЕКМНОРСТХУІЈЅοαερτυικνΑΒΕΖΗΙΚΜΝΟΡΤΥΧ'
_LATIN = 'aeopcyxijsdlABEKMHOPCTXYIJSoaeptuikvABEZHIKMNOPTYX'
_UNLOOK = str.maketrans(_LOOKS, _LATIN)
_LOOK_ALIKE = re.compile(f'(?<=[A-Za-z])[{_LOOKS}]|[{_LOOKS}](?=[A-Za-z])')
_LATIN_WORD = re.compile(r'\w*[A-Za-z]\w*')

_STAMP_ANY = re.compile(r'([\[<])(\d+):(\d+(?:\.\d+)?)([\]>])')
_WORD_STAMP = re.compile(r'<\d+:\d+(?:\.\d+)?>')
_TITLE_STOP = frozenset({
    'the', 'and', 'you', 'your', 'for', 'with', 'feat', 'remix', 'live', 'version', 'edit', 'mix',
    'official', 'video', 'audio', 'lyrics', 'music',
})


def look_alikes(text: str) -> int:
    """How many Cyrillic or Greek look-alike letters sit inside Latin words."""

    return len(_LOOK_ALIKE.findall(text or ''))


def doctored(text: str) -> bool:
    """Latin words salted with look-alike letters, many of them."""

    found = look_alikes(text)
    if found < LOOK_ALIKES:
        return False
    latin = len(_LATIN_WORD.findall(text or ''))
    return found >= LOOK_ALIKE_SHARE * max(1, latin)


def _fold(text: str) -> str:
    from .library import fold

    return fold((text or '').translate(_UNLOOK))


def tokens(text: str) -> set[str]:
    return {w for w in _fold(text).split() if len(w) > 1}


def overlap(a: set[str], b: set[str]) -> float:
    """Words in common over words in either (0..1)."""

    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def shift_lrc(synced: str, seconds: float) -> str:
    """Every line and word time moved by *seconds* (never before 0)."""

    def move(m: re.Match) -> str:
        t = max(0.0, int(m.group(2)) * 60 + float(m.group(3)) + seconds)
        cs = int(round(t * 100))
        minutes, rest = divmod(cs, 6000)
        return f'{m.group(1)}{minutes:02d}:{rest / 100:05.2f}{m.group(4)}'

    return _STAMP_ANY.sub(move, synced or '')


def strip_words(synced: str) -> str:
    """The same lyrics timed line by line: word times taken out."""

    return '\n'.join(re.sub(r'\s+', ' ', _WORD_STAMP.sub('', line)).rstrip() for line in (synced or '').splitlines())


@dataclass
class Agreement:
    """Two timings compared line start by line start."""

    matched: int
    within1: float  # share of line starts within a second of each other
    shape1: float  # share within a second of the median offset
    offset: float  # median offset (a minus b), seconds
    close: float  # median distance, seconds
    same: float  # share within a tenth of a second (one copied the other)

    @property
    def relation(self) -> str:
        if self.within1 >= AGREE or (self.shape1 >= AGREE and abs(self.offset) <= OFFSET):
            return 'same'
        if self.shape1 >= AGREE:
            return 'offset'
        return 'cut'


def _word_seq(lines: list[dict[str, Any]]) -> tuple[list[str], list[Optional[float]]]:
    seq: list[str] = []
    starts: list[Optional[float]] = []
    for line in lines:
        for i, word in enumerate(_fold(line['text']).split()):
            seq.append(word)
            starts.append(float(line['time']) if i == 0 else None)
    return seq, starts


def compare(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> Optional[Agreement]:
    """Align two timed texts word by word, in order (so line breaks and
    choruses written out or not do not matter), and compare when the words
    that start a line in both are sung. None when too little lines up."""

    return _compare_seqs(_word_seq(a), _word_seq(b))


def _compare_seqs(a: tuple[list[str], list[Optional[float]]], b: tuple[list[str], list[Optional[float]]]) -> Optional[Agreement]:
    sa, ta = a
    sb, tb = b
    if not sa or not sb:
        return None
    diffs: list[float] = []
    for block in difflib.SequenceMatcher(None, sa, sb, autojunk=False).get_matching_blocks():
        if block.size < 3:
            continue
        for k in range(block.size):
            x, y = ta[block.a + k], tb[block.b + k]
            if x is not None and y is not None:
                diffs.append(x - y)
    if len(diffs) < 4:
        return None
    n = len(diffs)
    med = statistics.median(diffs)
    return Agreement(
        matched=n,
        within1=sum(1 for d in diffs if abs(d) <= 1.0) / n,
        shape1=sum(1 for d in diffs if abs(d - med) <= 1.0) / n,
        offset=med,
        close=statistics.median(abs(d) for d in diffs),
        same=sum(1 for d in diffs if abs(d) <= 0.1) / n,
    )


@dataclass(eq=False)
class Candidate:
    """One source's lyrics for the song, and what the checks made of them."""

    source: str
    synced: Optional[str] = None
    plain: Optional[str] = None
    length: float = 0.0  # the recording's length as the source has it (0: not said)
    title: str = ''  # what the source calls the song
    exact: bool = False  # LRCLIB's exact match (or YouTube Music's, by id)
    credit: str = ''
    # Worked out by judge():
    lines: list = field(default_factory=list)
    flags: set = field(default_factory=set)
    words: bool = False  # timed word by word
    words_ok: bool = False  # ... and that timing may be shown
    shifted: float = 0.0  # moved by this much to agree with the majority
    _tokens: Optional[set] = None
    _seq: Optional[tuple] = None

    @property
    def key(self) -> str:
        return 'lrclib!' if self.source == 'lrclib' and self.exact else self.source

    @property
    def trust(self) -> int:
        return _TRUST.get(self.key, 0)

    @property
    def timed(self) -> bool:
        return len(self.lines) >= 3

    @property
    def text(self) -> str:
        if self.lines:
            return '\n'.join(line['text'] for line in self.lines)
        return (self.plain or '').strip()

    @property
    def seq(self) -> tuple[list[str], list[Optional[float]]]:
        """Its words in order, folded, and the time of each that starts a line."""

        if self._seq is None:
            self._seq = _word_seq(self.lines)
        return self._seq

    @property
    def tokens(self) -> set:
        if self._tokens is None:
            self._tokens = {w for w in self.seq[0] if len(w) > 1} if self.lines else tokens(self.text)
        return self._tokens

    def gap(self, duration: int) -> float:
        """How far its recording is from the track's length, for a tie."""

        if self.source == 'ytm':
            return 0.0  # the very recording
        if not self.length or not duration:
            return 1.5
        gap = abs(self.length - duration)
        return 0.0 if gap <= 1.0 else gap

    def shown(self) -> Optional[str]:
        """Its timing as it would be shown."""

        if not self.synced:
            return None
        return self.synced if self.words_ok else (strip_words(self.synced) if self.words else self.synced)


@dataclass
class Verdict:
    chosen: Optional[Candidate]
    passing: list
    candidates: list
    # Nothing passed, or nothing word-timed may be shown: KuGou is worth asking.
    wants_words: bool
    # Nothing passed, or word timing found has no other source to vouch for
    # its line starts: QQ Music's (line-timed) is worth asking.
    wants_check: bool

    def report(self) -> list[dict[str, Any]]:
        return [
            {
                'source': c.source, 'flags': sorted(c.flags), 'timed': c.timed, 'words': c.words,
                'words_ok': c.words_ok, 'length': c.length, 'shifted': round(c.shifted, 2), 'chosen': c is self.chosen,
            }
            for c in self.candidates
        ]


def title_words(name: str, artists: list[str]) -> set[str]:
    """The title's own words, as lyrics would sing them."""

    from .lyrics import _base_title
    from .lyrics_more import clean_title

    title, _primary = clean_title(name, artists)
    return {w for w in _fold(_base_title(title)).split() if len(w) >= 3 and w not in _TITLE_STOP}


# Comparisons already made, by the two timings compared: a lookup judges
# again as KuGou and QQ Music answer, and the pairs it has seen stay seen.
_compared: "OrderedDict[tuple[int, int], Optional[Agreement]]" = OrderedDict()
_compared_lock = threading.Lock()


def _flip(found: Optional[Agreement]) -> Optional[Agreement]:
    if found is None:
        return None
    return Agreement(found.matched, found.within1, found.shape1, -found.offset, found.close, found.same)


class _Pairs:
    """Comparisons of two candidates, made once."""

    def get(self, a: Candidate, b: Candidate) -> Optional[Agreement]:
        key = (hash(a.synced or ''), hash(b.synced or ''))
        with _compared_lock:
            if key in _compared:
                _compared.move_to_end(key)
                return _compared[key]
            back = (key[1], key[0])
            if back in _compared:
                return _flip(_compared[back])
        found = _compare_seqs(a.seq, b.seq)
        with _compared_lock:
            _compared[key] = found
            while len(_compared) > 512:
                _compared.popitem(last=False)
        return found

    def relation(self, a: Candidate, b: Candidate) -> Optional[str]:
        found = self.get(a, b)
        return found.relation if found else None

    def copies(self, a: Candidate, b: Candidate) -> bool:
        found = self.get(a, b)
        return bool(found and found.same >= COPY and overlap(a.tokens, b.tokens) >= COPY)


def _groups(items: list[Candidate], joined) -> list[list[Candidate]]:  # noqa: ANN001
    """Items in groups: two are in one group when *joined* says so, or are
    joined through others."""

    parent = list(range(len(items)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if joined(items[i], items[j]):
                parent[root(i)] = root(j)
    out: dict[int, list[Candidate]] = {}
    for i, item in enumerate(items):
        out.setdefault(root(i), []).append(item)
    return list(out.values())


def _voices(group: list[Candidate], copies) -> int:  # noqa: ANN001
    """How many sources a group really is: a copy of one counted adds none."""

    counted: list[Candidate] = []
    for c in sorted(group, key=lambda c: -c.trust):
        if not any(copies(c, k) for k in counted):
            counted.append(c)
    return len(counted)


def _prepare(c: Candidate, duration: int, want_title: str) -> None:
    from .lyrics import _tags, fits, parse_lrc

    c.flags = set()
    c.words_ok = False
    c.shifted = 0.0
    c._tokens = None
    c._seq = None
    lines = [line for line in parse_lrc(c.synced) if line['text']]
    # "Timed" lines that all sit at one or two moments are words alone.
    if lines and len({round(line['time'], 1) for line in lines}) < max(3, 0.3 * len(lines)):
        lines = []
    c.lines = lines
    c.words = bool(lines) and sum(1 for line in lines if len(line.get('words') or []) >= 2) >= 0.5 * len(lines)
    if c.source != 'ytm' and c.length and duration and abs(c.length - duration) > LENGTH_SLACK:
        c.flags.add('length')
    if c.timed and not fits(c.synced, duration):
        c.flags.add('past_end')
    if c.title and want_title and _tags(c.title) != _tags(want_title):
        c.flags.add('kind')
    if doctored(c.text):
        c.flags.add('look_alike')


def judge(cands: list[Candidate], song: dict[str, Any], video: bool = False) -> Verdict:
    """Check every candidate against the song and against each other, and
    pick the lyrics to show (see the top of this file)."""

    name = str(song.get('name') or '')
    artists = [str(a) for a in song.get('artists') or []]
    try:
        duration = int(float(song.get('duration') or 0))
    except (TypeError, ValueError):
        duration = 0
    for c in cands:
        _prepare(c, duration, name)
    pairs = _Pairs()

    # --- The same song? Words in common with the majority.
    wanted = title_words(name, artists)
    judged = [c for c in cands if len(c.tokens) >= MIN_TOKENS]
    groups = _groups(judged, lambda a, b: overlap(a.tokens, b.tokens) >= SAME_SONG)
    if len(groups) > 1:
        def text_copies(a: Candidate, b: Candidate) -> bool:
            return overlap(a.tokens, b.tokens) >= COPY

        def says_title(group: list[Candidate]) -> bool:
            return bool(wanted) and any(wanted <= c.tokens for c in group)

        best = max(groups, key=lambda g: (_voices(g, text_copies), says_title(g), max(c.trust for c in g)))
        for group in groups:
            if group is not best:
                for c in group:
                    c.flags.add('other_song')

    # --- The same timing? Line starts against the majority.
    timed = [c for c in cands if c.timed and 'other_song' not in c.flags]
    voters = [c for c in timed if not (c.flags & HARD)]
    if video:
        tied = [c for c in voters if c.source in TIED]
        if tied:
            for c in voters:
                if c.source in ALBUM and not any(pairs.relation(c, t) == 'same' for t in tied):
                    c.flags.add('album_timing')
            voters = [c for c in voters if 'album_timing' not in c.flags]
    clusters = _groups(voters, lambda a, b: pairs.relation(a, b) == 'same')
    majority: list[Candidate] = []
    if clusters:
        majority = max(
            clusters,
            key=lambda g: (
                _voices(g, pairs.copies),
                -min(len(c.flags) for c in g),
                -min(c.gap(duration) for c in g),
                max(c.trust for c in g),
            ),
        )
    for c in voters:
        if c in majority:
            continue
        found = [(m, pairs.get(c, m)) for m in majority]
        kinds = {a.relation for _m, a in found if a}
        if 'cut' in kinds:
            c.flags.add('disagrees')
        elif 'offset' in kinds:
            c.flags.add('offset')
            c.shifted = -statistics.median(a.offset for _m, a in found if a and a.relation == 'offset')

    # --- Word timing: its recording within 3 s, and line starts close to another source's.
    def vouched(c: Candidate) -> bool:
        if not (c.length and duration and abs(c.length - duration) <= LENGTH_SLACK):
            return False
        for other in timed:
            if other is c or other.flags & HARD or pairs.copies(c, other):
                continue
            found = pairs.get(c, other)
            if found and found.relation == 'same' and abs(found.close) <= WORDS_CLOSE:
                return True
        return False

    for c in timed:
        if c.words and not c.flags:
            c.words_ok = vouched(c)

    passing = [c for c in timed if not c.flags]
    if not any(c.words_ok for c in passing):
        # A word-timed version that is only early or late: moved by the
        # majority's offset, it may be the one shown.
        for c in voters:
            if c.flags == {'offset'} and c.words and c.shifted:
                moved = Candidate(
                    source=c.source, synced=shift_lrc(c.synced or '', c.shifted), plain=c.plain, length=c.length,
                    title=c.title, exact=c.exact, credit=c.credit,
                )
                _prepare(moved, duration, name)
                moved.shifted = c.shifted
                if not moved.flags and any(pairs.relation(moved, m) == 'same' for m in majority):
                    moved.words_ok = vouched(moved)
                    if moved.words_ok:
                        passing.append(moved)
                        majority.append(moved)
                        cands = cands + [moved]

    def show_rank(c: Candidate) -> tuple:
        return (c not in majority, not c.words_ok, -c.trust)

    def fallback_rank(c: Candidate) -> tuple:
        another = len(c.flags & (HARD | {'disagrees', 'album_timing', 'offset'}))
        return ('other_song' in c.flags, not c.timed, another, len(c.flags), -c.trust)

    if passing:
        chosen: Optional[Candidate] = min(passing, key=show_rank)
    else:
        usable = [c for c in cands if c.timed or (c.plain or '').strip()]
        chosen = min(usable, key=fallback_rank) if usable else None

    # Word timing QQ Music could vouch for. Not KuGou's: the two share
    # their timing, and a copy vouches for nothing.
    unvouched = [c for c in passing if c.words and not c.words_ok and c.source != 'kugou'
                 and c.length and duration and abs(c.length - duration) <= LENGTH_SLACK]
    return Verdict(
        chosen=chosen,
        passing=passing,
        candidates=cands,
        wants_words=not passing or not any(c.words_ok for c in passing),
        wants_check=not passing or bool(unvouched),
    )
