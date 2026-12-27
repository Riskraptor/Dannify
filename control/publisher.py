"""The public mirror: a commit of the two files to the public repository's
control branch, over SSH with a deploy key (gitops.py). Copies before 4.18
read the control file only there; 4.18 reads the live host first (see
delivery.py) and this branch only as a fallback.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Optional

from . import livefile
from .config import Settings
from .gitops import Git, GitError

log = logging.getLogger('control')

# How much of the control branch is kept here: its files are tiny.
HISTORY_DEPTH = 60


class PublishError(Exception):
    """Nothing was published; the message says why, with no secret in it."""


@dataclass
class Remote:
    """The two files as the repository holds them right now."""

    main_raw: bytes
    main_sig: str
    control_raw: bytes
    control_sig: str
    control_exists: bool
    control_commit: str = ''


class Changed(Exception):
    """The files moved on since the owner looked: nothing published."""

    def __init__(self, remote: Optional[Remote] = None) -> None:
        super().__init__('changed')
        self.remote = remote


Build = Callable[[Remote], tuple[dict[str, bytes], str]]


class GitPublisher:
    def __init__(self, settings: Settings, remote_url: Optional[str] = None, git: str = 'git') -> None:
        self.settings = settings
        self.branch = settings.control_branch
        self.remote = remote_url or f'git@github.com:{settings.public_repo}.git'
        self.git = Git(
            settings.deploy_key, self.remote, name='control', commit_name=settings.commit_name,
            commit_email=settings.commit_email, git=git,
        )

    # What the tests look at.
    @property
    def key_path(self) -> str:
        return self.git.key_path

    @property
    def known_hosts(self) -> str:
        return self.git.known_hosts

    @property
    def ssh_command(self) -> str:
        return self.git.ssh_command

    def env(self) -> dict[str, str]:
        return self.git.env()

    def close(self) -> None:
        self.git.close()

    def _read(self) -> Remote:
        g = self.git
        commit = g.fetch(self.branch, depth=HISTORY_DEPTH)
        control_raw, control_sig = b'', ''
        if commit:
            control_raw = g.blob(commit, livefile.PATH, livefile.MAX_BYTES)
            control_sig = g.blob(commit, livefile.SIGNATURE_PATH, 4096).decode('utf-8', 'replace')
        main_raw, main_sig = b'', ''
        # Only the two small files are wanted from main, not its tree's blobs.
        main = g.fetch('main', depth=1, blobs=False)
        if main:
            main_raw = g.blob(main, livefile.PATH, livefile.MAX_BYTES)
            main_sig = g.blob(main, livefile.SIGNATURE_PATH, 4096).decode('utf-8', 'replace')
        return Remote(main_raw, main_sig, control_raw, control_sig, bool(commit), commit or '')

    def warm(self) -> None:
        """Fetch now what a publish will need, so the publish itself only
        asks what changed (and the SSH connection is already open)."""

        with self.git.lock:
            try:
                self._read()
            except GitError:
                pass

    def publish(self, build: Build) -> str:
        """Read what the repository holds, let *build* say what to commit
        (or raise Changed), commit it on the control branch and push. The
        commit's id."""

        with self.git.lock:
            try:
                remote = self._read()
                files, message = build(remote)
                for path in files:
                    if path not in (livefile.PATH, livefile.SIGNATURE_PATH):
                        raise PublishError('only the control file and its signature are published')
                commit = self.git.commit(remote.control_commit or None, files, message)
                self.git.push(commit, self.branch)
                return commit
            except GitError as exc:
                if str(exc) == 'moved':
                    raise PublishError('the control branch changed at the same moment; nothing was published') from None
                raise PublishError(str(exc)) from None

    def history(self, limit: int = 20) -> list[dict[str, Any]]:
        """The control branch's last commits, newest first: id, time, first
        line, and the control file and signature as they were then."""

        limit = max(1, min(limit, HISTORY_DEPTH))
        with self.git.lock:
            try:
                head = self.git.fetch(self.branch, depth=HISTORY_DEPTH)
                if not head:
                    return []
                entries = self.git.log(head, limit)
                specs = []
                for commit, _, _ in entries:
                    specs += [f'{commit}:{livefile.PATH}', f'{commit}:{livefile.SIGNATURE_PATH}']
                files = self.git.blobs(specs, livefile.MAX_BYTES)
            except GitError as exc:
                raise PublishError(str(exc)) from None
        return [
            {
                'commit': commit, 'time': when, 'subject': subject,
                'raw': files.get(f'{commit}:{livefile.PATH}', b''),
                'sig': files.get(f'{commit}:{livefile.SIGNATURE_PATH}', b'').decode('utf-8', 'replace'),
            }
            for commit, when, subject in entries
        ]
