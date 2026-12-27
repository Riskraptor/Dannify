"""What hears a Windows notification being pressed.

The toast's own Activated event was not enough: pressed in the notification
centre it never came (seen on Windows 11, 2026-11-05), so pressing one did
nothing at all. What Windows promises to call is a COM class named on the Start
menu shortcut (ToastActivatorCLSID), registered for this user and told to the
system by this process while it runs. If Dannify is not running, Windows starts it.

Plain ctypes: the two small COM objects are laid out by hand, so nothing is
added to what ships. Both live as long as the process, so their reference counts
need no keeping. What was pressed reaches *on_activate* as (arguments, {box:
words}), on a thread of COM's.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import winreg
from ctypes import HRESULT, POINTER, WINFUNCTYPE, Structure, byref, c_int, c_ubyte, c_ulong, c_ushort, c_void_p, c_wchar_p
from typing import Any, Callable, Optional

from loguru import logger

CLSID = '{7C3A4F1E-9B52-4D6A-8E21-5D0F6A2B9C14}'
_CALLBACK_IID = '{53E31837-6600-4A81-9395-75CFFE746F94}'
_UNKNOWN_IID = '{00000000-0000-0000-C000-000000000046}'
_FACTORY_IID = '{00000001-0000-0000-C000-000000000046}'

_S_OK = 0
_E_NOINTERFACE = 0x80004002 - (1 << 32)
_E_POINTER = 0x80004003 - (1 << 32)
_CLASS_E_NOAGGREGATION = 0x80040110 - (1 << 32)
_COINIT_MULTITHREADED = 0x0
_CLSCTX_LOCAL_SERVER = 0x4
_REGCLS_MULTIPLEUSE = 0x1


class _Guid(Structure):
    _fields_ = [('a', c_ulong), ('b', c_ushort), ('c', c_ushort), ('d', c_ubyte * 8)]


class _Input(Structure):
    """NOTIFICATION_USER_INPUT_DATA: a box's id and what was typed in it."""

    _fields_ = [('key', c_wchar_p), ('value', c_wchar_p)]


_QueryInterface = WINFUNCTYPE(HRESULT, c_void_p, POINTER(_Guid), POINTER(c_void_p))
_Count = WINFUNCTYPE(c_ulong, c_void_p)
_CreateInstance = WINFUNCTYPE(HRESULT, c_void_p, c_void_p, POINTER(_Guid), POINTER(c_void_p))
_LockServer = WINFUNCTYPE(HRESULT, c_void_p, c_int)
_Activate = WINFUNCTYPE(HRESULT, c_void_p, c_wchar_p, c_wchar_p, POINTER(_Input), c_ulong)


class _FactoryTable(Structure):
    _fields_ = [('query', _QueryInterface), ('add', _Count), ('release', _Count), ('create', _CreateInstance), ('lock', _LockServer)]


class _CallbackTable(Structure):
    _fields_ = [('query', _QueryInterface), ('add', _Count), ('release', _Count), ('activate', _Activate)]


class _Factory(Structure):
    _fields_ = [('table', POINTER(_FactoryTable))]


class _Callback(Structure):
    _fields_ = [('table', POINTER(_CallbackTable))]


def _guid(text: str) -> _Guid:
    out = _Guid()
    if ctypes.oledll.ole32.CLSIDFromString(c_wchar_p(text), byref(out)) != _S_OK:
        raise ValueError(text)
    return out


def _same(a: _Guid, b: _Guid) -> bool:
    return bytes(a) == bytes(b)


def read_inputs(data: Any, count: int) -> dict[str, str]:
    """{box: words} from what Windows hands over."""

    return {str(data[i].key): str(data[i].value or '') for i in range(int(count)) if data[i].key}


class Activator:
    """The two COM objects, for one *on_activate*."""

    def __init__(self, on_activate: Callable[[str, dict[str, str]], None]) -> None:
        self._on_activate = on_activate
        unknown, factory, callback = _guid(_UNKNOWN_IID), _guid(_FACTORY_IID), _guid(_CALLBACK_IID)

        def query(allowed: tuple[_Guid, ...]) -> Any:
            def run(this: Any, iid: Any, out: Any) -> int:
                if not out:
                    return _E_POINTER
                out[0] = None
                if not any(_same(iid.contents, want) for want in allowed):
                    return _E_NOINTERFACE
                out[0] = this
                return _S_OK

            return _QueryInterface(run)

        one = _Count(lambda _this: 1)

        def activate(_this: Any, _app: Any, args: Any, data: Any, count: int) -> int:
            try:
                self._on_activate(str(args or ''), read_inputs(data, count))
            except Exception:
                logger.opt(exception=True).info('a notification pressed could not be handled')
            return _S_OK

        self._callback_table = _CallbackTable(query((unknown, callback)), one, one, _Activate(activate))
        self.callback = _Callback(ctypes.pointer(self._callback_table))

        def create(_this: Any, outer: Any, iid: Any, out: Any) -> int:
            if outer:
                return _CLASS_E_NOAGGREGATION
            if not out:
                return _E_POINTER
            out[0] = None
            if not (_same(iid.contents, unknown) or _same(iid.contents, callback)):
                return _E_NOINTERFACE
            out[0] = ctypes.addressof(self.callback)
            return _S_OK

        self._factory_table = _FactoryTable(
            query((unknown, factory)), one, one, _CreateInstance(create), _LockServer(lambda _this, _lock: _S_OK)
        )
        self.factory = _Factory(ctypes.pointer(self._factory_table))


