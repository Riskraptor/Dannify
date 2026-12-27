"""git over SSH with a deploy key, hardened, for the two repositories the
site writes to: the public one's control branch (publisher.py) and the
owner's private state repository (statestore.py).

The deploy key's private half comes from the environment and is written,
once, to a file only this process can read (0600, in a 0700 folder),
removed when the process ends. git and ssh run with nothing of the
process's environment but what they need: no other secret reaches them,
no user or system git configuration applies, no hooks run, and GitHub's
host key is pinned (StrictHostKeyChecking=accept-new then accepts no other
for it).

Speed: one bare repository is kept for the life of the process, so each
publish only fetches what is new; commits are made with git's plumbing (no
checkout); and on Linux one SSH connection is shared by every git command
for a couple of minutes (ControlMaster), so a publish costs one SSH
handshake, not four.
"""

from __future__ import annotations

import atexit
import logging
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from typing import Optional

log = logging.getLogger('control')

# GitHub's SSH host key (https://api.github.com/meta, fingerprint
# SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU).
GITHUB_HOST_KEY = 'github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl'
TIMEOUT = 90
_SHA = re.compile(r'^[0-9a-f]{40}([0-9a-f]{24})?$')
_PATH = re.compile(r'^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$')


class GitError(Exception):
    """git did not do it; the message says why, with no secret in it."""


class Missing(GitError):
    """The remote has no such branch."""


def remove_tree(path: str) -> None:
    def retry(func, target, _exc) -> None:
        # git's packs are read-only on Windows.
        os.chmod(target, stat.S_IWRITE)
        func(target)

    shutil.rmtree(path, onexc=retry)


