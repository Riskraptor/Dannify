"""The site's frame and the pieces its pages are made of, as HTML from the
server.

Every value that did not come from this file goes through esc(). There is
no inline script and no inline style (the CSP allows neither): behaviour
comes from /static/app.js, looks from /static/style.css, and every page
works without the script, in a plainer way (the menu is CSS; a guided flow
shows all its steps one under the other).

The look: Dannify's own (its neutrals and its green), light or dark as the
device says (or as the owner picks in Settings). A sidebar on a computer,
tabs along the bottom on a phone. Each change is a short guided flow, one
decision per step, then a check-and-confirm page, then a plain result.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

from . import timefmt
from .livefile import LANGUAGES, PLATFORMS
from .words import TEMPLATES

Values = Mapping[str, list[str]]

# Set once by the site: {'style.css': (version, integrity), ...}
ASSETS: dict[str, tuple[str, str]] = {}


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def val(values: Optional[Values], name: str, default: str = '') -> str:
    if not values:
        return esc(default)
    found = values.get(name)
    if not found:
        return esc(default)
    return esc(found[0])


def chosen(values: Optional[Values], name: str, option: str, default: bool = False) -> bool:
    if not values or name not in values:
        return default
    return option in (values.get(name) or [])


def csrf_field(csrf: str) -> str:
    return f'<input type="hidden" name="csrf" value="{esc(csrf)}">'


# ---------------------------------------------------------------------------
# Icons: simple strokes, 24 by 24
# ---------------------------------------------------------------------------

ICONS = {
    'overview': '<path d="M3.5 10.5 12 3.5l8.5 7"/><path d="M5.5 9v10.5a1 1 0 0 0 1 1H10v-6h4v6h3.5a1 1 0 0 0 1-1V9"/>',
    'pause': '<circle cx="12" cy="12" r="9"/><path d="M10 9v6M14 9v6"/>',
    'play': '<path d="M8 5.5v13l10.5-6.5z"/>',
    'parts': '<rect x="2.5" y="7" width="19" height="10" rx="5"/><circle cx="16.5" cy="12" r="2.6"/>',
    'notice': '<path d="M4 10v4a1 1 0 0 0 1 1h2.5l6.5 4V5L7.5 9H5a1 1 0 0 0-1 1z"/><path d="M17.5 8.5a5 5 0 0 1 0 7"/>',
    'updates': '<circle cx="12" cy="12" r="9"/><path d="M12 16.5v-9M8.5 11 12 7.5l3.5 3.5"/>',
    'lease': '<path d="M6.5 3h11M6.5 21h11"/><path d="M7.5 3v2.5a4.5 4.5 0 0 0 9 0V3M7.5 21v-2.5a4.5 4.5 0 0 1 9 0V21"/>',
    'timeline': '<rect x="3" y="4.5" width="18" height="16.5" rx="3"/><path d="M3 9.5h18M8 2.5v4M16 2.5v4M7 13.5h6M10.5 17h6.5"/>',
    'history': '<path d="M3.5 12a8.5 8.5 0 1 0 2.7-6.2L3.5 8.3"/><path d="M3.5 3.5v4.8h4.8"/><path d="M12 7.5v4.7l3 2"/>',
    'account': '<path d="M12 3 4.5 6v5.6c0 4.4 3.2 8.2 7.5 9.4 4.3-1.2 7.5-5 7.5-9.4V6z"/><path d="m9 12 2.2 2.2L15.5 10"/>',
    'settings': '<path d="M4 6.5h9M17 6.5h3M4 12h3M11 12h9M4 17.5h11M19 17.5h1"/><circle cx="15" cy="6.5" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="17.5" r="2"/>',
    'activity': '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
    'signout': '<path d="M14.5 4H18a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3.5"/><path d="M10 16.5 5.5 12 10 7.5M5.5 12H15"/>',
    'menu': '<path d="M4 7h16M4 12h16M4 17h16"/>',
    'more': '<circle cx="5.5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="18.5" cy="12" r="1.6"/>',
    'close': '<path d="M6 6l12 12M18 6 6 18"/>',
    'panel': '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M15 4v16"/>',
    'check': '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    'alert': '<path d="M12 3.5 2.5 20h19z"/><path d="M12 10v4.5M12 17.2v.3"/>',
    'info': '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.8v.3"/>',
    'bolt': '<path d="M13 2.5 4.5 13.5H11l-1 8 8.5-11H12z"/>',
    'sparkles': '<path d="M11 3.5l1.7 4.3 4.3 1.7-4.3 1.7L11 15.5l-1.7-4.3L5 9.5l4.3-1.7z"/><path d="M18 14.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"/>',
    'key': '<circle cx="8" cy="15" r="4"/><path d="m11 12 8.5-8.5M16.5 6.5l2.5 2.5M14 9l2 2"/>',
    'lock': '<rect x="4.5" y="10.5" width="15" height="10.5" rx="2.5"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
    'unlock': '<rect x="4.5" y="10.5" width="15" height="10.5" rx="2.5"/><path d="M8 10.5V7.5a4 4 0 0 1 7.6-1.7"/>',
    'devices': '<rect x="2.5" y="4.5" width="13.5" height="10" rx="2"/><path d="M6.5 18.5h5.5"/><rect x="17.5" y="8" width="4.5" height="12" rx="1.5"/>',
    'globe': '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3.2 3 14.8 0 18M12 3c-3 3.2-3 14.8 0 18"/>',
    'download': '<path d="M12 4v11M7.5 10.5 12 15l4.5-4.5M5 20h14"/>',
    'upload': '<path d="M12 15V4M7.5 8.5 12 4l4.5 4.5M5 20h14"/>',
    'refresh': '<path d="M20 12a8 8 0 1 1-2.3-5.6L20 8.5"/><path d="M20 3.5v5h-5"/>',
    'app': '<rect x="8.5" y="8.5" width="12" height="12" rx="2.5"/><path d="M15.5 8.5V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7.5a2 2 0 0 0 2 2h2.5"/>',
    'relay': '<circle cx="12" cy="12" r="2"/><path d="M8.2 8.2a5.4 5.4 0 0 0 0 7.6M15.8 8.2a5.4 5.4 0 0 1 0 7.6M5.3 5.3a9.5 9.5 0 0 0 0 13.4M18.7 5.3a9.5 9.5 0 0 1 0 13.4"/>',
    'file': '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>',
    'users': '<circle cx="9" cy="8" r="3.5"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M21 20c0-2.6-1.6-4.8-4-5.6"/>',
    'user': '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"/>',
    'restore': '<path d="M4 12a8 8 0 1 0 2.3-5.6L4 8.5"/><path d="M4 3.5v5h5"/>',
    'chart': '<path d="M5 20V11M12 20V4.5M19 20v-7"/>',
    'wave': '<path d="M3 12h2M7 8v8M11 5v14M15 9v6M19 7v10M21 12h0"/>',
    'search': '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.4-4.4"/>',
    'quote': '<path d="M5 8h14M5 12h14M5 16h9"/>',
    'link': '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    'share': '<circle cx="18" cy="5.5" r="2.5"/><circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="18.5" r="2.5"/><path d="m8.2 10.8 7.6-4.1M8.2 13.2l7.6 4.1"/>',
    'flag': '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
    'calendar': '<rect x="3" y="4.5" width="18" height="16.5" rx="3"/><path d="M3 9.5h18M8 2.5v4M16 2.5v4M12 13v5M9.5 15.5h5"/>',
    'mirror': '<path d="M12 3v18"/><path d="M8.5 7 4 12l4.5 5M15.5 7 20 12l-4.5 5"/>',
    'host': '<rect x="3.5" y="4" width="17" height="6.5" rx="2"/><rect x="3.5" y="13.5" width="17" height="6.5" rx="2"/><path d="M7.5 7.2h.1M7.5 16.7h.1"/>',
    'clock': '<circle cx="12" cy="12" r="9"/><path d="M12 7v5.2l3.3 2"/>',
    'gauge': '<path d="M4.2 17.5a8.5 8.5 0 1 1 15.6 0"/><path d="m12 13.5 4-4.5"/><circle cx="12" cy="13.5" r="1.3"/><path d="M7.5 8.6 8.6 9.7M12 6v1.5M16.5 8.6l-1.1 1.1"/>',
    'mic': '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
    'target': '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r="1"/>',
    'cloud': '<path d="M7 18.5h10a4 4 0 0 0 .6-7.95A6 6 0 0 0 6.2 9.6 4.5 4.5 0 0 0 7 18.5z"/>',
    'qr': '<rect x="3.5" y="3.5" width="6.5" height="6.5" rx="1"/><rect x="14" y="3.5" width="6.5" height="6.5" rx="1"/><rect x="3.5" y="14" width="6.5" height="6.5" rx="1"/><path d="M14 14h2.5v2.5H14zM18 18h2.5v2.5H18zM14 18.5v2M18.5 14h2"/>',
    'arrow': '<path d="M5 12h14M13 6l6 6-6 6"/>',
    'back': '<path d="M19 12H5M11 6l-6 6 6 6"/>',
    'chevron': '<path d="m9 6 6 6-6 6"/>',
    'inbox': '<path d="M3.5 13.5 6 5.5a1.5 1.5 0 0 1 1.4-1h9.2a1.5 1.5 0 0 1 1.4 1l2.5 8"/><path d="M3.5 13.5V18a1.5 1.5 0 0 0 1.5 1.5h14a1.5 1.5 0 0 0 1.5-1.5v-4.5H16l-1.5 2.5h-5L8 13.5z"/>',
    'tag': '<path d="M3.5 12.5V4.5a1 1 0 0 1 1-1h8l8 8-9 9z"/><circle cx="8.5" cy="8.5" r="1.5"/>',
}


def icon(name: str, cls: str = '') -> str:
    paths = ICONS.get(name, ICONS['info'])
    extra = f' {cls}' if cls else ''
    return (f'<svg class="i{extra}" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" '
            f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{paths}</svg>')


# ---------------------------------------------------------------------------
# The frame
# ---------------------------------------------------------------------------

CURRENT = ' aria-current="page"'

# The menu: plain names, grouped by what the owner wants to do.
NAV = (
    ('', (
        ('/', 'Home', 'overview'),
    )),
    ('Control the apps', (
        ('/pause', 'Pause apps', 'pause'),
        ('/parts', 'Switch parts off', 'parts'),
        ('/notice', 'Announcements', 'notice'),
        ('/updates', 'Updates', 'updates'),
    )),
    ('To review', (
        ('/lyrics', 'Lyrics', 'mic'),
    )),
    ('Over time', (
        ('/timeline', 'Plans & timeline', 'timeline'),
        ('/history', 'History', 'history'),
    )),
    ('Rules', (
        ('/limits', 'Room limits', 'gauge'),
        ('/lease', 'Offline time', 'lease'),
    )),
    ('Behind the scenes', (
        ('/services', 'Servers', 'cloud'),
    )),
    ('You', (
        ('/account', 'Security', 'account'),
        ('/settings', 'Settings', 'settings'),
    )),
)

# Along the bottom on a phone; "More" opens the whole menu.
TABS = (
    ('/', 'Home', 'overview'),
    ('/pause', 'Pause', 'pause'),
    ('/lyrics', 'Lyrics', 'mic'),
    ('/history', 'History', 'history'),
)


@dataclass
class Ctx:
    """What every owner page needs to know."""

    csrf: str
    now: float
    tz: str
    here: str = ''
    toasts: list[tuple[str, str]] = field(default_factory=list)
    status: str = 'running'  # running | paused | scheduled
    status_until: Optional[float] = None
    user: str = ''
    session_ends: float = 0.0
    motion: str = 'auto'
    banner: str = ''
    theme: str = 'auto'  # auto | light | dark
    lyrics_waiting: int = 0

    def both(self, ts: float) -> str:
        return timefmt.both(ts, self.tz, self.now)

    def stamp(self, ts: float) -> str:
        return timefmt.stamp(ts, self.tz, self.now)


def _asset(name: str) -> tuple[str, str]:
    version, integrity = ASSETS.get(name, ('0', ''))
    return f'/static/{name}?v={version}', integrity


# The page's own colour behind the browser's bars, light and dark.
THEME_COLOURS = {'light': '#eceef1', 'dark': '#08080a'}


def _head(title: str, motion: str = 'auto', theme: str = 'auto') -> str:
    css, css_sri = _asset('style.css')
    js, js_sri = _asset('app.js')
    css_i = f' integrity="{esc(css_sri)}"' if css_sri else ''
    js_i = f' integrity="{esc(js_sri)}"' if js_sri else ''
    theme = theme if theme in ('light', 'dark') else 'auto'
    if theme == 'auto':
        scheme = 'light dark'
        colours = ''.join(f'<meta name="theme-color" media="(prefers-color-scheme: {k})" content="{v}">'
                          for k, v in THEME_COLOURS.items())
    else:
        scheme = theme
        colours = f'<meta name="theme-color" content="{THEME_COLOURS[theme]}">'
    return f'''<!doctype html>
<html lang="en" class="no-js" data-motion="{esc(motion)}" data-theme="{theme}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer">
<meta name="color-scheme" content="{scheme}">
{colours}
<title>{esc(title)} · Dannify control</title>
<link rel="icon" href="/static/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{css}"{css_i}>
<script src="{js}"{js_i} defer></script>
</head>'''


def toasts(items: Iterable[tuple[str, str]]) -> str:
    out = ''.join(
        f'<div class="toast {esc(kind)}" role="status">{icon("check" if kind == "ok" else "alert" if kind in ("bad", "warn") else "info")}'
        f'<span>{esc(text)}</span><button type="button" class="toast-x" data-dismiss aria-label="Close">{icon("close")}</button></div>'
        for kind, text in items if text
    )
    return f'<div class="toasts" aria-live="polite">{out}</div>'


def status_pill(ctx: Ctx) -> str:
    if ctx.status == 'paused':
        extra = ''
        if ctx.status_until:
            extra = f' <span class="cd-wrap">· ends {countdown(ctx.status_until, ctx.now)}</span>'
        return f'<a class="pill bad status" href="/pause" data-live="status">{icon("pause")}<span>Apps paused</span>{extra}</a>'
    if ctx.status == 'scheduled':
        extra = f' <span class="cd-wrap">· {countdown(ctx.status_until, ctx.now)}</span>' if ctx.status_until else ''
        return f'<a class="pill warn status" href="/pause" data-live="status">{icon("clock")}<span>Pause set</span>{extra}</a>'
    return f'<a class="pill ok status" href="/" data-live="status"><i class="dot live" aria-hidden="true"></i><span>All running</span></a>'


def _badge(href: str, ctx: Ctx) -> str:
    if href == '/lyrics' and ctx.lyrics_waiting:
        n = ctx.lyrics_waiting
        return f'<span class="badge" title="{n} waiting for you">{n if n < 100 else "99+"}</span>'
    return ''


def brand(big: bool = False) -> str:
    return (f'<a class="brand{" big" if big else ""}" href="/"><span class="mark" aria-hidden="true">D</span>'
            f'<span class="brand-text"><b>Dannify</b><small>Owner control</small></span></a>')


def layout(ctx: Ctx, title: str, body: str, *, panel: str = '', panel_title: str = 'Good to know', lead: str = '',
           actions: str = '') -> str:
    """The page: the menu (a sidebar, or tabs and a sheet on a phone), the
    title, the page itself, and *panel* (help) folded away at its end."""

    groups = []
    for group, links in NAV:
        items = ''.join(
            f'<a class="nav-link" href="{href}"{CURRENT if href == ctx.here else ""}>'
            f'{icon(name)}<span>{esc(label)}</span>{_badge(href, ctx)}</a>'
            for href, label, name in links
        )
        heading = f'<p class="nav-title">{esc(group)}</p>' if group else ''
        groups.append(f'<div class="nav-group">{heading}{items}</div>')
    ends = ''
    if ctx.session_ends:
        ends = f'<small>Signed in · ends {countdown(ctx.session_ends, ctx.now)}</small>'
    clock = (f'<span class="clock" data-clock data-tz="{esc(ctx.tz)}" title="Your time zone and UTC">'
             f'<b>{esc(timefmt.clock(ctx.now, ctx.tz))}</b> {esc(timefmt.abbrev(ctx.now, ctx.tz))}'
             f'{"" if ctx.tz == "UTC" else f" <span>· {esc(timefmt.clock(ctx.now, "UTC"))} UTC</span>"}</span>')
    side = f'''<aside class="side" id="side" aria-label="Main">
<div class="side-top">{brand()}
<label for="nav-toggle" class="icon-btn side-close" aria-label="Close the menu">{icon("close")}</label>
</div>
<nav class="nav" aria-label="Pages">{"".join(groups)}</nav>
<div class="side-foot">
<div class="who"><span class="avatar" aria-hidden="true">{esc((ctx.user or "?")[:1].upper())}</span><div><b>{esc(ctx.user)}</b>{ends}</div></div>
<form method="post" action="/signout">{csrf_field(ctx.csrf)}<button class="btn quiet small full">{icon("signout")}<span>Sign out</span></button></form>
</div>
</aside>'''
    tabs = ''.join(
        f'<a class="tab-link" href="{href}"{CURRENT if href == ctx.here else ""}>{icon(name)}<span>{esc(label)}</span>{_badge(href, ctx)}</a>'
        for href, label, name in TABS
    )
    here_in_tabs = any(href == ctx.here for href, _, _ in TABS)
    more = (f'<label for="nav-toggle" class="tab-link more{"" if here_in_tabs or not ctx.here else " on"}">'
            f'{icon("menu")}<span>More</span></label>')
    banner = f'<div class="banner" role="alert">{icon("alert")}<span>{esc(ctx.banner)}</span></div>' if ctx.banner else ''
    lead_html = f'<p class="lead">{lead}</p>' if lead else ''
    help_html = ''
    if panel:
        help_html = (f'<details class="help"><summary>{icon("info")}<span>{esc(panel_title)}</span></summary>'
                     f'<div class="help-body">{panel}</div></details>')
    return f'''{_head(title, ctx.motion, ctx.theme)}
<body class="app">
<input type="checkbox" id="nav-toggle" class="toggle" aria-hidden="true" tabindex="-1">
<a class="skip" href="#main">Skip to the page</a>
<div class="shell">
{side}
<label for="nav-toggle" class="scrim" aria-hidden="true"></label>
<div class="main-col">
<header class="topbar">
<a class="mark small" href="/" aria-label="Home">D</a>
<h1 class="page-title">{esc(title)}</h1>
<div class="top-actions">{actions}{clock}{status_pill(ctx)}</div>
</header>
<main id="main" class="main" tabindex="-1">
{banner}{lead_html}
{body}
{help_html}
</main>
</div>
</div>
<nav class="tabbar" aria-label="Main pages">{tabs}{more}</nav>
{toasts(ctx.toasts)}
<div class="busy" id="busy" hidden><div class="busy-card"><div class="spinner" aria-hidden="true"></div><ol class="busy-steps"></ol></div></div>
</body>
</html>
'''


def plain_layout(title: str, body: str) -> str:
    """Signing in and the pages before it: no menu."""

    return f'''{_head(title)}
<body class="plain">
<main class="plain-main" id="main">
{brand(big=True)}
{body}
</main>
</body>
</html>
'''


# ---------------------------------------------------------------------------
# Small pieces
# ---------------------------------------------------------------------------


def pill(text: str, kind: str = 'info', *, pulse: bool = False, name: str = '') -> str:
    mark = icon(name) if name else '<i class="dot" aria-hidden="true"></i>'
    return f'<span class="pill {esc(kind)}{" pulse" if pulse else ""}">{mark}<span>{esc(text)}</span></span>'


def countdown(ts: float, now: float) -> str:
    """'in 2 h 14 min', kept counting by the script."""

    return (f'<time class="cd" datetime="{timefmt.iso(ts)}" data-ts="{int(ts)}">'
            f'{esc(timefmt.relative(ts, now))}</time>')


def moment(ts: float, ctx: Ctx, *, relative: bool = True) -> str:
    """'Today 18:00 EAT · 15:00 UTC (in 2 h)', as a <time>."""

    rel = f' <span class="rel">({countdown(ts, ctx.now)})</span>' if relative else ''
    return f'<time class="when" datetime="{timefmt.iso(ts)}">{esc(ctx.both(ts))}</time>{rel}'


def card(title: str, body: str, *, name: str = '', link: str = '', link_text: str = 'Open', cls: str = '',
         extra_head: str = '', ident: str = '', sub: str = '') -> str:
    more = f'<a class="more" href="{esc(link)}">{esc(link_text)}{icon("chevron")}</a>' if link else ''
    mark = f'<span class="card-icon">{icon(name)}</span>' if name else ''
    ident_attr = f' id="{esc(ident)}"' if ident else ''
    sub_html = f'<p class="card-sub">{sub}</p>' if sub else ''
    return (f'<section class="card {esc(cls)}"{ident_attr}><div class="card-head">{mark}<div class="card-titles"><h2>{esc(title)}</h2>'
            f'{sub_html}</div>{extra_head}{more}</div><div class="card-body">{body}</div></section>')


def section(title: str, body: str, *, sub: str = '', cls: str = '') -> str:
    """A heading over a group of cards."""

    sub_html = f'<p>{sub}</p>' if sub else ''
    return f'<section class="block {esc(cls)}"><div class="block-head"><h2>{esc(title)}</h2>{sub_html}</div>{body}</section>'


def empty(title: str, text: str = '', *, name: str = 'check', action: str = '') -> str:
    """A calm empty state: nothing to do here."""

    words = f'<p>{text}</p>' if text else ''
    return f'<div class="empty"><span class="empty-i">{icon(name)}</span><b>{esc(title)}</b>{words}{action}</div>'


def tile_inner(label: str, value: str, *, sub: str = '', name: str = 'info') -> str:
    return (f'<span class="tile-i">{icon(name)}</span><span class="tile-l">{esc(label)}</span>'
            f'<span class="tile-v">{value}</span>' + (f'<span class="tile-s">{sub}</span>' if sub else ''))


def tile(label: str, value: str, *, sub: str = '', name: str = 'info', kind: str = '', href: str = '',
         refresh: str = '', every: int = 30) -> str:
    """One of the friendly status cards at the top of the home page (*value*
    and *sub* are HTML)."""

    inner = tile_inner(label, value, sub=sub, name=name)
    if refresh:
        inner = f'<span class="tile-in" data-refresh="{esc(refresh)}" data-every="{every}">{inner}</span>'
    tag = 'a' if href else 'div'
    link = f' href="{esc(href)}"' if href else ''
    return f'<{tag} class="stat {esc(kind)}"{link}>{inner}</{tag}>'


def error_box(text: str) -> str:
    return f'<div class="note bad" role="alert">{icon("alert")}<p>{esc(text)}</p></div>' if text else ''


def note(text: str, kind: str = 'info', *, raw: bool = False) -> str:
    inner = text if raw else esc(text)
    name = {'ok': 'check', 'bad': 'alert', 'warn': 'alert'}.get(kind, 'info')
    return f'<div class="note {esc(kind)}">{icon(name)}<p>{inner}</p></div>'


def warn_list(items: list[str]) -> str:
    if not items:
        return ''
    return '<ul class="note warn list" role="alert">' + ''.join(f'<li>{icon("alert")}<span>{esc(w)}</span></li>' for w in items) + '</ul>'


def skeleton(name: str, lines: int = 3) -> str:
    bars = ''.join('<i class="sk-line"></i>' for _ in range(lines))
    return (f'<div class="skeleton" data-fragment="{esc(name)}" aria-busy="true">{bars}'
            f'<p class="sk-note">Still asking… <a href="?">Reload</a> to see it.</p></div>')


def kv(rows: Iterable[tuple[str, str]], *, raw: bool = True) -> str:
    out = ''.join(f'<div class="kv-row"><dt>{esc(k)}</dt><dd>{v if raw else esc(v)}</dd></div>' for k, v in rows)
    return f'<dl class="kv">{out}</dl>'


def tech(title: str, body: str, *, open_: bool = False) -> str:
    """Details a developer would want, folded away."""

    return (f'<details class="tech"{" open" if open_ else ""}><summary>{icon("settings")}<span>{esc(title)}</span></summary>'
            f'<div class="tech-body">{body}</div></details>')


# ---------------------------------------------------------------------------
# Guided flows: one decision per step
# ---------------------------------------------------------------------------

DONE_STEPS = ('Check & confirm', 'Done')


def stepper(labels: Iterable[str], current: int, *, goto: bool = False, finished: bool = False) -> str:
    """Numbered steps, those before *current* ticked (and *current* too
    when the whole thing is *finished*)."""

    items = []
    for i, label in enumerate(labels):
        state = 'done' if i < current else 'on' if i == current else ''
        if finished and i == current:
            state = 'on done'
        mark = icon('check') if i < current or 'done' in state else str(i + 1)
        jump = f' data-goto="{i}"' if goto else ''
        here = ' aria-current="step"' if i == current else ''
        items.append(f'<li class="{state}"{jump}{here}><span class="st-n">{mark}</span><span class="st-t">{esc(label)}</span></li>')
    return f'<ol class="stepper">{"".join(items)}</ol>'


def flow(steps: list[tuple[str, str, str]], *, finish: str, finish_icon: str = 'arrow', danger: bool = False,
         foot: str = 'Nothing goes out yet: next you check it all, then confirm with a code.') -> str:
    """A form's fields as a short guided flow. Each step: (title, hint (HTML),
    fields (HTML)). With the script, one step at a time with Back and Next;
    without it, every step one under the other. The last step's button sends
    the form, to the check-and-confirm page."""

    uid = _next_uid()
    total = len(steps)
    labels = [title for title, _, _ in steps] + list(DONE_STEPS)
    head = stepper(labels, 0, goto=True)
    sections = []
    for i, (title, hint, body) in enumerate(steps):
        last = i == total - 1
        back = (f'<button type="button" class="btn quiet" data-back>{icon("back")}<span>Back</span></button>' if i else '')
        if last:
            nxt = (f'<button class="btn {"danger" if danger else "primary"} big" data-busy>'
                   f'<span>{esc(finish)}</span>{icon(finish_icon)}</button>')
        else:
            nxt = f'<button type="button" class="btn primary big" data-next><span>Next</span>{icon("arrow")}</button>'
        hint_html = f'<p class="fs-hint">{hint}</p>' if hint else ''
        foot_html = f'<p class="hint fs-foot">{esc(foot)}</p>' if last and foot else ''
        sections.append(
            f'<section class="flow-step{" on" if i == 0 else ""}" data-step="{i}" aria-labelledby="fs{uid}-{i}">'
            f'<header class="fs-head"><p class="fs-count">Step {i + 1} of {total + 1}</p>'
            f'<h2 id="fs{uid}-{i}">{esc(title)}</h2>{hint_html}</header>'
            f'<div class="fs-body">{body}</div>'
            f'<div class="fs-nav">{back}{nxt}</div>{foot_html}</section>'
        )
    return f'<div class="flow" data-flow>{head}{"".join(sections)}</div>'


# ---------------------------------------------------------------------------
# Form pieces
# ---------------------------------------------------------------------------


def stepup(*, label: str = 'A new code from your authenticator app', button: str = 'Confirm', danger: bool = False,
           autofocus: bool = False, buttons: str = '') -> str:
    """The fresh code every account change and every publish needs (or a
    recovery code instead). *buttons*: several, instead of the one."""

    focus = ' autofocus' if autofocus else ''
    action = (f'<div class="row-btns">{buttons}</div>' if buttons else
              f'<button class="btn {"danger" if danger else "primary"} big" data-busy>{esc(button)}</button>')
    return f'''<div class="stepup">
<label class="field"><span class="label">{icon("key")} {esc(label)}</span>
<input class="code-input" name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9 ]{{6,7}}" maxlength="7" placeholder="123 456"{focus}></label>
<details class="recovery"><summary>No phone? Use a recovery code</summary>
<label class="field"><span class="label">Recovery code</span><input name="recovery" autocomplete="off" autocapitalize="characters" spellcheck="false" maxlength="40" placeholder="1-ABCD-EFGH-JKMN"></label>
<p class="hint">Each recovery code works once.</p></details>
<p class="hint">Each code works once: if you just used one, wait for the next.</p>
{action}
</div>'''


def seg(name: str, options: list[tuple[str, str]], current: str, *, cls: str = '') -> str:
    """Radio buttons that look like a segmented control."""

    items = ''.join(
        f'<label class="seg-item"><input type="radio" name="{esc(name)}" value="{esc(value)}"'
        f'{" checked" if value == current else ""}><span>{esc(text)}</span></label>'
        for value, text in options
    )
    return f'<div class="seg {esc(cls)}" role="radiogroup">{items}</div>'


def chips(name: str, options: list[tuple[str, str]], current: str) -> str:
    items = ''.join(
        f'<label class="chip"><input type="radio" name="{esc(name)}" value="{esc(value)}"'
        f'{" checked" if value == current else ""}><span>{esc(text)}</span></label>'
        for value, text in options
    )
    return f'<div class="chips">{items}</div>'


_uid = [0]


def _next_uid() -> int:
    _uid[0] = (_uid[0] + 1) % 1_000_000
    return _uid[0]


def lang_fields(prefix: str, values: Optional[Values], label: str, *, required: bool = False, rows: int = 3,
                group: str = '', defaults: Optional[dict[str, str]] = None, preview: str = '', legend: bool = True) -> str:
    """The same words in the app's six languages, as tabs (CSS only), with
    ready-made words to start from."""

    uid = _next_uid()
    radios = ''.join(
        f'<input type="radio" class="lt-r" name="_lt{uid}" id="lt{uid}-{code}"{" checked" if i == 0 else ""}>'
        for i, code in enumerate(LANGUAGES)
    )
    labels = ''.join(
        f'<label for="lt{uid}-{code}" data-lang="{code}">{esc(code.upper())}<span class="lt-dot" aria-hidden="true"></span></label>'
        for code in LANGUAGES
    )
    panels = ''
    preview_attr = f' data-preview="{esc(preview)}"' if preview else ''
    for code, name in LANGUAGES.items():
        req = ' required' if required and code == 'en' else ''
        value = val(values, f'{prefix}_{code}', (defaults or {}).get(code, '') if not values else '')
        if values is not None and not values.get(f'{prefix}_{code}') and defaults:
            value = esc(defaults.get(code, ''))
        panels += (
            f'<div class="lt-panel" data-lang="{code}"><label class="field"><span class="label">{esc(name)}'
            f'{" (everyone else sees this)" if code == "en" else ""}</span>'
            f'<textarea name="{prefix}_{code}" rows="{rows}" maxlength="500" lang="{code}"{req} data-words="{esc(prefix)}"'
            f'{preview_attr}>{value}</textarea></label></div>'
        )
    templates = ''
    if group in TEMPLATES:
        buttons = ''.join(
            f'<button type="submit" class="chip tmpl" name="template" value="{esc(group)}:{esc(t.key)}" formnovalidate '
            f'data-fill="{esc(prefix)}" ' + ' '.join(f'data-t-{c}="{esc(text)}"' for c, text in t.text.items()) +
            f'>{icon("sparkles")}<span>{esc(t.title)}</span></button>'
            for t in TEMPLATES[group]
        )
        templates = f'<div class="tmpl-row"><span class="hint">Start from ready words (all six languages):</span><div class="chips">{buttons}</div></div>'
    legend_html = f'<legend>{esc(label)}</legend>' if legend else f'<legend class="visually-hidden">{esc(label)}</legend>'
    return f'''<fieldset class="langs">
{legend_html}
{templates}
{radios}
<div class="lt-tabs" role="tablist">{labels}</div>
<div class="lt-panels">{panels}</div>
<p class="hint">Write English at least: it is what people see when their language is not written here.</p>
</fieldset>'''


def platform_fields(values: Optional[Values], legend: str = 'Only on') -> str:
    boxes = ''.join(
        f'<label class="chip"><input type="checkbox" name="platforms" value="{code}"'
        f'{" checked" if chosen(values, "platforms", code) else ""}><span>{esc(name)}</span></label>'
        for code, name in PLATFORMS.items()
    )
    return f'<fieldset class="sub"><legend>{esc(legend)}</legend><div class="chips">{boxes}</div><p class="hint">None ticked is every platform.</p></fieldset>'


def version_list(releases: Optional[list[dict[str, Any]]], ident: str) -> str:
    if not releases:
        return ''
    options = ''.join(
        f'<option value="{esc(str(r["tag_name"]).lstrip("vV"))}">{esc(r.get("published_at", "")[:10])}'
        f'{" (pre-release)" if r.get("prerelease") else ""}</option>'
        for r in releases
    )
    return f'<datalist id="{esc(ident)}">{options}</datalist>'


def version_range(values: Optional[Values], releases: Optional[list[dict[str, Any]]] = None) -> str:
    uid = _next_uid()
    lst = version_list(releases, f'rel{uid}')
    attr = f' list="rel{uid}"' if lst else ''
    return (
        f'<fieldset class="sub"><legend>Only these versions</legend><div class="row">'
        f'<label class="field"><span class="label">From</span><input name="from" maxlength="40" value="{val(values, "from")}" placeholder="any"{attr}></label>'
        f'<label class="field"><span class="label">To</span><input name="to" maxlength="40" value="{val(values, "to")}" placeholder="any"{attr}></label>'
        f'</div>{lst}<p class="hint">Both ends included.</p></fieldset>'
    )


SHARE_PRESETS = (('100', 'Every app'), ('1', '1%'), ('5', '5%'), ('10', '10%'), ('25', '25%'), ('50', '50%'))


def target_fields(values: Optional[Values], *, key_words: str, more: str = '') -> str:
    """Some apps only, from 5.0: a steady share of them, or the ones
    named by their install ids."""

    picked = (values.get('share') or ['100'])[0] if values else '100'
    picked = picked if picked in [v for v, _ in SHARE_PRESETS] + ['other'] else '100'
    number = (values.get('share_n') or [''])[0] if values else ''
    if not (number.isdigit() and 1 <= int(number) <= 100):
        number = picked if picked not in ('other', '100') else '10'
    shares = ''.join(
        f'<label class="chip"><input type="radio" name="share" value="{v}"{" checked" if v == picked else ""}>'
        f'<span>{esc(t)}</span></label>'
        for v, t in SHARE_PRESETS + (('other', 'Other…'),)
    )
    return f'''<fieldset class="sub share" data-share>
<legend>{icon("target")} A share of apps</legend>
<div class="chips">{shares}</div>
<div class="share-slider"><input type="range" name="share_n" min="1" max="100" step="1" value="{esc(number)}" aria-label="The share of apps, out of a hundred">
<output class="share-out" data-share-out>{esc(number)}%</output></div>
<p class="hint">A steady share: each app works out for itself whether it is in it, from its own random install id and {esc(key_words)}. So it is the same apps every time, and raising the share keeps them and adds more: 1%, then 10%, then every app. {esc(more)}No list is sent and no one is tracked.</p>
</fieldset>
<fieldset class="sub">
<legend>{icon("devices")} Only these devices</legend>
<label class="field"><span class="label">Install ids, one per line</span>
<textarea name="devices" rows="3" maxlength="16000" spellcheck="false" autocapitalize="none" autocomplete="off" class="mono" placeholder="3f9c0d1e5a7b4c2d8e6f1a0b9c8d7e6f">{val(values, "devices")}</textarea></label>
<p class="hint">An install id is 32 characters, 0 to 9 and a to f, made at random when Dannify is installed: it names an app, not a person. At most 200. A share or devices, not both.</p>
</fieldset>
<p class="hint">Only apps from 5.0 know their install id: with a share or devices, older apps are left out entirely.</p>'''


def scope_fields(values: Optional[Values], releases: Optional[list[dict[str, Any]]] = None, *,
                 target: str = '', target_more: str = '') -> str:
    """Platforms and versions; with *target* (what an app's share is
    worked out from, in words), a share of apps and devices too."""

    picked = values and (values.get('platforms') or (values.get('from') or [''])[0] or (values.get('to') or [''])[0]
                         or (values.get('share') or ['100'])[0] != '100' or (values.get('devices') or [''])[0].strip())
    open_ = ' open' if picked else ''
    what = 'by platform, version, a share or devices' if target else 'by platform or version'
    more = target_fields(values, key_words=target, more=target_more) if target else ''
    return (f'<div class="who-all">{icon("globe")}<div><b>Every app, everywhere</b>'
            f'<span>That is what happens unless you choose some below.</span></div></div>'
            f'<details class="more-box"{open_}><summary>{icon("devices")} Only some apps ({what})</summary>'
            f'<div class="stack">{platform_fields(values)}{version_range(values, releases)}{more}</div></details>')


def limit_field(name: str, spec: dict[str, Any], values: Optional[Values], current: Optional[int]) -> str:
    """One of the owner's limits: built in, a ready-made value, or typed
    (a number and a unit)."""

    from .describe import limit_value

    default = spec['default']
    in_bytes = spec['unit'] == 'bytes'
    if values is not None:
        picked = (values.get(name) or ['default'])[0]
        number, unit = (values.get(f'{name}_n') or [''])[0], (values.get(f'{name}_unit') or [''])[0]
    else:
        number, unit = '', ''
        if current is None or current == default:
            picked = 'default'
        elif current in spec['presets']:
            picked = str(current)
        else:
            picked = 'custom'
            if in_bytes:
                unit = 'MB' if current >= 1_000_000 else 'KB'
                number = f'{current / (1_000_000 if unit == "MB" else 1000):.3f}'.rstrip('0').rstrip('.')
            else:
                unit = 'h' if current % 3600 == 0 else 'min' if current % 60 == 0 else 's'
                number = str(current // {'h': 3600, 'min': 60, 's': 1}[unit])
    options = [('default', f'{limit_value(name, p)} (built in)') if p == default else (str(p), limit_value(name, p))
               for p in sorted(set(spec['presets']) | {default})]
    options.append(('custom', 'Other…'))
    chips_html = ''.join(
        f'<label class="chip"><input type="radio" name="{esc(name)}" value="{esc(v)}"{" checked" if v == picked else ""}>'
        f'<span>{esc(t)}</span></label>' for v, t in options
    )
    units = (('KB', 'KB'), ('MB', 'MB')) if in_bytes else (('s', 'seconds'), ('min', 'minutes'), ('h', 'hours'))
    unit = unit or ('MB' if in_bytes else 'min')
    unit_html = ''.join(f'<option value="{u}"{" selected" if u == unit else ""}>{esc(w)}</option>' for u, w in units)
    now = limit_value(name, current if current is not None else default)
    return f'''<fieldset class="limit" id="limit-{esc(name)}">
<legend>{esc(spec["label"])}</legend>
<p class="hint">{esc(spec["what"])}</p>
<div class="chips">{chips_html}</div>
<div class="row l-custom"><label class="field"><span class="label">How much</span><input name="{esc(name)}_n" inputmode="decimal" maxlength="12" value="{esc(number)}"></label>
<label class="field"><span class="label">Of</span><select name="{esc(name)}_unit">{unit_html}</select></label></div>
<p class="hint">Now: {esc(now)}. Between {esc(limit_value(name, spec["low"]))} and {esc(limit_value(name, spec["high"]))}.</p>
</fieldset>'''


def timing_fields(ctx: Ctx, values: Optional[Values], *, kind: str, allow_start: bool = True, can_plan: bool = True,
                  plan_why: str = '', end_label: str = 'Ends', legend: bool = True) -> str:
    """When it starts and when it ends, in the owner's time zone (UTC shown
    beside it), with ready-made lengths; and, for a start later on, what
    apps too old to wait for it should do."""

    from .livefile import FROM_SINCE

    start = (values.get('start') or ['now'])[0] if values else 'now'
    end = (values.get('end') or ['none'])[0] if values else 'none'
    if values and (values.get('hours') or [''])[0]:
        end = 'hours'
    length = (values.get('for') or ['1h'])[0] if values else '1h'
    soon = ctx.now + 3600
    start_default = timefmt.to_input(soon - soon % 900 + 900, ctx.tz)
    end_default = timefmt.to_input(soon - soon % 900 + 900 + 3600, ctx.tz)
    min_attr = timefmt.to_input(ctx.now, ctx.tz)
    zone_name = f'{ctx.tz} ({timefmt.abbrev(ctx.now, ctx.tz)}, {timefmt.offset(ctx.now, ctx.tz)})'
    since = FROM_SINCE.get(kind)
    # Copies before 4.18 show a notice whatever its versions say: leaving
    # them out is not a choice for a notice.
    limits = bool(since) and kind != 'notice'
    older_default = 'limit' if limits else ('plan' if can_plan else 'everyone')
    older = (values.get('older') or [older_default])[0] if values else older_default
    older_opts = []
    if limits:
        older_opts.append(('limit', f'Only apps from {since}', 'They wait for the start time. Older apps are left out of it entirely.'))
    older_opts.append(('everyone', 'Every app' if since else 'Show it to everyone now',
                       f'Apps older than {since} ignore the start time and act on it as soon as they get it.' if since
                       else 'No app waits for a notice’s start time yet: it shows as soon as apps get it.'))
    older_opts.append(('plan', 'Plan it: publish it at its time',
                       'Nothing goes out now. It waits in Plans & timeline, and the home page tells you when it is due; '
                       'you publish it then, with a fresh code. A calendar reminder is offered.' if can_plan else plan_why))
    older_html = ''.join(
        f'<label class="opt{"" if value != "plan" or can_plan else " disabled"}"><input type="radio" name="older" value="{value}"'
        f'{" checked" if value == older else ""}{"" if value != "plan" or can_plan else " disabled"}>'
        f'<span><b>{esc(title)}</b><small>{esc(text)}</small></span></label>'
        for value, title, text in older_opts
    )
    start_block = ''
    if allow_start:
        start_block = f'''<div class="t-row">
<span class="t-label">Starts</span>
{seg('start', [('now', 'Now'), ('at', 'At a time')], start, cls='t-start')}
<div class="t-when t-start-at">
<label class="field"><span class="label">Start ({esc(timefmt.abbrev(ctx.now, ctx.tz))})</span>
<input type="datetime-local" name="start_at" value="{val(values, "start_at", start_default)}" min="{min_attr}" data-utc></label>
<fieldset class="older"><legend>Apps too old to wait for a start time</legend>{older_html}</fieldset>
</div>
</div>'''
    presets = [(key, words) for key, (_, words) in timefmt.DURATIONS.items()] + [('custom', 'Other…')]
    units = ''.join(f'<option value="{u}"{" selected" if (values and (values.get("for_unit") or [""])[0] == u) else ""}>{esc(w)}</option>'
                    for u, (_, w) in timefmt.UNITS.items())
    hours_field = ''
    if end == 'hours':
        hours_field = f'<input type="hidden" name="hours" value="{val(values, "hours")}">'
    legend_html = (f'<legend>{icon("clock")} When</legend>' if legend else '<legend class="visually-hidden">When</legend>')
    return f'''<fieldset class="timing{"" if legend else " bare"}" data-timing>
{legend_html}
{start_block}
<div class="t-row">
<span class="t-label">{esc(end_label)}</span>
{seg('end', [('none', 'When I undo it'), ('for', 'After'), ('at', 'At a time')], 'none' if end == 'hours' else end, cls='t-end')}
<div class="t-when t-for">
{chips('for', presets, length)}
<div class="row t-custom"><label class="field"><span class="label">How many</span><input name="for_n" inputmode="decimal" maxlength="12" value="{val(values, "for_n")}" placeholder="90"></label>
<label class="field"><span class="label">Of</span><select name="for_unit">{units}</select></label></div>
</div>
<div class="t-when t-end-at"><label class="field"><span class="label">End ({esc(timefmt.abbrev(ctx.now, ctx.tz))})</span>
<input type="datetime-local" name="end_at" value="{val(values, "end_at", end_default)}" min="{min_attr}" data-utc></label></div>
{hours_field}
</div>
<p class="hint tz-note">{icon("globe")} Times are in {esc(zone_name)}. Now: {esc(ctx.both(ctx.now))}. <a href="/settings">Change the time zone</a></p>
</fieldset>'''


# ---------------------------------------------------------------------------
# What people see: the app's screens, roughly
# ---------------------------------------------------------------------------


def _text_in(text: Any, lang: str) -> str:
    if isinstance(text, dict):
        return str(text.get(lang) or text.get('en') or '')
    return str(text or '')


def pause_preview(text: Any, *, until: Optional[float] = None, now: float = 0.0, ident: str = 'pause') -> str:
    """The pause screen, roughly as a phone shows it."""

    langs = ''.join(
        f'<p class="pv-words" lang="{code}" data-pv-lang="{code}">{esc(_text_in(text, code) or "(the app’s own words)")}</p>'
        for code in LANGUAGES
    )
    back = f'<p class="pv-back">Back {countdown(until, now)}</p>' if until else '<p class="pv-back muted" data-pv-back></p>'
    return f'''<div class="phone" data-preview-of="{esc(ident)}" aria-label="What people see while paused">
<div class="phone-notch" aria-hidden="true"></div>
<div class="phone-screen pv-pause">
<span class="mark big" aria-hidden="true">D</span>
<p class="pv-title">Dannify is paused</p>
<div class="pv-langs">{langs}</div>
{back}
<span class="pv-btn">Check again</span>
</div>
</div>'''


def notice_preview(text: Any, ident: str = 'notice', *, link: Any = None, link_text: Any = None) -> str:
    from urllib.parse import urlsplit

    langs = ''.join(
        f'<span class="pv-words" lang="{code}" data-pv-lang="{code}">{esc(_text_in(text, code)) or "Your notice"}</span>'
        for code in LANGUAGES
    )
    host = ''
    if isinstance(link, str) and link.startswith('https://'):
        try:
            host = urlsplit(link).hostname or ''
        except ValueError:
            host = ''
    label = _text_in(link_text, 'en') or 'Open'
    shown = '' if host else ' hidden'
    link_html = (f'<span class="pv-link" data-pv-link{shown}>{icon("link")}<b>{esc(label)}</b>'
                 f'<small data-pv-host>{esc(host)}</small></span>')
    return f'''<div class="app-frame" data-preview-of="{esc(ident)}" aria-label="What people see">
<div class="app-bar" aria-hidden="true"><i></i><i></i><i></i></div>
<div class="app-body"><div class="app-lines" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
<div class="pv-toast">{icon("notice")}<div class="pv-langs">{langs}{link_html}</div></div></div>
</div>'''


def welcome_preview(text: Any, ident: str = 'welcome') -> str:
    langs = ''.join(
        f'<p class="pv-words" lang="{code}" data-pv-lang="{code}">{esc(_text_in(text, code))}</p>'
        for code in LANGUAGES
    )
    confetti = ''.join(f'<i class="cf c{i}"></i>' for i in range(12))
    return f'''<div class="phone" data-preview-of="{esc(ident)}" aria-label="The welcome back, roughly">
<div class="phone-notch" aria-hidden="true"></div>
<div class="phone-screen pv-welcome">
<div class="confetti" aria-hidden="true">{confetti}</div>
<span class="mark big" aria-hidden="true">D</span>
<p class="pv-title">Welcome back</p>
<div class="pv-langs">{langs}</div>
<span class="pv-btn primary">Let’s go</span>
</div>
</div>'''


def with_preview(fields: str, preview: str, caption: str = 'What people see, roughly') -> str:
    """Fields beside a preview of what people see (under them on a phone)."""

    return (f'<div class="with-preview"><div class="wp-fields">{fields}</div>'
            f'<figure class="wp-preview">{preview}<figcaption class="hint">{esc(caption)}</figcaption></figure></div>')
