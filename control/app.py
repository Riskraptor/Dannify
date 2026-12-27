"""What uvicorn runs: ``uvicorn control.app:app`` from the repository root.

The settings are read and checked here, once; with any secret missing or
malformed the site does not start. The secrets are then taken out of the
process environment, so nothing it starts (git, ssh) inherits them.
"""

from __future__ import annotations

import logging
import os
import sys

from . import config
from .web import create_app

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
log = logging.getLogger('control')

try:
    settings = config.from_env(os.environ)
except config.ConfigError as exc:
    print(f'Dannify control will not start: {exc}. See control/README.md.', file=sys.stderr, flush=True)
    raise SystemExit(1) from None

for _name in config.SECRETS + config.OPTIONAL_SECRETS:
    os.environ.pop(_name, None)

app = create_app(settings)
log.info(
    'Dannify control ready: live host %s (deploy hook %s), public mirror %s, owner state %s',
    settings.live_site, 'set' if settings.live_hook else 'NOT set',
    f'on ({settings.control_branch} branch of {settings.public_repo})' if settings.public_mirror else 'off',
    settings.state_repo if settings.state_configured else 'NOT set up (account changes are off)',
)
