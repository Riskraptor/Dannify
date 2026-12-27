"""The download website's note of the newest release (docs/latest.json in
the public repository): its version and files, read from the release on
GitHub, so the page needs no call to GitHub's API (which allows a visitor's
address only 60 calls an hour).

    python packaging/site_latest.py v4.16.0 docs

Run after a release is published; then commit docs/latest.json.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = 'Riskraptor/Dannify'
# What each file is, by its name: the page offers the right one.
KINDS = [
    (re.compile(r'^Dannify-Setup-.*\.exe$'), 'windows', ''),
    (re.compile(r'^macos-.*-arm64\.dmg$'), 'macos', 'arm64'),
    (re.compile(r'^macos-.*-x64\.dmg$'), 'macos', 'x64'),
    (re.compile(r'^linux-.*_amd64\.deb$'), 'linux', 'amd64'),
    (re.compile(r'^android-.*-arm64\.apk$'), 'android', 'arm64'),
    (re.compile(r'^android-.*-x86_64\.apk$'), 'android', 'x86_64'),
    (re.compile(r'^android-.*-arm32\.apk$'), 'android', 'arm32'),
]


def describe(tag: str) -> dict:
    out = subprocess.run(
        ['gh', 'release', 'view', tag, '--repo', REPO, '--json', 'tagName,publishedAt,assets'],
        capture_output=True, text=True, check=True,
    )
    release = json.loads(out.stdout)
    files = []
    for asset in release['assets']:
        for pattern, platform, arch in KINDS:
            if pattern.match(asset['name']):
                files.append({
                    'platform': platform,
                    'arch': arch,
                    'name': asset['name'],
                    'size': asset['size'],
                    'url': f'https://github.com/{REPO}/releases/download/{release["tagName"]}/{asset["name"]}',
                })
    return {
        'version': release['tagName'].lstrip('vV'),
        'published': release['publishedAt'],
        'page': f'https://github.com/{REPO}/releases/tag/{release["tagName"]}',
        'files': files,
    }


def main() -> None:
    tag, docs = sys.argv[1], Path(sys.argv[2])
    data = describe(tag)
    if not data['files']:
        raise SystemExit(f'{tag} has none of the files the page offers')
    # A platform this release does not carry (macOS, built elsewhere) keeps
    # the files of the release that last had it, with their own version.
    try:
        before = json.loads((docs / 'latest.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        before = {}
    have = {f['platform'] for f in data['files']}
    for f in before.get('files') or []:
        if f.get('platform') not in have:
            data['files'].append({**f, 'version': f.get('version') or before.get('version')})
    (docs / 'latest.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f"docs/latest.json: {data['version']}, {len(data['files'])} files")


if __name__ == '__main__':
    main()
