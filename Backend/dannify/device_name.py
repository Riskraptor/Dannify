"""What this device is called by its owner: the name a listening room
offers before one is typed.

A phone's own name (Settings, About phone: the one Bluetooth and Wi-Fi
Direct show), a Mac's (System Settings, Sharing), and on Windows and Linux
the name of the person signed in (a computer's own name there is most often
something like DESKTOP-7K3J2LQ, which says nothing about anyone).
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import Optional

from loguru import logger

from . import osenv

_cached: Optional[str] = None


def _android() -> str:
    from java import jclass  # noqa: PLC0415  (only inside the Android app)

    app = jclass('com.chaquo.python.Python').getPlatform().getApplication()
    resolver = app.getContentResolver()
    name = jclass('android.provider.Settings$Global').getString(resolver, 'device_name')
    if not name:
        name = jclass('android.provider.Settings$Secure').getString(resolver, 'bluetooth_name')
    if not name:
        build = jclass('android.os.Build')
        name = f'{build.MANUFACTURER} {build.MODEL}'.title() if build.MODEL else ''
    return str(name or '')


def _mac() -> str:
    out = subprocess.run(['scutil', '--get', 'ComputerName'], capture_output=True, text=True, timeout=3)
    return out.stdout.strip()


def _windows() -> str:
    import ctypes  # noqa: PLC0415

    # The account's full name (NameDisplay), when it has one.
    size = ctypes.c_ulong(0)
    secur32 = ctypes.windll.secur32
    secur32.GetUserNameExW(3, None, ctypes.byref(size))
    if size.value:
        buf = ctypes.create_unicode_buffer(size.value)
        if secur32.GetUserNameExW(3, buf, ctypes.byref(size)):
            return buf.value
    return os.environ.get('USERNAME', '')


def _linux() -> str:
    import pwd  # noqa: PLC0415

    entry = pwd.getpwuid(os.getuid())
    return (entry.pw_gecos or '').split(',')[0] or entry.pw_name


def clean(name: str) -> str:
    text = re.sub(r'[\x00-\x1f\x7f]', '', str(name or '')).strip()
    return text[:32]


def name() -> str:
    """The device's name, or '' when it has none to give. Asked once."""

    global _cached
    if _cached is None:
        try:
            if osenv.IS_ANDROID:
                found = _android()
            elif osenv.IS_MAC:
                found = _mac()
            elif osenv.IS_WINDOWS:
                found = _windows()
            else:
                found = _linux()
        except Exception as exc:  # noqa: BLE001
            logger.debug('no name for this device: {}', exc.__class__.__name__)
            found = ''
        _cached = clean(found)
    return _cached
