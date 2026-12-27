"""What the site is told by its environment, all checked before it starts.

Secrets come only from environment variables (README.md lists them). A
missing or malformed one stops the site at start: it never runs half
locked. Errors name the variable, never its value, and Settings never
prints a secret.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Mapping, Optional
from urllib.parse import urlsplit

from . import security

# Taken out of the process environment once read (app.py), so nothing
# started later (git, ssh) inherits them.
SECRETS = (
    'OWNER_USER', 'OWNER_PASS_HASH', 'OWNER_PHRASE_HASH', 'OWNER_TOTP_SECRET',
    'CONTROL_SIGNING_KEY', 'DEPLOY_KEY', 'ROOMS_STATS_TOKEN',
)
# Secrets that may be left out: the site then says what it cannot do.
OPTIONAL_SECRETS = ('STATE_KEY', 'STATE_DEPLOY_KEY', 'LIVE_DEPLOY_HOOK', 'UNLOCK_SITE', 'RENDER_API_KEY')

_REPO = re.compile(r'^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$')
_BRANCH = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$')
_TOKEN = re.compile(r'^[A-Za-z0-9._~+/=-]{32,256}$')
_HEX64 = re.compile(r'^[0-9a-fA-F]{64}$')
_EMAIL = re.compile(r'^[^\s<>@"]{1,64}@[^\s<>@"]{1,190}$')
_HOOK_PATH = re.compile(r'^/deploy/[A-Za-z0-9_-]{1,100}$')
_HOOK_QUERY = re.compile(r'^[A-Za-z0-9_=&.-]{1,300}$')
_UNLOCK = re.compile(r'^[A-Z2-7]{8,32}$')
# A Render API key (rnd_...): only characters an HTTP header can carry.
_RENDER_KEY = re.compile(r'^[A-Za-z0-9_.-]{16,256}\Z')
_SERVICE_ID = re.compile(r'^(srv|crn)-[a-z0-9]{8,64}\Z')
_NAME = re.compile(r'^[^\x00-\x1f\x7f<>]{1,64}$')


class ConfigError(Exception):
    """What is missing or malformed, by name."""


@dataclass(frozen=True, repr=False, eq=False)
class Settings:
    owner_user: str
    pass_hash: security.ScryptHash
    phrase_hash: security.ScryptHash
    totp_secret: bytes
    signing_key: bytes
    deploy_key: str
    rooms_stats_token: str
    public_repo: str = 'Riskraptor/Dannify'
    control_branch: str = 'control'
    rooms_url: str = 'https://dannify-relay.onrender.com'
    # The site's own address (https://...): when set, only requests for
    # that host are served and form posts must come from that origin.
    site_url: str = ''
    # Whether X-Forwarded-For is read (0: never), past the proxies in front
    # (security.client_address).
    forwarded_hops: int = 1
    commit_name: str = 'Riskraptor'
    commit_email: str = '262344856+Riskraptor@users.noreply.github.com'
    # The live host (a Render static site) copies from 4.18 read first, and
    # its deploy hook (secret): see delivery.py.
    live_site: str = 'https://dannify-live.onrender.com'
    live_hook: str = ''
    # Also commit to the public repository's control branch, which copies
    # before 4.18 read.
    public_mirror: bool = True
    # The owner's account kept between restarts (statestore.py): a private
    # repository, its deploy key, and the key the files are sealed with.
    state_repo: str = 'Riskraptor/dannify-owner-state'
    state_branch: str = 'main'
    state_key: Optional[bytes] = None
    state_deploy_key: str = ''
    # Lifts the site lock at start when it matches the lock's code.
    unlock_code: str = ''
    display_tz: str = 'Africa/Nairobi'
    # The owner's Render API key (secret): the Services page lists the
    # workspace's services and suspends, resumes or redeploys one with it.
    render_key: str = ''
    # This service's own id, which Render sets (RENDER_SERVICE_ID; not a
    # secret): the one service the Services page never suspends.
    render_service_id: str = ''

    def __repr__(self) -> str:
        return f'Settings(repo={self.public_repo!r}, branch={self.control_branch!r}, secrets hidden)'

    @property
    def state_configured(self) -> bool:
        return bool(self.state_key and self.state_deploy_key)

    @property
    def state_missing(self) -> list[str]:
        return [name for name, value in (('STATE_KEY', self.state_key), ('STATE_DEPLOY_KEY', self.state_deploy_key)) if not value]

    @property
    def can_publish(self) -> bool:
        """Whether a publish reaches anyone: the public mirror, or the live
        host's deploy hook."""

        return self.public_mirror or bool(self.live_hook)

    @property
    def site_origin(self) -> str:
        if not self.site_url:
            return ''
        parts = urlsplit(self.site_url)
        return f'{parts.scheme}://{parts.netloc}'.lower()

    @property
    def site_host(self) -> str:
        return urlsplit(self.site_url).netloc.lower() if self.site_url else ''