class Git:
    def __init__(
        self, deploy_key: str, remote: str, *, name: str, commit_name: str, commit_email: str, git: str = 'git',
    ) -> None:
        self.remote = remote
        self.git = git
        self.commit_name = commit_name
        self.commit_email = commit_email
        self._home = tempfile.mkdtemp(prefix=f'dn-{name}-')  # 0700
        self.key_path = os.path.join(self._home, 'deploy_key')
        descriptor = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w', encoding='ascii', newline='\n') as handle:
            handle.write(deploy_key)
        os.chmod(self.key_path, 0o600)
        self.known_hosts = os.path.join(self._home, 'known_hosts')
        with open(self.known_hosts, 'w', encoding='ascii', newline='\n') as handle:
            handle.write(GITHUB_HOST_KEY + '\n')
        self.git_config = os.path.join(self._home, 'gitconfig')
        open(self.git_config, 'w').close()
        # No hooks run, whatever a repository or a template brings.
        self.hooks = os.path.join(self._home, 'no-hooks')
        os.mkdir(self.hooks, 0o700)
        self.repo = os.path.join(self._home, 'repo.git')
        self.index = os.path.join(self._home, 'index')
        options = [
            'ssh', '-F', 'none',
            '-i', shlex.quote(self.key_path),
            '-o', 'IdentitiesOnly=yes',
            '-o', 'StrictHostKeyChecking=accept-new',
            '-o', f'UserKnownHostsFile={shlex.quote(self.known_hosts)}',
            '-o', 'BatchMode=yes',
            '-o', 'ConnectTimeout=20',
        ]
        if sys.platform != 'win32':
            # One SSH connection for every git command of a publish.
            options += [
                '-o', 'ControlMaster=auto',
                '-o', f'ControlPath={shlex.quote(os.path.join(self._home, "cm-%C"))}',
                '-o', 'ControlPersist=120',
            ]
        self.ssh_command = ' '.join(options)
        self.lock = threading.RLock()
        self._ready = False
        atexit.register(self.close)

    def __repr__(self) -> str:
        return 'Git(hidden)'

    def close(self) -> None:
        if os.path.isdir(self._home):
            if sys.platform != 'win32':
                try:
                    subprocess.run(
                        ['ssh', '-o', f'ControlPath={os.path.join(self._home, "cm-%C")}', '-O', 'exit', 'github.com'],
                        capture_output=True, timeout=5, env=self.env(), check=False,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    pass
            try:
                remove_tree(self._home)
            except OSError:
                log.warning('the deploy key folder could not be removed')

    def env(self, index: bool = False) -> dict[str, str]:
        """All git and ssh get: no secret but the key file's path."""

        out = {
            'HOME': self._home,
            'PATH': os.environ.get('PATH', ''),
            'LANG': 'C.UTF-8',
            'LC_ALL': 'C.UTF-8',
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_CONFIG_GLOBAL': self.git_config,
            'GIT_TERMINAL_PROMPT': '0',
            'GIT_SSH_COMMAND': self.ssh_command,
            'GIT_AUTHOR_NAME': self.commit_name,
            'GIT_AUTHOR_EMAIL': self.commit_email,
            'GIT_COMMITTER_NAME': self.commit_name,
            'GIT_COMMITTER_EMAIL': self.commit_email,
        }
        if index:
            out['GIT_INDEX_FILE'] = self.index
        for name in ('SYSTEMROOT', 'COMSPEC', 'TEMP', 'TMP', 'USERPROFILE'):  # Windows, for tests
            if os.environ.get(name):
                out[name] = os.environ[name]
        return out

    def run(self, *args: str, check: bool = True, data: Optional[bytes] = None, index: bool = False,
            cwd: Optional[str] = None) -> subprocess.CompletedProcess:
        try:
            done = subprocess.run(
                [self.git, '-c', 'core.autocrlf=false', '-c', 'core.hooksPath=' + self.hooks, *args],
                cwd=cwd or self.repo, env=self.env(index=index), capture_output=True, timeout=TIMEOUT, check=False,
                input=data,
            )
        except subprocess.TimeoutExpired:
            raise GitError(f'git {args[0]} took too long') from None
        except OSError:
            raise GitError('git could not be started') from None
        if check and done.returncode != 0:
            said = done.stderr.decode('utf-8', 'replace').strip().splitlines()
            log.warning('git %s failed: %s', args[0], ' | '.join(said[-3:])[:500])
            raise GitError(f'git {args[0]} failed: {(said[-1] if said else "no reason given")[:200]}')
        return done

    # --- The repository kept for the life of the process ---------------------

    def ready(self) -> None:
        if self._ready and os.path.isdir(self.repo):
            return
        os.makedirs(self.repo, exist_ok=True)
        self.run('init', '-q', '--bare')
        self.run('config', 'remote.origin.url', self.remote)
        self._ready = True

    def fetch(self, branch: str, *, depth: int = 1, blobs: bool = True) -> Optional[str]:
        """Bring *branch* (refs/remotes/origin/<branch>) up to date: its
        commit, or None when the remote has no such branch."""

        self.ready()
        args = ['fetch', '-q', f'--depth={depth}', '--no-tags']
        if not blobs:
            args.append('--filter=blob:none')
        args += ['origin', f'+refs/heads/{branch}:refs/remotes/origin/{branch}']
        done = self.run(*args, check=False)
        if done.returncode != 0:
            said = done.stderr.decode('utf-8', 'replace')
            if "couldn't find remote ref" in said or 'could not find remote ref' in said:
                self.run('update-ref', '-d', f'refs/remotes/origin/{branch}', check=False)
                return None
            lines = said.strip().splitlines()
            log.warning('git fetch failed: %s', ' | '.join(lines[-3:])[:500])
            raise GitError(f'git fetch failed: {(lines[-1] if lines else "no reason given")[:200]}')
        return self.rev(f'refs/remotes/origin/{branch}')

    def rev(self, ref: str) -> Optional[str]:
        done = self.run('rev-parse', '-q', '--verify', f'{ref}^{{commit}}', check=False)
        text = done.stdout.decode('ascii', 'replace').strip()
        return text if done.returncode == 0 and _SHA.match(text) else None

    def blob(self, ref: str, path: str, limit: int) -> bytes:
        done = self.run('cat-file', 'blob', f'{ref}:{path}', check=False)
        return done.stdout[:limit] if done.returncode == 0 else b''

    def blobs(self, specs: list[str], limit: int) -> dict[str, bytes]:
        """Many '<rev>:<path>' at once (one process): those that are there."""

        if not specs:
            return {}
        done = self.run('cat-file', '--batch', data=('\n'.join(specs) + '\n').encode('utf-8'), check=False)
        out: dict[str, bytes] = {}
        data = done.stdout
        position = 0
        for spec in specs:
            end = data.find(b'\n', position)
            if end < 0:
                break
            header = data[position:end].decode('utf-8', 'replace').split()
            position = end + 1
            if len(header) == 3 and header[1] == 'blob' and header[2].isdigit():
                size = int(header[2])
                out[spec] = data[position:position + size][:limit]
                position += size + 1
        return out

    def log(self, ref: str, limit: int) -> list[tuple[str, int, str]]:
        done = self.run('log', f'-n{limit}', '--format=%H%x1f%ct%x1f%s', ref, check=False)
        out = []
        for line in done.stdout.decode('utf-8', 'replace').splitlines():
            parts = line.split('\x1f')
            if len(parts) == 3 and _SHA.match(parts[0]) and parts[1].isdigit():
                out.append((parts[0], int(parts[1]), parts[2][:200]))
        return out

    def commit(self, parent: Optional[str], files: dict[str, bytes], message: str) -> str:
        """A commit of *files* on top of *parent*'s tree (or alone), made
        without a working tree. Its id."""

        for path in files:
            if not _PATH.match(path) or '..' in path.split('/'):
                raise GitError('a file name the site does not write')
        if os.path.exists(self.index):
            os.remove(self.index)
        if parent:
            self.run('read-tree', parent, index=True)
        else:
            self.run('read-tree', '--empty', index=True)
        for path, data in files.items():
            blob = self.run('hash-object', '-w', '--stdin', data=data).stdout.decode('ascii').strip()
            if not _SHA.match(blob):
                raise GitError('git hash-object said nothing useful')
            self.run('update-index', '--add', '--cacheinfo', f'100644,{blob},{path}', index=True)
        tree = self.run('write-tree', index=True).stdout.decode('ascii').strip()
        args = ['commit-tree', tree, '-F', '-']
        if parent:
            args[2:2] = ['-p', parent]
        commit = self.run(*args, data=message.encode('utf-8')).stdout.decode('ascii').strip()
        if not _SHA.match(commit):
            raise GitError('git commit-tree said nothing useful')
        return commit

    def push(self, commit: str, branch: str) -> None:
        """Push *commit* to *branch*, never forced: GitError('moved') when
        the branch is no longer where it was."""

        done = self.run('push', '-q', '--no-verify', 'origin', f'{commit}:refs/heads/{branch}', check=False)
        if done.returncode != 0:
            said = done.stderr.decode('utf-8', 'replace')
            log.warning('push refused: %s', ' | '.join(said.strip().splitlines()[-3:])[:500])
            if 'rejected' in said or 'non-fast-forward' in said or 'fetch first' in said or 'stale info' in said:
                raise GitError('moved')
            raise GitError('GitHub did not take the push (is the deploy key there, with write access?)')
        self.run('update-ref', f'refs/remotes/origin/{branch}', commit, check=False)
