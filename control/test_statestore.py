"""The owner's state kept between restarts: sealed with AES-GCM under
STATE_KEY, saved only on top of what was read, and never taken back to an
older revision; in memory and through git against a repository on this
machine. And the settings that go with it."""

from __future__ import annotations

import base64
import json
import os
import subprocess

import pytest

from control import config
from control.conftest import HOOK, STATE_KEY, Clock, deploy_key, environment, settings
from control.statestore import (
    GitBackend, MemoryBackend, StateError, StateStore, Stale, rev_of, seal, unseal,
)


def test_a_sealed_file_opens_only_with_its_key_its_name_and_its_revision():
    raw = seal(STATE_KEY, 'owner.json', 3, {'user': 'owner', 'totp': 'SECRETSECRET'}, 1_800_000_000)
    envelope = json.loads(raw)
    assert envelope['format'] == 'dannify-owner-state' and envelope['rev'] == 3 and rev_of(raw) == 3
    assert b'SECRETSECRET' not in raw and b'"user"' not in raw, 'nothing readable'
    assert unseal(STATE_KEY, 'owner.json', raw) == (3, {'user': 'owner', 'totp': 'SECRETSECRET'})
    with pytest.raises(StateError):
        unseal(os.urandom(32), 'owner.json', raw)
    with pytest.raises(StateError):
        unseal(STATE_KEY, 'plans.json', raw)
    moved = json.loads(raw)
    moved['rev'] = 9
    with pytest.raises(StateError):
        unseal(STATE_KEY, 'owner.json', json.dumps(moved).encode())
    flipped = json.loads(raw)
    data = bytearray(base64.b64decode(flipped['sealed']))
    data[5] ^= 1
    flipped['sealed'] = base64.b64encode(bytes(data)).decode()
    with pytest.raises(StateError):
        unseal(STATE_KEY, 'owner.json', json.dumps(flipped).encode())
    with pytest.raises(StateError):
        unseal(STATE_KEY, 'owner.json', b'not json')
    # The same data sealed twice is never the same bytes (a new nonce each time).
    assert seal(STATE_KEY, 'owner.json', 3, {}, 0) != seal(STATE_KEY, 'owner.json', 3, {}, 0)


def test_saves_go_on_top_of_what_was_read_and_never_back():
    clock = Clock()
    backend = MemoryBackend()
    store = StateStore(STATE_KEY, backend, clock)
    assert store.load() == {}
    assert store.save('owner.json', {'a': 1}, 0, 'first') == 1
    assert store.save('owner.json', {'a': 2}, 1, 'second') == 2
    with pytest.raises(Stale):
        store.save('owner.json', {'a': 3}, 1, 'from an old read')
    assert store.load() == {'owner.json': (2, {'a': 2})}
    assert backend.writes == [('owner.json', 'first'), ('owner.json', 'second')]
    # Someone puts an older revision back: refused, not taken.
    backend.files['owner.json'] = seal(STATE_KEY, 'owner.json', 1, {'a': 'old'}, 0)
    with pytest.raises(StateError, match='older revision'):
        store.load()
    with pytest.raises(ValueError):
        store.save('anything.json', {}, 0, 'no')
    with pytest.raises(ValueError):
        StateStore(b'short', backend, clock)
    assert 'hidden' in repr(store)


def git(*args: str, cwd: str) -> str:
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True, check=True, text=True,
                          env={**os.environ, 'GIT_CONFIG_NOSYSTEM': '1'}).stdout


