"""The owner's limits for listening rooms: in the signed file like every
other control field (restated, diffed, restorable), set on their own page in
plain units within bounds, and shown with everything in force."""

from __future__ import annotations

import json

import pytest

from control import changes, describe, livefile
from control.conftest import START, Owner
from control.test_publish import confirm, propose


def test_limits_are_a_control_field_signed_and_restated_like_the_rest():
    assert livefile.CONTROL_FIELDS[-1] == 'limits' and 'limits' in livefile.STATE_FIELDS
    assert livefile.DEFAULT_LIMITS == {'edit_window': 60, 'idle_remind': 600, 'idle_end': 1800,
                                       'image_max': 1_500_000, 'file_max': 8_000_000}, 'as the app has them'
    state, gone = livefile.in_force({'limits': {'edit_window': 120, 'future_limit': 3}, 'pause': {'id': 'p'}}, START)
    assert state['limits'] == {'edit_window': 120, 'future_limit': 3} and not gone, 'a newer app’s limit is kept too'
    change = changes.notice(state, {'text_en': ['Hi']}, START)
    raw = livefile.render(9, change.state, int(START))
    data = json.loads(raw)
    assert data['limits'] == {'edit_window': 120, 'future_limit': 3}, 'another change restates the limits'
    assert list(data)[-2:] == ['limits', 'signed_at']
    assert livefile.limits_in_force(state) == {**livefile.DEFAULT_LIMITS, 'edit_window': 120}
    assert livefile.limits_in_force({'limits': {'edit_window': 0, 'image_max': 'big'}}) == livefile.DEFAULT_LIMITS


def test_the_form_takes_ready_made_and_typed_values_within_bounds():
    found = changes.limits({}, {'edit_window': ['300'], 'idle_end': ['custom'], 'idle_end_n': ['2.5'], 'idle_end_unit': ['h'],
                                'image_max': ['custom'], 'image_max_n': ['2,5'], 'image_max_unit': ['MB'],
                                'file_max': ['default'], 'idle_remind': ['default']})
    assert found.state == {'limits': {'edit_window': 300, 'idle_end': 9000, 'image_max': 2_500_000}}
    assert found.message == 'Limits: edit window 5 min, paused-music end 2 h 30 min, pictures 2.5 MB (owner)'
    # The built-in value, chosen or typed, is not written.
    same = changes.limits({'limits': {'edit_window': 300}}, {'edit_window': ['custom'], 'edit_window_n': ['1'],
                                                              'edit_window_unit': ['min']})
    assert 'limits' not in same.state and same.message == 'Limits back to the built-in ones (owner)'
    for form, why in (
        ({'edit_window': ['custom'], 'edit_window_n': ['2'], 'edit_window_unit': ['s']}, 'between 10 s and 1 h'),
        ({'file_max': ['custom'], 'file_max_n': ['80'], 'file_max_unit': ['MB']}, 'between 100 KB and 50 MB'),
        ({'image_max': ['custom'], 'image_max_n': ['lots'], 'image_max_unit': ['MB']}, 'as a number'),
        ({'image_max': ['custom'], 'image_max_n': ['nan'], 'image_max_unit': ['MB']}, 'as a number'),
        ({'image_max': ['custom'], 'image_max_n': ['2'], 'image_max_unit': ['GB']}, 'unit'),
        ({'edit_window': ['61']}, 'unknown choice'),
        ({'idle_remind': ['3600'], 'idle_end': ['900']}, 'has to end after the reminder'),
    ):
        with pytest.raises(changes.FormError) as caught:
            changes.limits({}, form)
        assert why in str(caught.value), (form, str(caught.value))
    with pytest.raises(changes.FormError):
        changes.limits({}, {})  # nothing would change
    with pytest.raises(changes.FormError):
        changes.limits_built_in({})


