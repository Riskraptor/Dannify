"""Starting the backend inside the Android app, and what the app asks of it.

The app (android/app/.../Backend.kt) calls ``start`` once, on a thread of its
own, with the folders Android gave it. Everything else the backend reads at
import time (where its data is, where the music goes) comes from the
environment, so it is set here first, before anything of the backend's is
imported.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import warnings
from typing import Any, Optional

_lock = threading.Lock()
_started: dict[str, Any] = {}


def _environment(config: dict[str, Any]) -> None:
    """The folders and the locale the app passes, as the backend reads them."""

    plain = {
        # Settings, keys, caches: the app's private storage.
        'DANNIFY_DATA_DIR': config.get('data_dir'),
        # Saved music: the app's own folder on the phone's storage.
        'DOWNLOAD_DIR': config.get('music_dir'),
        # The packed interface, unpacked by the app on each new version.
        'DANNIFY_BUNDLE_DIR': config.get('bundle_dir'),
        # Where Android put the programs the app carries (lib<name>.so).
        'DANNIFY_NATIVE_DIR': config.get('native_dir'),
        # Python's own temporary files: Android has no /tmp.
        'TMPDIR': config.get('cache_dir'),
        # Special days and the week's first day follow where the phone is.
        'TZ': config.get('time_zone'),
        'LANG': config.get('locale'),
    }
    for key, value in plain.items():
        if value:
            os.environ[key] = str(value)
    for key in ('data_dir', 'music_dir', 'cache_dir'):
        if config.get(key):
            os.makedirs(str(config[key]), exist_ok=True)


# Seconds after which a start that has not answered yet is looked into.
SLOW_AFTER = 15


def threads_now() -> str:
    """Every Python thread's stack as it is now (faulthandler's format: file,
    line and function only), for the log."""

    import faulthandler  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    try:
        with tempfile.TemporaryFile('w+', encoding='utf-8') as out:
            faulthandler.dump_traceback(file=out, all_threads=True)
            out.seek(0)
            return out.read()[:12000]
    except Exception as error:  # noqa: BLE001
        return f'(not read: {error})'


def trim() -> None:
    """Android is short of memory: let go of what can be had again."""

    from ... import explorer, lean  # noqa: PLC0415

    explorer.clear_cache()
    lean.give_back()


def start(config_json: str) -> str:
    """Start the backend once; return where the interface is, as JSON:
    ``{ok, port, token, url}``. A second call returns the first answer."""

    with _lock:
        if _started:
            return json.dumps(_started)
        config = json.loads(config_json or '{}')
        _environment(config)
        if config.get('low_ram'):
            os.environ['DANNIFY_LOW_RAM'] = '1'
        # Deprecations in the libraries are for their maintainers: a desktop
        # build never shows them, and Python on Android wrote each one into
        # the log (websockets' legacy server, as uvicorn uses it).
        warnings.filterwarnings('ignore', category=DeprecationWarning)
        warnings.filterwarnings('ignore', category=PendingDeprecationWarning)

        # Only now: these read the folders above as they are imported.
        from loguru import logger  # noqa: PLC0415

        from .. import core  # noqa: PLC0415

        port = core.pick_port()
        token = secrets.token_urlsafe(32)
        server = core.start_server(port, token)
        ok = core.wait_until_up(port, token, server, timeout=SLOW_AFTER)
        if not ok:
            # Slow to answer: where every thread is now goes to the log, once,
            # so a start that hangs says why (file and line only, nothing else).
            logger.warning('the backend is slow to come up on the phone; its threads:\n{}', threads_now())
            ok = core.wait_until_up(port, token, server, timeout=90 - SLOW_AFTER)
        if not ok:
            logger.error('the backend did not come up on the phone')
        _started.update({
            'ok': ok,
            'port': port,
            'token': token,
            'url': f'http://127.0.0.1:{port}/?shell=android&k={token}',
        })
        return json.dumps(_started)


def owner_state() -> str:
    """The owner's pause and the parts switched off (control.status), as the
    app's notification and widgets need them: JSON, ``{pause, off}`` with
    ``off`` as ``{name: {text}}``. Asked only once the backend is up."""

    from ... import control  # noqa: PLC0415

    status = control.status()
    return json.dumps({'pause': status.get('pause'), 'off': status.get('off') or {}}, sort_keys=True)


def watch_owner(listener: Any) -> None:
    """Have *listener* (the app's OwnerHold) told the owner's state whenever
    it may have changed: a new signed file, or a look that ended (a pause's
    end time, the lease). Told only when it did change, through its
    ``changed(json)``; at once with the state there is now."""

    from loguru import logger  # noqa: PLC0415

    from ... import live  # noqa: PLC0415

    last: list[Optional[str]] = [None]
    lock = threading.Lock()

    def look(*_: Any) -> None:
        try:
            now = owner_state()
        except Exception:  # noqa: BLE001
            logger.opt(exception=True).debug('owner state not read for the app')
            return
        with lock:
            if now == last[0]:
                return
            last[0] = now
        listener.changed(now)

    live.on_change(look)
    live.on_tick(look)
    look()


def watch_devices(listener: Any) -> None:
    """Have *listener* (the app's DeviceLink) handed every device-control
    message the window is told (``{type: 'device', ...}``, devices.py), as
    JSON through its ``message(json)``, from the line's thread. The app puts
    it into the page at once: a page out of sight still runs what it is
    handed, when its own connection to the backend is held back. The page
    drops a message it already had (by its id)."""

    from loguru import logger  # noqa: PLC0415

    from ... import devices  # noqa: PLC0415

    def tell(message: dict[str, Any]) -> None:
        if not isinstance(message, dict) or message.get('type') != 'device':
            return
        try:
            listener.message(json.dumps(message, separators=(',', ':'), ensure_ascii=False))
        except Exception:  # noqa: BLE001
            logger.opt(exception=True).debug('a device message not handed to the app')

    devices.also_tell(tell)


def sign_in(cookies_json: str) -> str:
    """The cookies the app's sign-in screen read from Google's page, kept as
    the desktop keeps them (account.sign_in). JSON in, JSON out."""

    from loguru import logger  # noqa: PLC0415

    from ... import account  # noqa: PLC0415

    try:
        cookies = json.loads(cookies_json or '{}')
        result = account.sign_in(cookies if isinstance(cookies, dict) else {})
    except Exception as exc:  # noqa: BLE001
        logger.opt(exception=True).info('sign-in rejected')
        result = {'signed_in': False, 'error': str(exc)}
    return json.dumps(result, default=str)
