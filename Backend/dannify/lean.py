"""Giving freed memory back to the system.

A C library keeps what was freed, in case it is wanted again. On a phone that is
memory the system counts against Dannify when it chooses what to close, so what is
free goes back every so often, and after any burst of work has settled. Windows
gives back freed Python memory by itself. It costs a few milliseconds, off to the
side of everything that matters.
"""

from __future__ import annotations

import ctypes
import gc
import threading
import time

from loguru import logger

from .osenv import IS_ANDROID, IS_WINDOWS

# The first after the start has settled: starting leaves the most behind.
FIRST_AFTER = 25.0
EVERY = 120.0
# bionic's mallopt: M_PURGE returns what is free. M_PURGE_ALL does it for every
# thread's cache too, on the versions of Android that have it.
_M_PURGE = -101
_M_PURGE_ALL = -104

_started = False


def give_back() -> None:
    """Collect what is garbage, and hand back what is free."""

    gc.collect()
    try:
        if IS_ANDROID:
            libc = ctypes.CDLL('libc.so')
            if not libc.mallopt(_M_PURGE_ALL, 0):
                libc.mallopt(_M_PURGE, 0)
        elif not IS_WINDOWS:
            ctypes.CDLL(None).malloc_trim(0)
    except (OSError, AttributeError):
        logger.opt(exception=True).debug('freed memory not given back')


def start() -> None:
    """Keep giving back, for the life of the process. Nothing on Windows."""

    global _started
    if _started or IS_WINDOWS:
        return
    _started = True

    def run() -> None:
        time.sleep(FIRST_AFTER)
        while True:
            give_back()
            time.sleep(EVERY)

    threading.Thread(target=run, name='give-back', daemon=True).start()
