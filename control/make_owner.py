"""Make the owner's sign-in secrets for the control site.

    python -m control.make_owner                 asks for the password and the
                                                 security phrase (each twice) and
                                                 prints OWNER_PASS_HASH and
                                                 OWNER_PHRASE_HASH
    python -m control.make_owner --totp --user NAME
                                                 also makes OWNER_TOTP_SECRET and
                                                 prints it with its otpauth://
                                                 address, for an authenticator app
    python -m control.make_owner --stats-token   also makes ROOMS_STATS_TOKEN (set
                                                 the same on the rooms relay)
    python -m control.make_owner --no-password --totp
                                                 only a new one-time-code secret
    python -m control.make_owner --no-password --state
                                                 STATE_KEY (seals the owner's state)
                                                 and STATE_DEPLOY_KEY, with the public
                                                 half to add to the private state
                                                 repository (Deploy keys, write access)
    ... --out FILE                               writes the lines to FILE (a new
                                                 file only you can read) instead
                                                 of printing them

Nothing is written to disk without --out. The password and the phrase are
never shown or kept; only their scrypt hashes are printed. Put the lines in
the site's environment (Render: the service's Environment page), then close
this window.
"""

from __future__ import annotations

import argparse
import getpass
import os
import secrets
import sys
from pathlib import Path
from urllib.parse import quote

if __package__ in (None, ''):
    # Run as a file (python control/make_owner.py): the package is one up.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from control import security  # noqa: E402

MIN_PASSWORD = 12
MIN_PHRASE = 16
ISSUER = 'Dannify control'


def ask(what: str, minimum: int) -> str:
    while True:
        first = getpass.getpass(f'{what}: ')
        if len(first) < minimum:
            print(f'  At least {minimum} characters, please.', file=sys.stderr)
            continue
        if getpass.getpass(f'{what} again: ') != first:
            print('  Those were not the same. Again.', file=sys.stderr)
            continue
        return first


def ask_phrase() -> str:
    while True:
        phrase = ask('Security phrase (a few words only you would put together)', MIN_PHRASE)
        if len(phrase.split()) < 3:
            print('  Three words or more, please.', file=sys.stderr)
            continue
        return phrase


def state_deploy_key() -> tuple[str, str]:
    """A new Ed25519 key for the state repository: (private half in
    OpenSSH form, public half in authorized_keys form)."""

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()).decode('ascii')
    public = key.public_key().public_bytes(Encoding.OpenSSH, PublicFormat.OpenSSH).decode('ascii') + ' dannify-owner-state'
    return private, public


def otpauth(secret: str, user: str) -> str:
    label = quote(f'{ISSUER}:{user}', safe='')
    return (
        f'otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER, safe="")}'
        '&algorithm=SHA1&digits=6&period=30'
    )


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--no-password', action='store_true', help='do not ask for the password and phrase')
    ap.add_argument('--totp', action='store_true', help='make a new one-time-code secret')
    ap.add_argument('--user', default='owner', help='the name shown in the authenticator app (not a secret)')
    ap.add_argument('--stats-token', action='store_true', help='make a new ROOMS_STATS_TOKEN')
    ap.add_argument('--state', action='store_true', help='make STATE_KEY and STATE_DEPLOY_KEY (and its public half)')
    ap.add_argument('--out', help='write the lines to this new file instead of printing them')
    args = ap.parse_args(argv)
    if args.no_password and not (args.totp or args.stats_token or args.state):
        ap.error('nothing to make')

    if args.out and Path(args.out).exists():
        ap.error(f'{args.out} is already there: give a new file')

    lines: list[str] = []
    notes: list[str] = []
    if not args.no_password:
        password = ask('Password', MIN_PASSWORD)
        phrase = ask_phrase()
        if security.normalize(password) == security.normalize(phrase, phrase=True):
            print('The password and the phrase must not be the same.', file=sys.stderr)
            return 2
        lines.append(f'OWNER_PASS_HASH={security.hash_secret(password)}')
        lines.append(f'OWNER_PHRASE_HASH={security.hash_secret(phrase, phrase=True)}')
        del password, phrase
    if args.totp:
        secret = security.new_totp_secret()
        lines.append(f'OWNER_TOTP_SECRET={secret}')
        notes.append(f'Add this to your authenticator app (or type the secret into it):\n  {otpauth(secret, args.user)}')
    if args.stats_token:
        lines.append(f'ROOMS_STATS_TOKEN={secrets.token_urlsafe(32)}')
    if args.state:
        private, public = state_deploy_key()
        lines.append(f'STATE_KEY={secrets.token_bytes(32).hex()}')
        # On one line, its newlines written as \n (the site takes either).
        lines.append('STATE_DEPLOY_KEY=' + private.strip().replace('\n', '\\n'))
        notes.append(
            'Add this public key to the private state repository (Settings, Deploy keys, Allow write access):\n  '
            + public + '\nKeep STATE_KEY safe as well as on Render: without it the saved account cannot be opened.'
        )

    text = '\n'.join(lines) + '\n'
    if args.out:
        descriptor = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(text)
            for note in notes:
                handle.write('# ' + note.replace('\n', '\n# ') + '\n')
        print(f'Written to {args.out} (only you can read it). Delete it once the values are in the site.')
    else:
        print()
        print(text, end='')
        for note in notes:
            print()
            print(note)
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