def test_the_state_goes_to_a_git_repository_and_comes_back(tmp_path):
    remote = tmp_path / 'state.git'
    git('init', '-q', '--bare', str(remote), cwd=str(tmp_path))
    backend = GitBackend(deploy_key(), 'Riskraptor/dannify-owner-state', 'main', commit_name='Riskraptor',
                         commit_email='owner@example.com', remote_url=remote.as_uri())
    other = GitBackend(deploy_key(), 'Riskraptor/dannify-owner-state', 'main', commit_name='Riskraptor',
                       commit_email='owner@example.com', remote_url=remote.as_uri())
    try:
        clock = Clock()
        store = StateStore(STATE_KEY, backend, clock)
        assert store.load() == {}, 'an empty repository is the starting state'
        assert store.save('owner.json', {'user': 'a'}, 0, 'Owner account: first') == 1
        assert store.save('activity.json', {'signins': []}, 0, 'Owner activity') == 1
        files = git('ls-tree', '--name-only', 'refs/heads/main', cwd=str(remote)).split()
        assert files == ['activity.json', 'owner.json']
        assert git('log', '-1', '--format=%s', 'refs/heads/main', cwd=str(remote)).strip() == 'Owner activity'
        shown = git('show', 'refs/heads/main:owner.json', cwd=str(remote))
        assert '"user"' not in shown and json.loads(shown)['rev'] == 1
        # A second process (a restart) reads the same.
        again = StateStore(STATE_KEY, other, clock)
        assert again.load()['owner.json'] == (1, {'user': 'a'})
        assert again.save('owner.json', {'user': 'b'}, 1, 'Owner account: second') == 2
        with pytest.raises(Stale):
            store.save('owner.json', {'user': 'c'}, 1, 'Owner account: late')
        assert store.load()['owner.json'] == (2, {'user': 'b'})
    finally:
        backend.close()
        other.close()


def test_the_state_settings_are_checked():
    found = settings()
    assert not found.state_configured and found.state_missing == ['STATE_KEY', 'STATE_DEPLOY_KEY']
    assert found.state_repo == 'Riskraptor/dannify-owner-state' and found.public_mirror and found.can_publish
    ready = settings(STATE_KEY=STATE_KEY.hex(), STATE_DEPLOY_KEY=deploy_key(b'state deploy key'))
    assert ready.state_configured and ready.state_key == STATE_KEY
    shown = repr(ready) + str(ready)
    assert STATE_KEY.hex() not in shown and 'PRIVATE KEY' not in shown
    for name, bad in (
        ('STATE_KEY', 'ab' * 31),
        ('STATE_DEPLOY_KEY', 'not a key'),
        ('STATE_REPO', 'Riskraptor/Dannify'),
        ('STATE_REPO', 'nope'),
        ('LIVE_DEPLOY_HOOK', 'https://evil.example/deploy/srv-1?key=x'),
        ('LIVE_DEPLOY_HOOK', 'http://api.render.com/deploy/srv-1?key=x'),
        ('LIVE_DEPLOY_HOOK', 'https://api.render.com/other/srv-1'),
        ('LIVE_SITE', 'http://dannify-live.onrender.com'),
        ('PUBLIC_MIRROR', 'yes'),
        ('DISPLAY_TZ', 'Mars/Olympus'),
        ('UNLOCK_SITE', 'bad code!'),
    ):
        with pytest.raises(config.ConfigError) as caught:
            config.from_env(environment(**{name: bad}))
        assert name in str(caught.value) and (bad not in str(caught.value) or len(bad) < 6)
    with pytest.raises(config.ConfigError):
        config.from_env(environment(STATE_KEY=environment()['CONTROL_SIGNING_KEY']))
    with pytest.raises(config.ConfigError):
        config.from_env(environment(STATE_DEPLOY_KEY=deploy_key()))
    hooked = settings(LIVE_DEPLOY_HOOK=HOOK)
    assert hooked.live_hook == HOOK and HOOK not in repr(hooked)
    # Without the public mirror, no deploy key is needed; with neither mirror nor hook nothing can be published.
    quiet = config.from_env(environment(PUBLIC_MIRROR='0', DEPLOY_KEY=None))
    assert not quiet.public_mirror and quiet.deploy_key == '' and not quiet.can_publish
    assert config.from_env(environment(PUBLIC_MIRROR='0', DEPLOY_KEY=None, LIVE_DEPLOY_HOOK=HOOK)).can_publish
    assert set(config.OPTIONAL_SECRETS) == {'STATE_KEY', 'STATE_DEPLOY_KEY', 'LIVE_DEPLOY_HOOK', 'UNLOCK_SITE', 'RENDER_API_KEY'}
