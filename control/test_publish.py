"""Publishing: the right file, the next version, everything still in force
restated, signed as copies check it; shown first, sent only with a new
code; and git doing it, against a repository on this machine (no push
anywhere else)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys

import pytest

from control import changes, describe, livefile
from control.conftest import CONTROL_PUBLIC, REPO, START, Owner, settings, sign_control, sign_main
from control.publisher import Changed, GitPublisher, PublishError


def verify_as_copies_do(raw: bytes, signature: str) -> dict:
    data = json.loads(raw)
    assert livefile.verify(CONTROL_PUBLIC, 'live-control', raw, data['version'], signature)
    message = livefile.statement('live-control', str(data['version']), hashlib.sha256(raw).hexdigest())
    assert message == b'dannify-release-v1\nlive-control\n' + str(data['version']).encode() + b'\n' + hashlib.sha256(raw).hexdigest().encode()
    return data


def propose(t: Owner, path: str, page: str, **fields: str) -> str:
    """Fill a form, and the id of the change waiting to be confirmed."""

    form = t.client.get(page)
    done = t.client.post(path, data={'csrf': t.csrf(form.text), **fields})
    assert done.status_code == 303, done.text
    found = re.fullmatch(r'/confirm/([A-Za-z0-9_-]+)', done.headers['location'])
    assert found
    return found.group(1)


def confirm(t: Owner, pid: str, code: str):
    """Type the code on the review page; a publish ends on its own page."""

    page = t.client.get(f'/confirm/{pid}')
    done = t.client.post(f'/confirm/{pid}', data={'csrf': t.csrf(page.text), 'code': code})
    if done.status_code == 303 and done.headers['location'].startswith('/published/'):
        return t.client.get(done.headers['location'])
    return done


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------


def test_a_change_restates_what_is_in_force_with_the_next_version():
    now = START
    main_raw, main_sig = sign_main({'version': 3, 'pause': {'id': 'old'}, 'clients': {'x': 1}})
    ctl_raw, ctl_sig = sign_control({
        'version': 5, 'off': {'downloads': {'text': {'en': 'Back soon'}}, 'future_part': {}},
        'notice': {'id': 'n1', 'text': {'en': 'Over'}, 'until': int(now - 10)},
        'lease': {'days': 30, 'fresh': True}, 'signed_at': int(now - 100),
    })
    main = livefile.read_main(main_raw, main_sig)
    ctl = livefile.read_control(ctl_raw, ctl_sig, main)
    assert main.believed and ctl.believed
    fields, decided = livefile.effective(main, ctl)
    assert decided == 'control' and 'pause' not in fields, 'the newer file says the control fields'
    state, gone = livefile.in_force(fields, now)
    assert 'notice' not in state and gone == ['The notice, whose time is up']
    change = changes.pause(state, {'text_en': ['Back soon'], 'hours': ['2'], 'platforms': ['android']}, now)
    assert change.message == 'Pause all copies: Back soon (owner)'
    version = livefile.next_version(main, ctl)
    raw = livefile.render(version, change.state, int(now))
    data = verify_as_copies_do(raw, livefile.sign(livefile_secret(), raw, version))
    assert data['version'] == 6 and data['signed_at'] == int(now)
    assert data['off'] == {'downloads': {'text': {'en': 'Back soon'}}, 'future_part': {}}, 'kept, unknown part too'
    assert data['lease'] == {'days': 30, 'fresh': True}
    assert data['pause']['text'] == {'en': 'Back soon'} and data['pause']['platforms'] == ['android']
    assert data['pause']['until'] == int(now + 7200)
    assert list(data) == ['version', 'pause', 'off', 'lease', 'signed_at']
    assert set(data) <= set(livefile.CONTROL_FIELDS) | {'version'}, 'only what a control file may say'
    assert raw.endswith(b'}\n') and raw.startswith(b'{\n  "version": 6')


def livefile_secret() -> bytes:
    from control.conftest import CONTROL_SEED

    return CONTROL_SEED


def test_when_the_release_file_is_newer_its_control_fields_are_restated():
    main_raw, main_sig = sign_main({'version': 8, 'required': {'version': '4.16.0'}, 'updates': {'repo': 'a/b'}})
    ctl_raw, ctl_sig = sign_control({'version': 5, 'off': {'downloads': {}}})
    main = livefile.read_main(main_raw, main_sig)
    ctl = livefile.read_control(ctl_raw, ctl_sig, main)
    fields, decided = livefile.effective(main, ctl)
    assert decided == 'main' and fields == {'required': {'version': '4.16.0'}}
    state, _ = livefile.in_force(fields, START)
    change = changes.resign(state)
    raw = livefile.render(livefile.next_version(main, ctl), change.state, int(START))
    data = json.loads(raw)
    assert data == {'version': 9, 'required': {'version': '4.16.0'}, 'signed_at': int(START)}


def test_a_file_signed_by_another_key_or_changed_is_not_believed():
    raw, sig = sign_control({'version': 4, 'pause': {'id': 'x'}})
    main = livefile.read_main(*sign_main({'version': 1}))
    assert livefile.read_control(raw, sig, main).believed
    assert not livefile.read_control(raw.replace(b'"x"', b'"y"'), sig, main).believed
    assert not livefile.read_control(raw, sig, livefile.read_main(*sign_main({'version': 1, 'control_keys': []}))).believed
    assert not livefile.read(raw, sig, control=False, keys=(CONTROL_PUBLIC,)).believed, 'a control file is not a release file'


def test_the_forms_check_what_they_are_given():
    state: dict = {}
    with pytest.raises(changes.FormError):
        changes.pause(state, {'hours': ['soon']}, START)
    with pytest.raises(changes.FormError):
        changes.pause(state, {'platforms': ['beos']}, START)
    with pytest.raises(changes.FormError):
        changes.pause(state, {'from': ['four']}, START)
    with pytest.raises(changes.FormError):
        changes.pause(state, {'text_en': ['x' * 501]}, START)
    with pytest.raises(changes.FormError):
        changes.switch_off(state, {'part': ['everything']}, START)
    with pytest.raises(changes.FormError):
        changes.notice(state, {'text_sw': ['Habari']}, START)
    with pytest.raises(changes.FormError):
        changes.resume(state)
    paused = changes.pause(state, {'text_en': ['a‮b\x00c'], 'platforms': list(livefile.PLATFORMS)}, START).state
    assert paused['pause']['text'] == {'en': 'abc'} and 'platforms' not in paused['pause'], 'all platforms is everyone'
    warned = changes.require(state, {'version': ['9.9.9']}, [{'tag_name': 'v4.16.0'}])
    assert warned.warnings and 'no release 9.9.9' in warned.warnings[0]
    assert not changes.require(state, {'version': ['v4.16.0']}, [{'tag_name': 'v4.16.0'}]).warnings
    lease = changes.lease(state, {'days': ['30'], 'fresh': ['1']})
    assert lease.state['lease'] == {'days': 30, 'fresh': True} and 'Sign again now' in lease.warnings[0]
    assert changes.lease(state, {'days': ['0'], 'fresh': ['1']}).state['lease'] == {'days': 0}


# ---------------------------------------------------------------------------
# Through the site
# ---------------------------------------------------------------------------


def test_pausing_from_the_site_shows_the_change_then_publishes_it_with_a_new_code():
    t = Owner(main={'version': 3, 'required': {'version': '4.15.0'}},
              control={'version': 7, 'off': {'lyrics_publish': {}}, 'signed_at': int(START - 3600)})
    t.sign_in()
    pid = propose(t, '/pause', '/pause', text_en='Back soon', hours='6')
    page = t.client.get(f'/confirm/{pid}')
    assert page.status_code == 200
    text = page.text
    assert 'Every app is paused, showing “Back soon”' in text
    assert 'Publishing lyrics switched off' in text, 'what stays is shown too'
    assert '&quot;version&quot;: 8' in text and 'Pause all copies: Back soon (owner)' in text
    assert not t.publisher.published, 'nothing goes out before the code'

    # The code used to sign in is spent.
    again = confirm(t, pid, t.code())
    assert again.status_code == 401 and not t.publisher.published

    done = confirm(t, pid, t.next_code())
    assert done.status_code == 200 and 'Published' in done.text, done.text
    [(files, message)] = t.publisher.published
    assert message.splitlines()[0] == 'Pause all copies: Back soon (owner)'
    assert set(files) == {'config/live.json', 'config/live.json.dsig'}
    data = verify_as_copies_do(files['config/live.json'], files['config/live.json.dsig'].decode())
    assert data['version'] == 8
    assert data['off'] == {'lyrics_publish': {}}, 'restated'
    assert 'required' not in data, 'the older release file does not decide'
    assert data['pause']['text'] == {'en': 'Back soon'} and data['pause']['until'] == data['signed_at'] + 6 * 3600
    assert data['signed_at'] == int(t.clock() - 30)
    # The confirmation cannot be used twice.
    assert t.client.get(f'/confirm/{pid}').status_code == 404

    # The overview now shows it, though GitHub's cache still has version 7.
    overview = t.client.get('/')
    assert 'Every app is paused' in overview.text and 'version <b>9</b>' in overview.text

    # And the next change restates the pause, at version 9.
    pid = propose(t, '/parts/off', '/parts', part='downloads', text_en='Downloads are resting')
    assert confirm(t, pid, t.next_code()).status_code == 200
    data = json.loads(t.publisher.published[-1][0]['config/live.json'])
    assert data['version'] == 9 and data['pause']['id'] and set(data['off']) == {'lyrics_publish', 'downloads'}


def test_nothing_is_published_when_the_repository_moved_on_meanwhile():
    t = Owner(control={'version': 5, 'notice': {'id': 'a', 'text': {'en': 'Hi'}}})
    t.sign_in()
    pid = propose(t, '/notice/clear', '/notice')
    # Meanwhile, something else published version 6.
    t.publisher.remote.control_raw, t.publisher.remote.control_sig = sign_control({'version': 6, 'pause': {'id': 'p'}})
    moved = confirm(t, pid, t.next_code())
    assert moved.status_code == 409 and not t.publisher.published
    # The site now knows version 6, whatever GitHub's cache says.
    overview = t.client.get('/')
    assert 'Every app is paused' in overview.text
    pid = propose(t, '/resume', '/pause')
    assert confirm(t, pid, t.next_code()).status_code == 200
    data = json.loads(t.publisher.published[-1][0]['config/live.json'])
    assert data['version'] == 7 and 'pause' not in data


def test_three_wrong_codes_at_publishing_sign_the_owner_out():
    t = Owner()
    t.sign_in()
    pid = propose(t, '/notice', '/notice', text_en='Hello everyone')
    for _ in range(2):
        assert confirm(t, pid, '000000').status_code == 401
    out = confirm(t, pid, '000000')
    assert 'Signed out after three wrong codes' in out.text
    assert t.client.get('/').headers['location'] == '/signin' and not t.publisher.published


def test_a_change_that_changes_nothing_is_said_so():
    t = Owner()
    t.sign_in()
    page = t.client.get('/pause')
    done = t.client.post('/resume', data={'csrf': t.csrf(page.text)})
    assert done.status_code == 400 and 'Nothing is paused' in done.text


def test_signing_again_keeps_the_state_and_takes_the_next_version():
    t = Owner(main={'version': 12}, control={'version': 4, 'lease': {'days': 10, 'fresh': True}})
    t.sign_in()
    page = t.client.get('/')
    done = t.client.post('/resign', data={'csrf': t.csrf(page.text)})
    pid = done.headers['location'].rsplit('/', 1)[1]
    assert confirm(t, pid, t.next_code()).status_code == 200
    data = json.loads(t.publisher.published[-1][0]['config/live.json'])
    assert data == {'version': 13, 'signed_at': data['signed_at']}, 'the release file (12) was the newer: its say is restated'


def test_the_overview_shows_releases_rooms_and_changes():
    t = Owner(control={'version': 2, 'off': {'rooms': {}}})
    t.sign_in()
    page = t.client.get('/').text
    assert 'v4.16.0' in page and 'Windows<b>120</b>' in page and 'Android<b>80</b>' in page
    assert 'People in rooms' in page and '>5<' in page
    assert 'Listening together switched off' in page
    stats = [h for url, h in t.web.calls if url.endswith('/stats')]
    assert stats and stats[0]['Authorization'].startswith('Bearer test-stats-token-')


def test_describing_a_change_in_plain_words():
    old = {'pause': {'id': 'p', 'text': {'en': 'Fixing'}}, 'off': {'downloads': {}}}
    new = {'off': {'downloads': {}, 'share': {'text': {'en': 'Soon'}}}}
    changed, kept = describe.changes(old, new, START)
    assert changed == ['Every app runs again: the pause ends.', 'Sharing switched off, saying “Soon”.']
    assert kept == ['Downloads switched off.']


# ---------------------------------------------------------------------------
# git, against a repository on this machine
# ---------------------------------------------------------------------------


def git(*args: str, cwd: str) -> str:
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True, check=True, text=True,
                          env={**os.environ, 'GIT_CONFIG_NOSYSTEM': '1'}).stdout


@pytest.fixture()
def bare(tmp_path):
    """A repository like the public one: main with the release file, and
    (until the first publish) no control branch."""

    remote = tmp_path / 'remote.git'
    git('init', '-q', '--bare', str(remote), cwd=str(tmp_path))
    git('config', 'uploadpack.allowFilter', 'true', cwd=str(remote))
    git('config', 'uploadpack.allowAnySHA1InWant', 'true', cwd=str(remote))
    seed = tmp_path / 'seed'
    seed.mkdir()
    (seed / 'config').mkdir()
    raw, sig = sign_main({'version': 4})
    (seed / 'config' / 'live.json').write_bytes(raw)
    (seed / 'config' / 'live.json.dsig').write_text(sig)
    (seed / 'README.md').write_text('public\n')
    git('init', '-q', cwd=str(seed))
    git('add', '.', cwd=str(seed))
    git('-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-q', '-m', 'main', cwd=str(seed))
    git('push', '-q', str(remote), 'HEAD:refs/heads/main', cwd=str(seed))
    return remote


def test_git_makes_the_control_branch_with_only_the_two_files_then_adds_to_it(bare, tmp_path):
    publisher = GitPublisher(settings(), remote_url=bare.as_uri())
    try:
        seen = []

        def build(version: int):
            def make(remote):
                seen.append(remote)
                raw, sig = sign_control({'version': version})
                return {'config/live.json': raw, 'config/live.json.dsig': sig.encode()}, f'Version {version} (owner)\n\nBody.'
            return make

        first = publisher.publish(build(5))
        assert json.loads(seen[0].main_raw)['version'] == 4 and not seen[0].control_exists
        files = git('ls-tree', '-r', '--name-only', 'refs/heads/control', cwd=str(bare)).split()
        assert files == ['config/live.json', 'config/live.json.dsig'], 'nothing else on the branch'
        assert git('rev-list', '--count', 'refs/heads/control', cwd=str(bare)).strip() == '1'
        log = git('log', '-1', '--format=%an <%ae>%n%s', 'refs/heads/control', cwd=str(bare)).splitlines()
        assert log == ['Riskraptor <262344856+Riskraptor@users.noreply.github.com>', 'Version 5 (owner)']
        assert git('rev-parse', 'refs/heads/control', cwd=str(bare)).strip() == first

        second = publisher.publish(build(6))
        assert seen[1].control_exists and json.loads(seen[1].control_raw)['version'] == 5
        assert git('rev-parse', 'refs/heads/control~1', cwd=str(bare)).strip() == first
        assert git('rev-parse', 'refs/heads/control', cwd=str(bare)).strip() == second
        assert git('show', 'refs/heads/main:README.md', cwd=str(bare)) == 'public\n', 'main untouched'

        history = publisher.history()
        assert [h['subject'] for h in history] == ['Version 6 (owner)', 'Version 5 (owner)']

        def moved(remote):
            raise Changed(remote)

        with pytest.raises(Changed):
            publisher.publish(moved)
        assert git('rev-parse', 'refs/heads/control', cwd=str(bare)).strip() == second, 'nothing pushed'

        with pytest.raises(PublishError):
            publisher.publish(lambda remote: ({'README.md': b'x'}, 'no'))
    finally:
        publisher.close()


def test_the_deploy_key_is_kept_where_only_this_process_reads_it():
    publisher = GitPublisher(settings(), remote_url='file:///nowhere')
    try:
        with open(publisher.key_path, encoding='ascii') as handle:
            assert handle.read().startswith('-----BEGIN OPENSSH PRIVATE KEY-----')
        if sys.platform != 'win32':
            assert os.stat(publisher.key_path).st_mode & 0o777 == 0o600
            assert os.stat(os.path.dirname(publisher.key_path)).st_mode & 0o777 == 0o700
        command = publisher.ssh_command
        assert '-o IdentitiesOnly=yes' in command and '-o StrictHostKeyChecking=accept-new' in command
        assert publisher.key_path in command.replace("'", '')
        env = publisher.env()
        assert env['GIT_SSH_COMMAND'] == command and env['GIT_TERMINAL_PROMPT'] == '0'
        joined = ' '.join(env.values())
        assert 'PRIVATE KEY' not in joined and settings().rooms_stats_token not in joined
        with open(publisher.known_hosts, encoding='ascii') as handle:
            assert handle.read().startswith('github.com ssh-ed25519 ')
        assert publisher.remote == 'file:///nowhere'
        assert GitPublisher(settings(), git='git').remote == f'git@github.com:{REPO}.git'
    finally:
        publisher.close()
    assert not os.path.exists(publisher.key_path), 'removed at the end'