def test_what_changes_is_said_in_plain_units():
    changed, kept = describe.changes({'limits': {'edit_window': 120, 'image_max': 3_000_000}},
                                     {'limits': {'image_max': 3_000_000, 'file_max': 15_000_000}}, START)
    assert changed == ['Edit or unsend a chat message: 2 min → 1 min, as built in.',
                       'Largest document in a room: 8 MB → 15 MB.']
    assert kept == ['Largest picture in a room: 3 MB.']
    assert describe.limits_line({'idle_remind': 900}) == 'Paused-music reminder 15 min. Everything else as built in.'
    assert describe.limits_line(None).startswith('The built-in ones')


def test_the_limits_page_sets_them_with_a_fresh_code_and_the_overview_shows_them():
    t = Owner(control={'version': 3, 'limits': {'idle_end': 3600}})
    t.sign_in()
    page = t.client.get('/limits')
    assert page.status_code == 200 and 'aria-current="page"' in page.text and 'href="/limits"' in page.text
    html = page.text
    assert 'name="idle_end" value="3600" checked' in html, 'what is in force is chosen'
    assert 'name="edit_window" value="default" checked' in html and '1 min (built in)' in html
    assert 'Between 10 s and 1 h' in html and 'Review: all back to the built-in ones' in html
    pid = propose(t, '/limits', '/limits', edit_window='120', idle_remind='default', idle_end='3600',
                  image_max='custom', image_max_n='750', image_max_unit='KB', file_max='default')
    review = t.client.get(f'/confirm/{pid}').text
    assert 'Edit or unsend a chat message: 1 min → 2 min.' in review and 'Largest picture in a room: 1.5 MB → 750 KB.' in review
    assert 'End a room’s paused music: 1 h' in review, 'kept as it was'
    done = confirm(t, pid, t.next_code())
    assert done.status_code == 200 and 'Published' in done.text
    files, _ = t.publisher.published[-1]
    data = json.loads(files[livefile.PATH])
    assert data['limits'] == {'edit_window': 120, 'idle_end': 3600, 'image_max': 750_000}
    assert t.web.pushes[-1][2:] == ('control', 4), 'the hub has it at once'
    t.web.put('control', files[livefile.PATH], files[livefile.SIGNATURE_PATH].decode())
    t.sources.forget()
    overview = t.client.get('/').text
    assert 'Limits</b>' in overview and 'Edit window 2 min; paused-music end 1 h; pictures 750 KB.' in overview
    # And back to the built-in ones.
    pid = propose(t, '/limits/built-in', '/limits')
    assert 'Limits back to the built-in ones' in t.client.get(f'/confirm/{pid}').text


def test_a_limit_out_of_bounds_is_refused_on_the_page_and_nothing_is_signed():
    t = Owner()
    t.sign_in()
    form = t.client.get('/limits')
    bad = t.client.post('/limits', data={'csrf': t.csrf(form.text), 'edit_window': 'custom', 'edit_window_n': '9',
                                         'edit_window_unit': 'h'})
    assert bad.status_code == 400 and 'between 10 s and 1 h' in bad.text
    assert 'name="edit_window" value="custom" checked' in bad.text and 'value="9"' in bad.text, 'what was typed is kept'
    assert not t.publisher.published


def test_a_huge_typed_limit_is_refused_not_a_crash():
    for number, unit in (('1e308', 'MB'), ('9e307', 'h'), ('1e400', 'KB'), ('-1e308', 's'), ('inf', 'MB'), ('nan', 'h')):
        with pytest.raises(changes.FormError):
            changes.limits({}, {'image_max' if unit in ('MB', 'KB') else 'idle_end': ['custom'],
                                ('image_max_n' if unit in ('MB', 'KB') else 'idle_end_n'): [number],
                                ('image_max_unit' if unit in ('MB', 'KB') else 'idle_end_unit'): [unit]})
    t = Owner()
    t.sign_in()
    form = t.client.get('/limits')
    bad = t.client.post('/limits', data={'csrf': t.csrf(form.text), 'image_max': 'custom', 'image_max_n': '1e308',
                                         'image_max_unit': 'MB'})
    assert bad.status_code == 400 and 'between 100 KB and 10 MB' in bad.text
    assert describe.limit_value('image_max', 10 ** 400) == str(10 ** 400)[:40], 'a huge value from a file is shown, not a crash'
