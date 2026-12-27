"""Fixes and switches every installed copy takes without an update (see
Backend/dannify/live.py and control.py, and docs/CONTROL.md for when to use
which).

    python packaging/live_details.py
        What copies are told now (config/live.json), and whether its signature
        is good.

    python packaging/live_details.py --online
        The same for the file copies actually fetch (GitHub's main branch):
        whether a change has gone out yet.

    python packaging/live_details.py [--clients FILE | --no-clients]
                                     [--emergency VERSION [--from VERSION] --note TEXT | --no-emergency]
                                     [--notice ID --notice-text TEXT [--days N] | --no-notice]
                                     [--require VERSION [--platforms LIST] [--require-note TEXT] | --no-require]
                                     [--pause ID [--pause-text TEXT] [--hours N] [--only-platforms LIST]
                                      [--only-versions FROM-TO] | --resume]
                                     [--off FEATURES [--off-text TEXT] [--hours N] [--only-platforms LIST]
                                      [--only-versions FROM-TO]] [--on FEATURES|all]
                                     [--repo OWNER/NAME [--page URL] | --no-repo]
                                     [--source URL ... | --no-sources]
                                     [--lease DAYS [--lease-text TEXT] | --no-lease]
                                     [--room-server wss://... | --no-room-servers]
                                     [--control-key HEX ... | --built-in-control-keys]
        Change it. The version goes up by one, the file is signed with the
        release key (DANNIFY_RELEASE_KEY, or ~/.dannify/release-signing.key)
        and checked exactly as the app checks it, in the live site's clone
        (public/live.json on this repository's `live` branch, in live-site;
        DANNIFY_LIVE_SITE to point elsewhere), and copied to the
        public clone's config/ while that still has one. Then commit and push
        both: the live site rebuilds in about half a minute, and copies from
        4.18 on take it within a minute; older ones read the public copy.

What each does:
    --clients FILE      The identities YouTube is asked with, as innertube.py
                        reads clients.json (an "_order" list sets the order).
                        Songs that stopped playing everywhere at once are put
                        right everywhere at once.
    --emergency 4.15.0.1 --from 4.15.0 --note "Songs play again"
                        A fix build copies from 4.15.0 up to it should take now:
                        they say so plainly and fetch it straight away. The
                        build itself is published like any release, tagged
                        v4.15.0.1, and shown as "4.15.0 · fix 1".
    --notice outage-1 --notice-text "YouTube is down; saved music plays" --days 2
                        A line everyone sees once.
    --require 4.16.0 [--platforms windows,android] [--require-note "Why"]
                        The oldest version anyone may still use: a copy older
                        than it shows only "update to keep using Dannify" and
                        the button that does it, until it has. Make sure the
                        release is out for every platform named first: a copy
                        with nothing to update to can only send people to the
                        download page. Copies from 4.16.0 on obey it.

The owner's switches (copies from 4.16.0 on; older ones only obey --require):
    --pause security-1 --pause-text "Dannify is paused while a problem is fixed"
                        Everything stops: nothing plays, downloads stop where
                        they are, and the window shows these words and nothing
                        else, until --resume. With --emergency too, paused
                        copies are offered the fix and come back on it.
                        --hours ends it by itself; --only-platforms android and
                        --only-versions 4.16.0-4.16.2 narrow who it is for.
    --resume            Ends the pause.
    --off downloads,lyrics_publish [--off-text "Back tomorrow"]
                        Switches parts off; the window says so with these words.
                        Parts: streaming (songs from YouTube; saved music still
                        plays), downloads, browse (search, Home, artists),
                        lyrics, lyrics_search, lyrics_publish, account (YouTube
                        Music sign-in and all done with it), links, share,
                        reports, listenbrainz, updates, rooms (listening
                        together). Same --hours,
                        --only-platforms and --only-versions as a pause.
    --on downloads      Switches parts back on (--on all: every one).
    --repo Owner/Name [--page https://...]
                        Updates (and this file) come from that repository from
                        now on, and people are sent to --page for them by hand.
                        Its releases must be signed with this same key, and this
                        file must be published there too. The original
                        repository is still asked for this file, so --no-repo
                        signed there always takes it back.
    --source https://...
                        One more address this file is fetched from, for networks
                        that cannot reach GitHub (repeat for several, up to 5).
    --lease 30 [--lease-text TEXT] [--lease-fresh]
                        A copy that has not fetched this file for 30 days stops
                        until it connects once: an offline copy cannot hide from
                        a pause for longer than that. 30 days unless set (copies
                        from 4.17 on); --no-lease turns it off. --lease-fresh:
                        only this file signed within the lease counts, so sign
                        it again at least that often.
    --control-key 3d0f4ce4...
                        The control keys the owner's site may sign with (its
                        public half, 64 hex characters; repeat for up to 4),
                        in place of the one built in: how a key that leaked
                        is replaced. Copies drop a file signed with a key no
                        longer named. --built-in-control-keys goes back to
                        the one built in.
    --room-server wss://rooms.example/ws
                        The relay listening rooms go through (rooms/server.py),
                        in place of the one built in (dannify-rooms on Render's
                        free plan). Repeat for spares; --off rooms switches
                        listening together off altogether.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'Backend'))
sys.path.insert(0, str(ROOT / 'packaging'))

import release_key  # noqa: E402
from dannify import control, live, signing, updates  # noqa: E402

# The live site's folder (this repository's `live` branch, checked out with
# `git worktree add live-site live`, served by the dannify-live static site):
# where the file lives.
# DANNIFY_LIVE_SITE to point elsewhere.
SITE = Path(os.environ.get('DANNIFY_LIVE_SITE') or ROOT / 'live-site')
# The public repository, this one (DANNIFY_PUBLIC to point elsewhere): copies
# from before 4.18 read its config/, so the file is copied there too while it
# still has one.
PUBLIC = Path(os.environ.get('DANNIFY_PUBLIC') or ROOT)
MIRROR = PUBLIC / 'config' / 'live.json' if (PUBLIC / 'config').is_dir() else None
if (SITE / 'public').is_dir():
    FILE = SITE / 'public' / 'live.json'
else:
    FILE = (PUBLIC if (PUBLIC / 'config').is_dir() else ROOT) / 'config' / 'live.json'
    MIRROR = None
PLATFORMS = {'windows', 'linux', 'macos', 'android'}


def read() -> dict:
    return json.loads(FILE.read_text(encoding='utf-8')) if FILE.is_file() else {'version': 0}


def control_version() -> int:
    """The version of the file the owner's site last put out (on the live
    site, or the public control branch): a file signed here has to be newer
    to have the last word."""

    import urllib.request

    def version(url: str, key: str) -> int:
        try:
            request = urllib.request.Request(url, headers={'Cache-Control': 'no-cache', 'User-Agent': 'Dannify'})
            with urllib.request.urlopen(request, timeout=15) as r:
                return int(json.loads(r.read().decode('utf-8')).get(key) or 0)
        except Exception:
            return 0

    return max(
        version(f'{live.LIVE_SITE}/v.json', 'control'),
        version(f'https://raw.githubusercontent.com/{updates.DEFAULT_REPO}/control/config/live.json', 'version'),
    )


def describe(found: dict) -> str:
    clients = found.get('clients') or {}
    em = found.get('emergency') or {}
    notice = found.get('notice') or {}
    lines = [f"  version    {found.get('version')}"]
    names = [k for k in clients if not str(k).startswith('_')]
    lines.append(f"  clients    {', '.join(names) if names else '(the ones built in)'}")
    req = found.get('required') or {}
    if req:
        where = ', '.join(req.get('platforms') or []) or 'every platform'
        lines.append(f"  required   {req.get('version')} on {where}")
    else:
        lines.append('  required   (none)')
    if em:
        lines.append(f"  emergency  {em.get('version')} for copies from {em.get('from') or '(any older)'}: "
                     f"{(em.get('notes') or {}).get('en', '') if isinstance(em.get('notes'), dict) else em.get('notes')}")
    else:
        lines.append('  emergency  (none)')
    if notice:
        until = notice.get('until')
        when = time.strftime('%Y-%m-%d %H:%M', time.localtime(until)) if until else 'no end'
        lines.append(f"  notice     {notice.get('id')}: {(notice.get('text') or {}).get('en', '')} (until {when})")
    else:
        lines.append('  notice     (none)')
    pause = found.get('pause')
    if pause:
        pause = pause if isinstance(pause, dict) else {}
        lines.append(f"  PAUSE      {pause.get('id') or 'paused'}: {_words(pause.get('text'))}{_scope(pause)}")
    else:
        lines.append('  pause      (none: running)')
    off = found.get('off') or {}
    if isinstance(off, list):
        off = {name: {} for name in off}
    if off:
        for name, entry in off.items():
            entry = entry if isinstance(entry, dict) else {}
            lines.append(f"  OFF        {name}: {_words(entry.get('text'))}{_scope(entry)}")
    else:
        lines.append('  off        (nothing switched off)')
    moved = found.get('updates') or {}
    if moved:
        lines.append(f"  updates    from {moved.get('repo') or '(the original)'}"
                     f"{', page ' + moved['page'] if moved.get('page') else ''}")
    else:
        lines.append('  updates    from the original repository')
    for url in found.get('sources') or []:
        lines.append(f'  source     {url}')
    lease = found.get('lease') or {}
    if not lease:
        lines.append('  lease      30 days (built in)')
    elif not lease.get('days'):
        lines.append('  lease      off')
    else:
        lines.append(f"  lease      {lease.get('days')} days" + (', fresh files only' if lease.get('fresh') else ''))
    relays = (found.get('rooms') or {}).get('servers') or []
    lines.append(f"  rooms      {', '.join(relays)}" if relays else '  rooms      through the relay built in')
    keys = found.get('control_keys')
    if keys is not None:
        lines.append(f"  control    {', '.join(k[:12] + '…' for k in keys)}" if keys else '  control    no key: the owner site is shut out')
    else:
        lines.append('  control    the key built in')
    if found.get('signed_at'):
        lines.append(f"  signed     {time.strftime('%Y-%m-%d %H:%M', time.localtime(found['signed_at']))}")
    return '\n'.join(lines)


def _words(text) -> str:
    if isinstance(text, dict):
        return text.get('en') or next(iter(text.values()), '') or '(the app\'s own words)'
    return text or "(the app's own words)"


def _scope(entry: dict) -> str:
    parts = []
    if entry.get('platforms'):
        parts.append('on ' + ', '.join(entry['platforms']))
    versions = entry.get('versions') or {}
    if versions:
        parts.append(f"versions {versions.get('from') or 'any'} to {versions.get('to') or 'any'}")
    if entry.get('until'):
        parts.append('until ' + time.strftime('%Y-%m-%d %H:%M', time.localtime(entry['until'])))
    return f" ({'; '.join(parts)})" if parts else ''


def _names(value: str) -> list[str]:
    names = [n.strip().lower() for n in value.split(',') if n.strip()]
    unknown = [n for n in names if n not in control.FEATURES and n != 'all']
    if unknown:
        raise SystemExit(f'unknown part(s): {", ".join(unknown)} (known: {", ".join(control.FEATURES)})')
    return names


def _narrowed(entry: dict, args) -> dict:
    """--hours, --only-platforms and --only-versions, on a pause or a switch."""

    if args.hours:
        entry['until'] = int(time.time() + args.hours * 3600)
    if args.only_platforms:
        named = [p.strip().lower() for p in args.only_platforms.split(',') if p.strip()]
        unknown = [p for p in named if p not in PLATFORMS]
        if unknown:
            raise SystemExit(f'unknown platform(s): {", ".join(unknown)} (known: {", ".join(sorted(PLATFORMS))})')
        entry['platforms'] = named
    if args.only_versions:
        low, _, high = args.only_versions.partition('-')
        entry['versions'] = {'from': low.strip().lstrip('vV'), 'to': high.strip().lstrip('vV')}
    return entry


def online() -> int:
    """What copies fetch right now, checked as they check it."""

    base = f'{live.LIVE_SITE}/{FILE.name}'

    def get(url: str) -> bytes:
        request = urllib.request.Request(url, headers={'User-Agent': 'Dannify', 'Cache-Control': 'no-cache'})
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read(live.MAX_BYTES)

    try:
        raw = get(base)
        signature = get(base + signing.SIGNATURE_SUFFIX).decode('ascii', 'replace')
    except Exception as exc:
        print(f'Could not fetch {base}: {exc}')
        return 1
    found = live.accept(raw, signature, release_key._shipped_public_key())
    if not found:
        print('The published file is NOT accepted by the app (unsigned, or changed since it was signed).')
        return 1
    print(f'What copies fetch now ({base}):')
    print(describe(found))
    local = read()
    if int(local.get('version') or 0) > found['version']:
        print(f"\nThis checkout has version {local.get('version')}: not out yet. Commit and push the live branch.")
    return 0


def main(argv: list[str]) -> int:
    # The owner's words may hold any character; a console that cannot show
    # one shows a stand-in rather than stopping halfway.
    try:
        sys.stdout.reconfigure(errors='replace')
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--clients')
    ap.add_argument('--no-clients', action='store_true')
    ap.add_argument('--emergency')
    ap.add_argument('--from', dest='from_version')
    ap.add_argument('--note')
    ap.add_argument('--no-emergency', action='store_true')
    ap.add_argument('--notice')
    ap.add_argument('--notice-text')
    ap.add_argument('--days', type=float, default=0)
    ap.add_argument('--no-notice', action='store_true')
    ap.add_argument('--require')
    ap.add_argument('--platforms')
    ap.add_argument('--require-note')
    ap.add_argument('--no-require', action='store_true')
    ap.add_argument('--pause')
    ap.add_argument('--pause-text')
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--off')
    ap.add_argument('--off-text')
    ap.add_argument('--on')
    ap.add_argument('--hours', type=float, default=0)
    ap.add_argument('--only-platforms')
    ap.add_argument('--only-versions')
    ap.add_argument('--repo')
    ap.add_argument('--page')
    ap.add_argument('--no-repo', action='store_true')
    ap.add_argument('--source', action='append')
    ap.add_argument('--no-sources', action='store_true')
    ap.add_argument('--lease', type=float)
    ap.add_argument('--lease-text')
    ap.add_argument('--no-lease', action='store_true')
    ap.add_argument('--lease-fresh', action='store_true')
    ap.add_argument('--room-server', action='append')
    ap.add_argument('--no-room-servers', action='store_true')
    ap.add_argument('--control-key', action='append')
    ap.add_argument('--built-in-control-keys', action='store_true')
    ap.add_argument('--online', action='store_true')
    args = ap.parse_args(argv)

    if args.online:
        return online()
    details = read()
    sig_path = FILE.with_name(FILE.name + signing.SIGNATURE_SUFFIX)
    changing = any([args.clients, args.no_clients, args.emergency, args.no_emergency, args.notice, args.no_notice,
                    args.require, args.no_require, args.pause, args.resume, args.off, args.on, args.repo,
                    args.no_repo, args.source, args.no_sources, args.lease, args.no_lease,
                    args.room_server, args.no_room_servers, args.control_key, args.built_in_control_keys])
    if (args.hours or args.only_platforms or args.only_versions) and not (args.pause or args.off):
        raise SystemExit('--hours, --only-platforms and --only-versions go with --pause or --off')
    if args.pause and args.resume:
        raise SystemExit('--pause or --resume, not both')
    if not changing:
        if not FILE.is_file():
            print(f'No {FILE.name} yet: copies use what is built into them.')
            return 0
        found = live.accept(FILE.read_bytes(), sig_path.read_text(encoding='ascii') if sig_path.is_file() else '',
                            release_key._shipped_public_key())
        if not found:
            print(f'{FILE.name} is NOT accepted by the app (unsigned, or changed since it was signed).')
            return 1
        print(f'What every copy is told ({FILE}):')
        print(describe(found))
        return 0

    if args.clients:
        details['clients'] = json.loads(Path(args.clients).read_text(encoding='utf-8'))
    if args.no_clients:
        details.pop('clients', None)
    if args.emergency:
        if not args.note:
            raise SystemExit('an emergency fix needs --note: what it puts right, in a few words')
        details['emergency'] = {
            'version': args.emergency.lstrip('vV'),
            'from': (args.from_version or '').lstrip('vV'),
            'notes': {'en': args.note},
        }
    if args.no_emergency:
        details.pop('emergency', None)
    if args.notice:
        if not args.notice_text:
            raise SystemExit('a notice needs --notice-text')
        details['notice'] = {'id': args.notice, 'text': {'en': args.notice_text}}
        if args.days:
            details['notice']['until'] = int(time.time() + args.days * 86400)
    if args.no_notice:
        details.pop('notice', None)
    if args.require:
        details['required'] = {'version': args.require.lstrip('vV')}
        if args.platforms:
            known = {'windows', 'linux', 'macos', 'android'}
            named = [p.strip().lower() for p in args.platforms.split(',') if p.strip()]
            unknown = [p for p in named if p not in known]
            if unknown:
                raise SystemExit(f'unknown platform(s): {", ".join(unknown)} (known: {", ".join(sorted(known))})')
            details['required']['platforms'] = named
        if args.require_note:
            details['required']['notes'] = {'en': args.require_note}
    if args.no_require:
        details.pop('required', None)
    if args.pause:
        pause = {'id': args.pause[:40]}
        if args.pause_text:
            pause['text'] = {'en': args.pause_text}
        details['pause'] = _narrowed(pause, args)
    if args.resume:
        details.pop('pause', None)
    off = details.get('off') or {}
    if isinstance(off, list):
        off = {name: {} for name in off}
    if args.on:
        names = _names(args.on)
        off = {} if 'all' in names else {k: v for k, v in off.items() if k not in names}
    if args.off:
        names = _names(args.off)
        if 'all' in names:
            raise SystemExit('--off names the parts; to stop everything, use --pause')
        for name in names:
            entry = {'text': {'en': args.off_text}} if args.off_text else {}
            off[name] = _narrowed(entry, args)
    if off:
        details['off'] = off
    else:
        details.pop('off', None)
    if args.repo:
        repo = args.repo.strip('/ ')
        if not re.match(r'^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$', repo):
            raise SystemExit(f'{args.repo!r} is not owner/name')
        details['updates'] = {'repo': repo}
        if args.page:
            if not args.page.startswith('https://'):
                raise SystemExit('--page has to be an https:// address')
            details['updates']['page'] = args.page
    if args.no_repo:
        details.pop('updates', None)
    if args.source:
        sources = list(details.get('sources') or [])
        for url in args.source:
            if not url.startswith('https://'):
                raise SystemExit(f'{url}: sources have to be https:// addresses')
            if url not in sources:
                sources.append(url)
        if len(sources) > live.MAX_SOURCES:
            raise SystemExit(f'at most {live.MAX_SOURCES} sources')
        details['sources'] = sources
    if args.no_sources:
        details.pop('sources', None)
    if args.lease:
        details['lease'] = {'days': int(args.lease) if args.lease == int(args.lease) else args.lease}
        if args.lease_text:
            details['lease']['text'] = {'en': args.lease_text}
        if args.lease_fresh:
            details['lease']['fresh'] = True
    if args.no_lease:
        # Off, said out loud: unset, a copy keeps the lease built in.
        details['lease'] = {'days': 0}
    if args.room_server:
        relays = list((details.get('rooms') or {}).get('servers') or [])
        for url in args.room_server:
            if not url.startswith('wss://'):
                raise SystemExit(f'{url}: a room relay has to be a wss:// address')
            if url not in relays:
                relays.append(url)
        details['rooms'] = {'servers': relays[:5]}
    if args.no_room_servers:
        details.pop('rooms', None)
    if args.control_key:
        keys = list(dict.fromkeys(k.strip().lower() for k in args.control_key))
        bad = [k for k in keys if not re.fullmatch(r'[0-9a-f]{64}', k)]
        if bad or len(keys) > 4:
            raise SystemExit('--control-key: up to 4 public keys of 64 hex characters')
        details['control_keys'] = keys
    if args.built_in_control_keys:
        details.pop('control_keys', None)
    details['version'] = max(int(details.get('version') or 0), control_version()) + 1
    # When it was signed: a copy whose clock is well before this has been
    # set back (control.py, for the lease).
    details['signed_at'] = int(time.time())

    raw = (json.dumps(details, indent=2, ensure_ascii=False) + '\n').encode('utf-8')
    secret = release_key.load_secret()
    if signing.public_key(secret).hex() != release_key._shipped_public_key():
        raise SystemExit('this key is not the one installed copies trust (PUBLIC_KEY in updates.py)')
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_bytes(raw)
    release_key.sign_file('live', str(details['version']), FILE, secret)
    found = live.accept(FILE.read_bytes(), sig_path.read_text(encoding='ascii'), release_key._shipped_public_key())
    if not found:
        raise SystemExit('signed, but the app would not accept it: nothing to commit')
    if MIRROR is not None:
        MIRROR.write_bytes(FILE.read_bytes())
        MIRROR.with_name(MIRROR.name + signing.SIGNATURE_SUFFIX).write_bytes(sig_path.read_bytes())
    print('Signed. What every copy will be told:')
    print(describe(found))
    print(f'\nNow commit {FILE} and its .dsig and push the live branch ({SITE})', end='')
    print(f', and the copy in {MIRROR.parent} to the public main' if MIRROR is not None else '', end='')
    print('; then check with --online.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
