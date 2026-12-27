"""What hears a Windows notification being pressed: the COM objects, called the
way Windows calls them."""

import ctypes
import os

import pytest

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows only')


def _load():
    from importlib import util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / 'dannify' / 'shell' / 'windows' / 'toast_activator.py'
    spec = util.spec_from_file_location('toast_activator_test', path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make(heard):
    ta = _load()
    return ta, ta.Activator(lambda args, inputs: heard.append((args, inputs)))


def test_windows_asks_the_factory_for_the_callback_and_gets_it():
    ta, made = _make([])
    out = ctypes.c_void_p()
    this = ctypes.addressof(made.factory)
    assert made.factory.table.contents.create(this, None, ta._guid(ta._CALLBACK_IID), ctypes.byref(out)) == 0
    assert out.value == ctypes.addressof(made.callback)


def test_what_it_does_not_answer_for_it_says_so():
    ta, made = _make([])
    out = ctypes.c_void_p()
    this = ctypes.addressof(made.factory)
    other = ta._guid('{11111111-2222-3333-4444-555555555555}')
    # A failed HRESULT comes back to Python as an OSError with its code.
    with pytest.raises(OSError) as no:
        made.factory.table.contents.create(this, None, other, ctypes.byref(out))
    assert no.value.winerror == ta._E_NOINTERFACE
    with pytest.raises(OSError) as no:
        made.factory.table.contents.query(this, other, ctypes.byref(out))
    assert no.value.winerror == ta._E_NOINTERFACE
    assert made.factory.table.contents.query(this, ta._guid(ta._FACTORY_IID), ctypes.byref(out)) == 0
    with pytest.raises(OSError) as no:
        made.factory.table.contents.create(this, this, ta._guid(ta._UNKNOWN_IID), ctypes.byref(out))
    assert no.value.winerror == ta._CLASS_E_NOAGGREGATION


def test_a_press_brings_its_arguments_and_what_was_typed():
    heard = []
    ta, made = _make(heard)
    typed = (ta._Input * 2)(ta._Input('reply', 'on my way'), ta._Input('other', None))
    this = ctypes.addressof(made.callback)
    assert made.callback.table.contents.activate(this, 'Dannify.Player', 'do=reply&room=AB', typed, 2) == 0
    assert heard == [('do=reply&room=AB', {'reply': 'on my way', 'other': ''})]


def test_a_failure_while_handling_a_press_never_reaches_windows():
    ta = _load()

    def boom(_args, _inputs):
        raise RuntimeError('no')

    made = ta.Activator(boom)
    this = ctypes.addressof(made.callback)
    assert made.callback.table.contents.activate(this, 'x', '', None, 0) == 0
