"""The owner's Render services, through Render's REST API
(https://api.render.com/v1), with the owner's API key (RENDER_API_KEY, a
secret): what runs in the workspace, and three things to do to one service
the owner picked: suspend it, resume it, deploy it again.

The key is sent only to api.render.com, in the Authorization header, and is
never logged, shown or put in a message. Every address here is fixed: what
is typed on the site never becomes one, and a service is acted on only when
its id is one the API listed just before, for this key.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Optional

log = logging.getLogger('control')

API = 'https://api.render.com/v1'
USER_AGENT = 'Dannify-control'
MAX_BYTES = 1024 * 1024
LIST_FOR = 30
# Render's service ids: srv-... (web services, static sites, workers) and
# crn-... (cron jobs), lower-case letters and digits.
SERVICE_ID = re.compile(r'^(srv|crn)-[a-z0-9]{8,64}\Z')
ACTIONS = ('suspend', 'resume', 'redeploy')
TYPES = {
    'web_service': 'Web service', 'static_site': 'Static site', 'background_worker': 'Background worker',
    'private_service': 'Private service', 'cron_job': 'Cron job',
}
DEPLOY_WORDS = {
    'created': ('Waiting to build', 'wait'), 'queued': ('Waiting to build', 'wait'),
    'build_in_progress': ('Building', 'active'), 'update_in_progress': ('Going live', 'active'),
    'pre_deploy_in_progress': ('Getting ready', 'active'), 'live': ('Live', 'ok'),
    'deactivated': ('Replaced by a newer deploy', 'quiet'), 'build_failed': ('Build failed', 'bad'),
    'update_failed': ('Failed to go live', 'bad'), 'pre_deploy_failed': ('Failed before going live', 'bad'),
    'canceled': ('Cancelled', 'quiet'),
}


class RenderError(Exception):
    """Said to the owner: never holds the key or a header."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer, never followed: urllib would send the
    Authorization header on to wherever it points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


Call = Callable[..., tuple[int, bytes]]


def call(method: str, url: str, key: str, body: Optional[dict[str, Any]] = None, timeout: float = 15.0) -> tuple[int, bytes]:
    """(status, body) of one request to Render's API. RenderError when
    nothing answered (its message holds neither the key nor the address)."""

    if not url.startswith(API + '/'):
        raise RenderError('not Render’s API')
    data = json.dumps(body).encode('utf-8') if body is not None else (b'' if method == 'POST' else None)
    headers = {'Authorization': f'Bearer {key}', 'Accept': 'application/json', 'User-Agent': USER_AGENT}
    if body is not None:
        headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read(MAX_BYTES)
    except urllib.error.HTTPError as exc:
        try:
            found = exc.read(MAX_BYTES)
        except Exception:
            found = b''
        return exc.code, found
    except Exception as exc:
        raise RenderError(f'Render did not answer ({type(exc).__name__})') from None


def _text(value: Any, limit: int = 120) -> str:
    return re.sub(r'[\x00-\x1f\x7f]', '', str(value or ''))[:limit]


@dataclass
class Service:
    id: str
    name: str
    kind: str
    region: str
    plan: str
    suspended: bool
    url: str
    dashboard: str
    deploy_status: str = ''
    deploy_at: str = ''
    deploy_commit: str = ''
    deploy_trigger: str = ''

    @property
    def kind_words(self) -> str:
        return TYPES.get(self.kind, self.kind.replace('_', ' ').capitalize() or 'Service')

    @property
    def dannify(self) -> bool:
        """One of Dannify's own services (by its name)."""

        return 'dannify' in self.name.lower()

    def deploy_words(self) -> tuple[str, str]:
        if not self.deploy_status:
            return 'No deploy yet', 'quiet'
        return DEPLOY_WORDS.get(self.deploy_status, (self.deploy_status.replace('_', ' ').capitalize(), 'quiet'))


def _service(item: Any) -> Optional[Service]:
    found = item.get('service') if isinstance(item, dict) and isinstance(item.get('service'), dict) else item
    if not isinstance(found, dict):
        return None
    sid = str(found.get('id') or '')
    if not SERVICE_ID.match(sid):
        return None
    details = found.get('serviceDetails') if isinstance(found.get('serviceDetails'), dict) else {}
    dashboard = _text(found.get('dashboardUrl'), 200)
    url = _text(details.get('url'), 200)
    return Service(
        id=sid, name=_text(found.get('name'), 80) or sid, kind=_text(found.get('type'), 40),
        region=_text(details.get('region') or found.get('region'), 40),
        plan=_text(details.get('plan') or found.get('plan'), 40),
        suspended=str(found.get('suspended') or '') == 'suspended',
        url=url if url.startswith('https://') else '',
        dashboard=dashboard if dashboard.startswith('https://dashboard.render.com/') else '',
    )


