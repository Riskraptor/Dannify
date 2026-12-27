"""The icon on Dannify's shortcuts (the desktop, the Start menu, the taskbar)
after an update that brought a new one.

Shortcuts show the launcher's icon (<root>\\Dannify.exe), and an update
brings a new launcher (layout.refresh_launcher). Explorer keeps the icons it
has drawn in a cache of its own and is never told the file changed, so the
new icon reached the window, the tray and Alt+Tab while the desktop and the
pinned taskbar button went on showing the old one. Once the new launcher is
in place, Explorer is told each shortcut changed, once per new launcher.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import time
from pathlib import Path
from typing import Callable, Optional

from loguru import logger

from .base import _read_prefs, _write_prefs
from .win32 import _WIN, shell32

SHCNE_UPDATEITEM = 0x00002000
SHCNE_ASSOCCHANGED = 0x08000000
SHCNF_IDLIST = 0x0000
SHCNF_PATHW = 0x0005
SHCNF_FLUSHNOWAIT = 0x3000
# Where shortcuts live: the desktop (this user's, everyone's) and the Start
# menu's programs (likewise), wherever they have been moved to.
_FOLDERS = (0x0010, 0x0019, 0x0002, 0x0017)
_NAME = 'Dannify.lnk'


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def _folder(csidl: int) -> Optional[Path]:
    buf = ctypes.create_unicode_buffer(260)
    try:
        if shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    except Exception:
        pass
    return None


def shortcuts() -> list[Path]:
    """Dannify's shortcuts on this machine."""

    places = [_folder(csidl) for csidl in _FOLDERS]
    appdata = os.getenv('APPDATA')
    if appdata:
        places.append(Path(appdata) / 'Microsoft' / 'Internet Explorer' / 'Quick Launch' / 'User Pinned' / 'TaskBar')
    return [place / _NAME for place in places if place is not None and (place / _NAME).is_file()]


def _tell(paths: list[Path]) -> None:
    notify = shell32.SHChangeNotify
    notify.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    notify.restype = None
    for path in paths:
        notify(SHCNE_UPDATEITEM, SHCNF_PATHW | SHCNF_FLUSHNOWAIT, ctypes.c_wchar_p(str(path)), None)
    # And the icon cache as a whole: the pinned taskbar button reads from it.
    notify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)


def refresh(launcher: Optional[Path], bundled: Optional[Path], patience: float = 150.0,
            sleep: Callable[[float], None] = time.sleep, tell: Callable[[list[Path]], None] = _tell) -> bool:
    """Once *launcher* is this version's (*bundled*), have Explorer draw the
    shortcuts again, if it has not been told of this launcher yet. Whether it
    was told now."""

    if not _WIN or launcher is None:
        return False
    waited = 0.0
    want = ''
    while True:
        try:
            have = _sha256(launcher)
            want = _sha256(bundled) if bundled is not None and bundled.is_file() else have
        except OSError:
            return False
        if have == want:
            break
        if waited >= patience:
            return False  # the launcher is replaced on a later start
        sleep(5.0)
        waited += 5.0
    if _read_prefs().get('shell_icon') == want:
        return False
    try:
        tell([launcher, *shortcuts()])
    except Exception:
        logger.opt(exception=True).debug('the shortcuts were not told of the new icon')
        return False
    _write_prefs({'shell_icon': want})
    logger.info('Shortcut icons refreshed for the new launcher')
    return True