def deploy_key(text: str) -> str:
    """An unencrypted OpenSSH private key, from an environment variable that
    kept its newlines or had them written as \\n."""

    from cryptography.hazmat.primitives.serialization import load_ssh_private_key

    text = str(text or '').strip().strip('"').strip("'").strip()
    if '\\n' in text and '\n' not in text:
        text = text.replace('\\n', '\n')
    text = text.replace('\r\n', '\n').strip() + '\n'
    if not text.startswith('-----BEGIN OPENSSH PRIVATE KEY-----'):
        raise ValueError('not an OpenSSH private key')
    load_ssh_private_key(text.encode('ascii'), password=None)
    return text


def from_env(env: Mapping[str, str]) -> Settings:
    problems: list[str] = []

    def need(name: str) -> str:
        value = str(env.get(name) or '')
        if not value.strip():
            problems.append(f'{name} is missing')
        return value

    def take(name: str, parse, why: str):
        value = need(name)
        if not value.strip():
            return None
        try:
            return parse(value)
        except Exception:
            problems.append(f'{name} is malformed ({why})')
            return None

    def user(value: str) -> str:
        value = unicodedata.normalize('NFC', value.strip())
        if not _NAME.match(value):
            raise ValueError
        return value

    def hex_key(value: str) -> bytes:
        value = value.strip()
        if not _HEX64.match(value):
            raise ValueError
        return bytes.fromhex(value)

    def stats_token(value: str) -> str:
        value = value.strip()
        if not _TOKEN.match(value):
            raise ValueError
        return value

    def hook(value: str) -> str:
        value = value.strip()
        parts = urlsplit(value)
        if (parts.scheme != 'https' or parts.netloc != 'api.render.com' or not _HOOK_PATH.match(parts.path)
                or (parts.query and not _HOOK_QUERY.match(parts.query)) or parts.fragment):
            raise ValueError
        return value

    def optional(name: str, parse, why: str):
        value = str(env.get(name) or '')
        if not value.strip():
            return None
        try:
            return parse(value)
        except Exception:
            problems.append(f'{name} is malformed ({why})')
            return None

    mirror_text = str(env.get('PUBLIC_MIRROR') or '1').strip()
    if mirror_text not in ('0', '1'):
        problems.append('PUBLIC_MIRROR is malformed (1 or 0)')
    mirror = mirror_text != '0'
    owner_user = take('OWNER_USER', user, '1 to 64 characters, no control characters')
    pass_hash = take('OWNER_PASS_HASH', security.parse_hash, 'make it with make_owner.py')
    phrase_hash = take('OWNER_PHRASE_HASH', security.parse_hash, 'make it with make_owner.py')
    totp_secret = take('OWNER_TOTP_SECRET', security.parse_totp_secret, 'base32, at least 128 bits')
    signing_key = take('CONTROL_SIGNING_KEY', hex_key, '64 hex characters')
    if mirror or str(env.get('DEPLOY_KEY') or '').strip():
        key_text = take('DEPLOY_KEY', deploy_key, 'an unencrypted OpenSSH private key')
    else:
        key_text = ''
    state_key = optional('STATE_KEY', hex_key, '64 hex characters')
    state_deploy = optional('STATE_DEPLOY_KEY', deploy_key, 'an unencrypted OpenSSH private key')
    live_hook = optional('LIVE_DEPLOY_HOOK', hook, 'a Render deploy hook, https://api.render.com/deploy/...')
    unlock = optional('UNLOCK_SITE', lambda v: _need(_UNLOCK, v.strip().upper()), 'the lock code the site showed')
    render_key = optional('RENDER_API_KEY', lambda v: _need(_RENDER_KEY, v.strip()), 'a Render API key, rnd_...')
    # Set by Render itself: one that is not a service id is left unused
    # rather than stopping the site.
    service_id = str(env.get('RENDER_SERVICE_ID') or '').strip()
    service_id = service_id if _SERVICE_ID.match(service_id) else ''
    token = take('ROOMS_STATS_TOKEN', stats_token, 'at least 32 characters')
    if state_deploy and key_text and state_deploy.strip() == key_text.strip():
        problems.append('STATE_DEPLOY_KEY may not be DEPLOY_KEY (a deploy key of its own)')
    if state_key is not None and signing_key is not None and state_key == signing_key:
        problems.append('STATE_KEY may not be the control signing key')
    if pass_hash is not None and phrase_hash is not None and pass_hash.key == phrase_hash.key:
        problems.append('OWNER_PASS_HASH and OWNER_PHRASE_HASH are the same')

    repo = str(env.get('PUBLIC_REPO') or 'Riskraptor/Dannify').strip()
    if not _REPO.match(repo):
        problems.append('PUBLIC_REPO is malformed (owner/name)')
    branch = str(env.get('CONTROL_BRANCH') or 'control').strip()
    if not _BRANCH.match(branch) or '..' in branch or branch.endswith(('/', '.lock')):
        problems.append('CONTROL_BRANCH is malformed')
    elif branch in ('main', 'master', 'HEAD'):
        # The release key's file is on main: this site never writes there.
        problems.append('CONTROL_BRANCH may not be main')
    rooms_url = str(env.get('ROOMS_URL') or 'https://dannify-relay.onrender.com').strip().rstrip('/')
    parts = urlsplit(rooms_url)
    if parts.scheme != 'https' or not parts.netloc or parts.query or parts.fragment or '@' in parts.netloc:
        problems.append('ROOMS_URL is malformed (an https:// address)')
    site_url = str(env.get('SITE_URL') or '').strip().rstrip('/')
    if site_url:
        parts = urlsplit(site_url)
        local = parts.hostname in ('localhost', '127.0.0.1', '::1')
        if (parts.scheme != 'https' and not (parts.scheme == 'http' and local)) or not parts.netloc \
                or parts.path or parts.query or parts.fragment or '@' in parts.netloc:
            problems.append('SITE_URL is malformed (https://host, nothing after it)')
    hops_text = str(env.get('FORWARDED_HOPS') or '1').strip()
    hops = int(hops_text) if hops_text.isdigit() and int(hops_text) <= 5 else -1
    if hops < 0:
        problems.append('FORWARDED_HOPS is malformed (0 to 5)')
    live_site = str(env.get('LIVE_SITE') or 'https://dannify-live.onrender.com').strip().rstrip('/')
    parts = urlsplit(live_site)
    if parts.scheme != 'https' or not parts.netloc or parts.path or parts.query or parts.fragment or '@' in parts.netloc:
        problems.append('LIVE_SITE is malformed (https://host, nothing after it)')
    state_repo = str(env.get('STATE_REPO') or 'Riskraptor/dannify-owner-state').strip()
    if not _REPO.match(state_repo):
        problems.append('STATE_REPO is malformed (owner/name)')
    elif state_repo.lower() == repo.lower():
        problems.append('STATE_REPO may not be the public repository')
    state_branch = str(env.get('STATE_BRANCH') or 'main').strip()
    if not _BRANCH.match(state_branch) or '..' in state_branch or state_branch.endswith(('/', '.lock')):
        problems.append('STATE_BRANCH is malformed')
    tz = str(env.get('DISPLAY_TZ') or 'Africa/Nairobi').strip()
    from . import timefmt

    if not timefmt.valid_zone(tz):
        problems.append('DISPLAY_TZ is malformed (a time zone like Africa/Nairobi)')
    commit_name = str(env.get('COMMIT_NAME') or 'Riskraptor').strip()
    commit_email = str(env.get('COMMIT_EMAIL') or '262344856+Riskraptor@users.noreply.github.com').strip()
    if not _NAME.match(commit_name):
        problems.append('COMMIT_NAME is malformed')
    if not _EMAIL.match(commit_email):
        problems.append('COMMIT_EMAIL is malformed')

    if problems:
        raise ConfigError('; '.join(problems))
    return Settings(
        owner_user=owner_user, pass_hash=pass_hash, phrase_hash=phrase_hash, totp_secret=totp_secret,
        signing_key=signing_key, deploy_key=key_text, rooms_stats_token=token,
        public_repo=repo, control_branch=branch, rooms_url=rooms_url, site_url=site_url.lower(),
        forwarded_hops=hops, commit_name=commit_name, commit_email=commit_email,
        live_site=live_site, live_hook=live_hook or '', public_mirror=mirror,
        state_repo=state_repo, state_branch=state_branch, state_key=state_key, state_deploy_key=state_deploy or '',
        unlock_code=unlock or '', display_tz=tz, render_key=render_key or '', render_service_id=service_id,
    )


def _need(pattern: re.Pattern, value: str) -> str:
    if not pattern.match(value):
        raise ValueError
    return value