class Render:
    def __init__(self, key: str, clock: Callable[[], float] = time.time, send: Call = call) -> None:
        self._key = key
        self.clock = clock
        self.send = send
        self._listed: Optional[tuple[float, list[Service]]] = None

    def __repr__(self) -> str:
        return 'Render(key hidden)'

    def _json(self, method: str, path: str, body: Optional[dict[str, Any]] = None) -> tuple[int, Any]:
        status, raw = self.send(method, f'{API}{path}', self._key, body)
        if status == 401:
            raise RenderError('Render refused the API key: make a new one and put it in RENDER_API_KEY')
        if status == 429:
            raise RenderError('Render asks to slow down: try again in a minute')
        try:
            return status, json.loads(raw.decode('utf-8')) if raw else None
        except (ValueError, UnicodeDecodeError):
            return status, None

    def services_now(self, deploys: bool = True) -> list[Service]:
        """Every service the key can see, each with its last deploy (in a
        thread). Without *deploys*, the list alone (one request), not kept."""

        status, data = self._json('GET', '/services?limit=100')
        if status != 200 or not isinstance(data, list):
            raise RenderError(f'Render answered HTTP {status} for the list of services')
        found = [s for s in (_service(item) for item in data[:100]) if s is not None]
        if not deploys:
            return found
        for service in found:
            status, deploys = self._json('GET', f'/services/{service.id}/deploys?limit=1')
            if status != 200 or not isinstance(deploys, list) or not deploys:
                continue
            item = deploys[0]
            deploy = item.get('deploy') if isinstance(item, dict) and isinstance(item.get('deploy'), dict) else item
            if not isinstance(deploy, dict):
                continue
            service.deploy_status = _text(deploy.get('status'), 40)
            service.deploy_at = _text(deploy.get('finishedAt') or deploy.get('createdAt'), 40)
            service.deploy_trigger = _text(deploy.get('trigger'), 40)
            commit = deploy.get('commit') if isinstance(deploy.get('commit'), dict) else {}
            service.deploy_commit = _text((commit.get('message') or '').split('\n')[0], 100)
        found.sort(key=lambda s: (not s.dannify, s.name.lower()))
        self._listed = (self.clock(), found)
        return found

    def services(self, fresh: bool = False) -> list[Service]:
        if not fresh and self._listed and self.clock() - self._listed[0] < LIST_FOR:
            return self._listed[1]
        return self.services_now()

    def find(self, sid: str, fresh: bool = True) -> Optional[Service]:
        """The service with this id, from a list asked of Render just now
        (or, without *fresh*, the kept one): never one the key cannot see."""

        if not SERVICE_ID.match(sid or ''):
            return None
        listed = self.services_now(deploys=False) if fresh else self.services()
        return next((s for s in listed if s.id == sid), None)

    def act(self, sid: str, action: str, refuse: Optional[Callable[[Service], str]] = None) -> tuple[Service, str]:
        """Suspend, resume or deploy again one service, checked to be in the
        list just now (and not refused by *refuse*, which says why not).
        The service, and what was done, plainly. RenderError when not."""

        if action not in ACTIONS:
            raise RenderError('unknown action')
        service = self.find(sid)
        if service is None:
            raise RenderError('that service is not in the workspace')
        why = refuse(service) if refuse else ''
        if why:
            raise RenderError(why)
        if action == 'redeploy':
            status, data = self._json('POST', f'/services/{service.id}/deploys', {'clearCache': 'do_not_clear'})
        else:
            status, data = self._json('POST', f'/services/{service.id}/{action}')
        self._listed = None
        if status not in (200, 201, 202, 204):
            message = _text(data.get('message'), 160) if isinstance(data, dict) else ''
            raise RenderError(f'Render answered HTTP {status}' + (f': {message}' if message else ''))
        log.info('render: %s %s (%s)', action, service.name, service.id)
        return service, {'suspend': 'Suspended', 'resume': 'Resumed', 'redeploy': 'Deploying again'}[action]
