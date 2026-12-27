"""The source of a Mac build, sealed for GitHub's Mac machines.

This PC cannot build for macOS, and the code stays off GitHub, so the Mac
build (the "Mac builds" workflow on the public repository) is handed the
source sealed: AES-256-GCM with the key in E:\\App Signatures\\mac-build-source.key,
which the workflow knows as the repository secret MAC_SOURCE_KEY. The
workflow opens it, checks it is the archive named by its SHA-256, builds and
throws it away with the machine.

    python seal.py <commit> <out file>     prints the archive's SHA-256

Run by send.ps1, with a Python of its own (packaging/macos/.sealenv): the
cryptography library must never be installed where a build would pick it up.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_FILE = Path(os.environ.get('DANNIFY_MAC_SOURCE_KEY_FILE') or r'E:\App Signatures\mac-build-source.key')
ROOT = Path(__file__).resolve().parents[2]
# What packaging/macos/build.sh and its spec read.
PATHS = ['Backend', 'frontend', 'packaging/macos', 'packaging/linux', 'packaging/mediatool', 'packaging/brand',
         'packaging/testlog.py', 'packaging/release_key.py', 'LICENSE', 'THIRD-PARTY-NOTICES.md']


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    commit, out = argv[0], Path(argv[1])
    if not KEY_FILE.is_file():
        raise SystemExit(f'no key at {KEY_FILE} (is the E: drive plugged in?)')
    archive = subprocess.run(
        ['git', '-C', str(ROOT), 'archive', '--format=tar.gz', commit, '--', *PATHS],
        check=True, capture_output=True,
    ).stdout
    key = bytes.fromhex(KEY_FILE.read_text(encoding='ascii').strip())
    nonce = os.urandom(12)
    out.write_bytes(nonce + AESGCM(key).encrypt(nonce, archive, None))
    print(hashlib.sha256(archive).hexdigest())
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
