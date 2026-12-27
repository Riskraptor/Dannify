"""A picture or a file from a listening room, kept on this computer.

Those in a room fetch what was sent from the relay's /m/<id> link (the
window draws pictures from there); "Save" puts a copy in Downloads. Only a
link on the relays rooms use (control.room_servers) is fetched, and only so
much of it.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from loguru import logger

MOST = 50 * 1024 * 1024
_MEDIA_PATH = re.compile(r'^/m/[A-Za-z0-9_-]{24}$')
_BAD_NAME = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*‪-‮⁦-⁩]')


class NotSaved(Exception):
    """Why a room's file was not kept: 'link', 'gone', 'big', 'failed'."""


def _relay_bases() -> set[str]:
    from . import control

    out = set()
    for server in control.room_servers():
        parts = urllib.parse.urlsplit(server)
        scheme = {'wss': 'https', 'ws': 'http'}.get(parts.scheme)
        if scheme and parts.netloc:
            out.add(f'{scheme}://{parts.netloc}')
    return out


def link_ok(url: str) -> bool:
    """Whether *url* is a room file on a relay rooms use."""

    parts = urllib.parse.urlsplit(str(url or ''))
    if parts.query or parts.fragment or not _MEDIA_PATH.match(parts.path or ''):
        return False
    return f'{parts.scheme}://{parts.netloc}' in _relay_bases()


def clean_name(name: str, fallback: str = 'Dannify file') -> str:
    cleaned = _BAD_NAME.sub('', str(name or '')).strip().strip('.')
    return cleaned[-120:] or fallback


def free_path(folder: Path, name: str) -> Path:
    """*folder*/*name*, or "name (2).ext" and on when it is taken."""

    target = folder / name
    stem, suffix = target.stem, target.suffix
    n = 2
    while target.exists():
        target = folder / f'{stem} ({n}){suffix}'
        n += 1
    return target


def mark_from_internet(target: Path, url: str) -> None:
    """Mark *target* as downloaded: the Mark of the Web on Windows, the
    quarantine flag on macOS. Best effort: a disk that cannot keep it
    (FAT, a network share) keeps the file without it."""

    import sys

    try:
        if sys.platform == 'win32':
            with open(f'{target}:Zone.Identifier', 'w', encoding='utf-8') as mark:
                mark.write(f'[ZoneTransfer]\r\nZoneId=3\r\nHostUrl={url}\r\n')
        elif sys.platform == 'darwin':
            import subprocess
            import time

            subprocess.run(
                ['xattr', '-w', 'com.apple.quarantine', f'0081;{int(time.time()):x};Dannify;', str(target)],
                check=False, capture_output=True, timeout=5,
            )
    except Exception:
        logger.debug('a room file could not be marked as downloaded')


def downloads_folder() -> Path:
    return Path.home() / 'Downloads'


def save(url: str, name: str, folder: Optional[Path] = None) -> Path:
    """Fetch the room's file at *url* and keep it as *name* in Downloads.
    The path it was kept at; NotSaved when it was not."""

    if not link_ok(url):
        raise NotSaved('link')
    folder = Path(folder) if folder is not None else downloads_folder()
    request = urllib.request.Request(url, headers={'User-Agent': 'Dannify'})
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            if int(answer.headers.get('Content-Length') or 0) > MOST:
                raise NotSaved('big')
            data = answer.read(MOST + 1)
    except NotSaved:
        raise
    except urllib.error.HTTPError as exc:
        raise NotSaved('gone' if exc.code == 404 else 'failed') from exc
    except Exception as exc:
        raise NotSaved('failed') from exc
    if len(data) > MOST:
        raise NotSaved('big')
    try:
        folder.mkdir(parents=True, exist_ok=True)
        target = free_path(folder, clean_name(name))
        target.write_bytes(data)
        mark_from_internet(target, url)
    except OSError as exc:
        logger.warning('a room file could not be kept: {}', exc)
        raise NotSaved('failed') from exc
    return target