# Kept for the life of the process: COM holds pointers into them.
_running: Optional[Activator] = None


def _serve(activator: Activator, ready: threading.Event, stop: threading.Event) -> None:
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
    cookie = c_ulong()
    result = ole32.CoRegisterClassObject(
        byref(_guid(CLSID)), byref(activator.factory), _CLSCTX_LOCAL_SERVER, _REGCLS_MULTIPLEUSE, byref(cookie)
    )
    if result != _S_OK:
        logger.info('notifications: could not listen for a press ({:#x})', result & 0xFFFFFFFF)
    ready.set()
    stop.wait()
    if result == _S_OK:
        ole32.CoRevokeClassObject(cookie)


def start(on_activate: Callable[[str, dict[str, str]], None]) -> threading.Event:
    """Tell Windows this process answers for notifications; set the event it
    returns to stop."""

    global _running
    _running = Activator(on_activate)
    ready, stop = threading.Event(), threading.Event()
    threading.Thread(target=_serve, args=(_running, ready, stop), name='toast-activator', daemon=True).start()
    ready.wait(5)
    return stop


def register(launcher: str) -> None:
    """For this user: how Windows starts Dannify for a notification pressed while
    it is closed. Written every start, so an update or a moved install stays right."""

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf'Software\Classes\CLSID\{CLSID}') as key:
        winreg.SetValueEx(key, '', 0, winreg.REG_SZ, 'Dannify notifications')
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf'Software\Classes\CLSID\{CLSID}\LocalServer32') as key:
        winreg.SetValueEx(key, '', 0, winreg.REG_SZ, f'"{launcher}" --toast-activated')


# --- The shortcut that says which class answers ------------------------------------------

_SHELL_LINK = '{00021401-0000-0000-C000-000000000046}'
_PERSIST_FILE = '{0000010B-0000-0000-C000-000000000046}'
_PROPERTY_STORE = '{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}'
_APP_MODEL_FORMAT = '{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}'
_ID_PROPERTY = 5
_ACTIVATOR_PROPERTY = 26
_VT_LPWSTR = 31
_VT_CLSID = 72
_STGM_READWRITE = 2


class _PropertyKey(Structure):
    _fields_ = [('format', _Guid), ('id', c_ulong)]


class _PropVariant(Structure):
    _fields_ = [('vt', c_ushort), ('r1', c_ushort), ('r2', c_ushort), ('r3', c_ushort), ('value', c_void_p), ('pad', c_void_p)]


def _method(obj: Any, index: int, *types: Any) -> Any:
    table = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    return WINFUNCTYPE(HRESULT, c_void_p, *types)(table[index])


def mark_shortcut(path: str, app_id: str = '') -> None:
    """Write on a shortcut which class answers for its notifications (and, with
    *app_id*, whose they are): Windows reads it from there. Left alone when it says
    so already. Raises if it cannot."""

    ole32 = ctypes.oledll.ole32
    ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
    link, files, store = c_void_p(), c_void_p(), c_void_p()
    ole32.CoCreateInstance(byref(_guid(_SHELL_LINK)), None, 1, byref(_guid('{000214F9-0000-0000-C000-000000000046}')), byref(link))
    query = lambda obj, iid, out: _method(obj, 0, POINTER(_Guid), POINTER(c_void_p))(obj, byref(_guid(iid)), byref(out))  # noqa: E731
    query(link, _PERSIST_FILE, files)
    _method(files, 5, c_wchar_p, c_ulong)(files, path, _STGM_READWRITE)
    query(link, _PROPERTY_STORE, store)
    clsid = _guid(CLSID)
    key = _PropertyKey(_guid(_APP_MODEL_FORMAT), _ACTIVATOR_PROPERTY)
    held = _PropVariant()
    _method(store, 5, POINTER(_PropertyKey), POINTER(_PropVariant))(store, key, held)
    says_so = held.vt == _VT_CLSID and held.value and ctypes.string_at(held.value, ctypes.sizeof(_Guid)) == bytes(clsid)
    ole32.PropVariantClear(byref(held))
    if says_so and not app_id:
        for obj in (store, files, link):
            _method(obj, 2)(obj)
        return
    set_value = _method(store, 6, POINTER(_PropertyKey), POINTER(_PropVariant))
    set_value(store, key, _PropVariant(_VT_CLSID, 0, 0, 0, ctypes.addressof(clsid), None))
    if app_id:
        words = ctypes.create_unicode_buffer(app_id)
        set_value(store, _PropertyKey(_guid(_APP_MODEL_FORMAT), _ID_PROPERTY), _PropVariant(_VT_LPWSTR, 0, 0, 0, ctypes.addressof(words), None))
    _method(store, 7)(store)
    _method(files, 6, c_wchar_p, c_int)(files, path, 1)
    for obj in (store, files, link):
        _method(obj, 2)(obj)
