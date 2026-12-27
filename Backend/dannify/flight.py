"""One lookup at a time per key.

Parts of the window often ask for the same thing at the same moment: the
lyrics shown and the lyrics fetched ahead, three players asking about the
song starting, a page opened twice before its first answer came. Each used to
go out to YouTube or the lyrics services on its own. With ``once`` whoever
asks while the same lookup is running waits for that answer instead.

Only a lookup still running is shared. Keeping answers is each caller's own
cache's business, so nothing here grows old: the next ask after an answer
asks again (or finds it in that cache).
"""

from __future__ import annotations

import functools
import threading
from typing import Any, Callable, Hashable, TypeVar

T = TypeVar('T')

# How long a caller waits for someone else's lookup before doing its own. A
# lookup's own time limits end it long before this; this only stops one that
# hangs from holding everyone behind it.
WAIT_MOST = 90.0


class _Running:
    __slots__ = ('done', 'value', 'error', 'thread')

    def __init__(self) -> None:
        self.done = threading.Event()
        self.value: Any = None
        self.error: BaseException | None = None
        self.thread = threading.get_ident()


_lock = threading.Lock()
_running: dict[Hashable, _Running] = {}


def once(key: Hashable, look: Callable[[], T]) -> T:
    """*look*(), unless the same *key* is being looked up now: then that
    lookup's answer (or what it raised)."""

    with _lock:
        running = _running.get(key)
        # Asked again from inside the lookup itself: it cannot wait on itself.
        mine = running is None or running.thread == threading.get_ident()
        if running is None:
            running = _running[key] = _Running()
            leader = True
        else:
            leader = False
    if not leader:
        if mine or not running.done.wait(WAIT_MOST):
            return look()
        if running.error is not None:
            raise running.error
        return running.value
    try:
        running.value = look()
        return running.value
    except BaseException as exc:
        running.error = exc
        raise
    finally:
        with _lock:
            if _running.get(key) is running:
                del _running[key]
        running.done.set()


def shared(fn: Callable[..., T]) -> Callable[..., T]:
    """*fn* with calls made with the same arguments while one is running
    sharing its answer (see once). The arguments must be hashable."""

    name = f'{fn.__module__}.{fn.__qualname__}'

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> T:
        key = (name, args, tuple(sorted(kwargs.items())))
        return once(key, lambda: fn(*args, **kwargs))

    return wrapper
