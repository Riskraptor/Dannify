"""The site's pages, as HTML from the server (ui.py has the frame and the
pieces). Every value that did not come from this file goes through esc().

Each page is calm: what is so now at the top, in plain words; then what
the owner can do, each change a short guided flow (ui.flow), one decision
per step; then the check-and-confirm page; then a plain result. What only a
developer needs is folded away under "Technical details".
"""

from __future__ import annotations

import difflib
import json
from typing import Any, Optional

from . import charts, describe, livefile, timefmt
from .sources import NO_COUNTS, confirmed
from .livefile import DEFAULT_LEASE_DAYS, FEATURES, LIMITS, PLATFORMS
from .ui import (
    CURRENT, DONE_STEPS, Ctx, Values, card, chips, countdown, csrf_field, empty, error_box, esc, flow, icon, kv,
    lang_fields, layout, limit_field, moment, note, notice_preview, pause_preview, pill, plain_layout, scope_fields,
    section, seg, skeleton, stepper, stepup, tech, tile, tile_inner, timing_fields, val, version_list, warn_list,
    welcome_preview, with_preview,
)
from .words import DEFAULT_WELCOME, PART_DETAILS, PART_ICONS


# ---------------------------------------------------------------------------
# Signing in
# ---------------------------------------------------------------------------

AUTH_STEPS = ('Your details', 'Your code')


def signin(csrf: str, error: str = '', closed: str = '') -> str:
    if closed:
        body = (f'<section class="auth-card">{stepper(AUTH_STEPS, 0)}<h1>Sign in</h1>{error_box(closed)}'
                '<p class="muted">Nothing needs doing: come back later.</p></section>')
        return plain_layout('Sign in', body)
    body = f'''<section class="auth-card">
{stepper(AUTH_STEPS, 0)}
<h1>Sign in</h1>
<p class="muted">Your username, password and security phrase. Next, a code from your authenticator app.</p>
{error_box(error)}
<form method="post" action="/signin" class="stack" data-busy-form>
{csrf_field(csrf)}
<label class="field"><span class="label">Username</span><input name="username" autocomplete="username" autocapitalize="none" spellcheck="false" maxlength="64" required autofocus></label>
<label class="field"><span class="label">Password</span><input type="password" name="password" autocomplete="current-password" maxlength="1024" required></label>
<label class="field"><span class="label">Security phrase</span><input type="password" name="phrase" autocomplete="off" maxlength="1024" required></label>
<button class="btn primary big full" data-busy>Continue</button>
</form>
</section>'''
    return plain_layout('Sign in', body)


def code(csrf: str, error: str = '') -> str:
    body = f'''<section class="auth-card">
{stepper(AUTH_STEPS, 1)}
<h1>Your code</h1>
<p class="muted">Open your authenticator app and type the six digits it shows for Dannify control.</p>
{error_box(error)}
<form method="post" action="/signin/code" class="stack">
{csrf_field(csrf)}
<label class="field"><span class="label">Code</span><input class="code-input big" name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9 ]{{6,7}}" maxlength="7" placeholder="123 456" autofocus></label>
<details class="recovery"><summary>Lost your phone? Use a recovery code</summary>
<label class="field"><span class="label">Recovery code</span><input name="recovery" autocomplete="off" autocapitalize="characters" spellcheck="false" maxlength="40" placeholder="1-ABCD-EFGH-JKMN"></label>
<p class="hint">Each recovery code works once. Afterwards, replace your authenticator under Security.</p></details>
<button class="btn primary big full" data-busy>Sign in</button>
</form>
<p class="muted small"><a href="/signin">Start again</a></p>
</section>'''
    return plain_layout('Your code', body)


# ---------------------------------------------------------------------------
# Bits the pages share
# ---------------------------------------------------------------------------


def _words_of(value: Any) -> str:
    return describe.words(value)


def _mine(values: Optional[Values], form: str) -> Optional[Values]:
    """What was typed into *form* (a page can have several), to show again."""

    if not values:
        return None
    return values if values.get('_form') in (None, [form]) else None


def _entry_pill(entry: Any, now: float, *, on_text: str = 'In force') -> str:
    if isinstance(entry, dict) and describe.waiting(entry, now):
        return pill('Set for later', 'warn', name='clock')
    return pill(on_text, 'bad')


def _times(entry: Any, ctx: Ctx) -> str:
    """'Starts …' / 'Ends …' with live countdowns."""

    if not isinstance(entry, dict):
        return ''
    out = []
    start, until = entry.get('from'), entry.get('until')
    if isinstance(start, (int, float)) and not isinstance(start, bool) and start > ctx.now:
        out.append(f'<span class="t">{icon("play")} Starts {moment(start, ctx)}</span>')
    if isinstance(until, (int, float)) and not isinstance(until, bool):
        out.append(f'<span class="t">{icon("clock")} Ends {moment(until, ctx)}</span>')
    return f'<div class="times">{"".join(out)}</div>' if out else ''


def _done_note(text: str) -> str:
    return f'<p class="hint">{icon("info")} {esc(text)}</p>'


def state_rows(state: dict[str, Any], ctx: Ctx) -> str:
    """Everything in force, one row each."""

    now = ctx.now
    rows = []

    def row(name: str, title: str, text: str, status: str, link: str, extra: str = '', kind: str = '') -> None:
        rows.append(
            f'<li class="srow{" " + kind if kind else ""}"><span class="srow-i">{icon(name)}</span><div class="srow-b"><div class="srow-h">'
            f'<b>{esc(title)}</b>{status}</div><p>{esc(text)}</p>{extra}</div>'
            f'<a class="srow-a" href="{link}" aria-label="Change {esc(title.lower())}">{icon("chevron")}</a></li>'
        )

    pause = state.get('pause')
    if pause:
        row('pause', 'Pause', describe.pause_line(pause, now), _entry_pill(pause, now, on_text='Paused'), '/pause',
            _times(pause, ctx), 'alarm')
    else:
        row('play', 'Pause', 'Every app runs.', pill('Running', 'ok', name='check'), '/pause')
    off = state.get('off') or {}
    if off:
        for part, entry in off.items():
            row(PART_ICONS.get(part, 'parts'), FEATURES.get(part, part), describe.off_line(part, entry, now),
                _entry_pill(entry, now, on_text='Off'), '/parts', _times(entry, ctx), 'alarm')
    else:
        row('parts', 'Parts', 'Every part is on.', pill('All on', 'ok', name='check'), '/parts')
    notice = state.get('notice')
    row('notice', 'Announcement', describe.notice_line(notice, now) if notice else 'No announcement.',
        _entry_pill(notice, now, on_text='Showing') if notice else pill('None', 'quiet'), '/notice', _times(notice, ctx))
    welcome = state.get('welcome')
    if welcome:
        row('sparkles', 'Welcome back', describe.welcome_line(welcome, now), pill('Celebrating', 'ok', name='sparkles'),
            '/pause', _times(welcome, ctx))
    required = state.get('required')
    row('updates', 'Required version', describe.required_line(required),
        pill(f'≥ {required.get("version")}', 'warn') if isinstance(required, dict) else pill('Any', 'quiet'), '/updates')
    em = state.get('emergency')
    row('bolt', 'Emergency fix', describe.emergency_line(em),
        pill(str(em.get('version')), 'warn') if isinstance(em, dict) else pill('None', 'quiet'), '/updates')
    lease = state.get('lease')
    row('lease', 'Offline time', describe.lease_line(lease), pill('Built in' if lease is None else 'Set', 'quiet'), '/lease')
    limits = state.get('limits')
    row('gauge', 'Limits', describe.limits_line(limits), pill('Set' if limits else 'Built in', 'quiet'), '/limits')
    return f'<ul class="srows">{"".join(rows)}</ul>'


def timeline_items(state: dict[str, Any], plans: list[dict[str, Any]], ctx: Ctx, lock: Optional[dict] = None,
                   fresh_by: Optional[float] = None) -> list[dict[str, Any]]:
    items = []

    def number(value: Any) -> Optional[float]:
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    pause = state.get('pause')
    if isinstance(pause, dict):
        items.append({'label': 'Pause', 'kind': 'pause', 'start': number(pause.get('from')), 'end': number(pause.get('until')),
                      'tip': describe.pause_line(pause, ctx.now)})
    for part, entry in (state.get('off') or {}).items():
        entry = entry if isinstance(entry, dict) else {}
        items.append({'label': f'Off: {FEATURES.get(part, part)}', 'kind': 'off', 'start': number(entry.get('from')),
                      'end': number(entry.get('until')), 'tip': describe.off_line(part, entry, ctx.now)})
    notice = state.get('notice')
    if isinstance(notice, dict):
        items.append({'label': 'Announcement', 'kind': 'notice', 'start': number(notice.get('from')),
                      'end': number(notice.get('until')), 'tip': describe.notice_line(notice, ctx.now)})
    welcome = state.get('welcome')
    if isinstance(welcome, dict):
        items.append({'label': 'Welcome back', 'kind': 'welcome', 'start': number(welcome.get('from')),
                      'end': number(welcome.get('until')), 'tip': describe.welcome_line(welcome, ctx.now)})
    for plan in plans:
        due = number(plan.get('due'))
        end = number(plan.get('until'))
        items.append({'label': f'Plan: {describe.on_screen(plan.get("title", ""))}', 'kind': 'plan', 'start': due, 'end': end or (due + 1800 if due else None),
                      'dashed': True, 'tip': f'Planned: {describe.on_screen(plan.get("title", ""))}, due {ctx.both(due) if due else "?"}'})
    if lock:
        items.append({'label': 'Sign-in locked', 'kind': 'lock', 'start': number(lock.get('since')), 'end': number(lock.get('until'))})
    if fresh_by:
        items.append({'label': 'Sign again by', 'kind': 'lease', 'start': fresh_by - 3600, 'end': fresh_by,
                      'tip': f'Fresh lease: sign again before {ctx.both(fresh_by)}'})
    return items


def upcoming(items: list[dict[str, Any]], ctx: Ctx) -> str:
    events = []
    for item in items:
        if item.get('start') and item['start'] > ctx.now:
            events.append((item['start'], f'{item["label"]} starts'))
        if item.get('end') and item['end'] > ctx.now:
            events.append((item['end'], f'{item["label"]} ends'))
    events.sort()
    if not events:
        return empty('Nothing coming up', 'Nothing is set to start or end by itself.', name='calendar')
    rows = ''.join(f'<li><span class="ev-dot" aria-hidden="true"></span><div><b>{esc(text)}</b><br>{moment(ts, ctx)}</div></li>'
                   for ts, text in events[:12])
    return f'<ol class="events">{rows}</ol>'


def fresh_deadline(state: dict[str, Any], snap: Any) -> Optional[float]:
    lease = state.get('lease')
    if not isinstance(lease, dict) or lease.get('fresh') is not True:
        return None
    days = lease.get('days')
    signed = snap.control.fields.get('signed_at') if snap and snap.decided_by == 'control' else None
    if not isinstance(days, (int, float)) or days <= 0 or not isinstance(signed, (int, float)):
        return None
    return float(signed) + float(days) * 86400


# How long after a publish its confirmations are followed live.
CONFIRM_FOR = 10 * 60


def confirming(track: Any, confirm: Optional[tuple[int, int]], now: float) -> bool:
    """Whether apps are still to say they applied *track*'s file (and it is
    worth asking again soon)."""

    if track is None or track.hub not in ('sent', 'asleep') or now - track.started >= CONFIRM_FOR:
        return False
    if confirm == NO_COUNTS:
        return False
    if confirm is None:
        return track.hub == 'sent'
    done, online = confirm
    return online > 0 and done < online


def _confirm_step(track: Any, confirm: Optional[tuple[int, int]], now: float) -> str:
    live = confirming(track, confirm, now)
    if confirm is None:
        state, title, text = ('active' if live else 'wait'), 'Apps confirming it', 'Waiting for the hub’s count of the apps that applied it.'
        ring = icon('refresh' if live else 'clock')
    elif confirm == NO_COUNTS:
        state, title, text = 'off', 'Not counted', 'The hub does not count which apps applied it yet (it is older than the one for 5.0).'
        ring = icon('info')
    else:
        done, online = confirm
        if online == 0:
            state, title = 'off', 'No app on the line just now'
            text = 'Each app from 5.0 takes it the moment it opens, and says so.'
        else:
            state = 'done' if done >= online else ('active' if live else 'wait')
            title = f'Confirmed by {done:,} of {online:,} app{"s" if online != 1 else ""} online'
            text = ('Every app on the line has applied it.' if done >= online else
                    'Each app from 5.0 says when it has applied it; this count follows them.')
        ring = charts.progress_ring(done, online, size=32)
    return (f'<li class="step {state} confirm-step" data-step="confirm"><span class="step-i ring-i">{ring}</span>'
            f'<div><b>{esc(title)}</b><p data-step-text>{esc(text)} Apps older than 5.0 do not report.</p></div></li>')


def track_steps(track: Any, *, mirror: bool, hook: bool, ctx: Ctx, confirm: Optional[tuple[int, int]] = None) -> str:
    """Signed → in force on the apps on the line (and how many confirmed)
    → sent to the live host → live there → apps take it."""

    if track is None:
        return ''
    def li(key: str, state: str, title: str, text: str) -> str:
        mark = {'done': 'check', 'failed': 'alert', 'active': 'refresh', 'off': 'info', 'wait': 'clock'}.get(state, 'clock')
        return (f'<li class="step {state}" data-step="{key}"><span class="step-i">{icon(mark)}</span>'
                f'<div><b>{esc(title)}</b><p data-step-text>{text}</p></div></li>')

    items = [li('signed', 'done', f'Signed: version {track.version}', esc(ctx.both(track.started)))]
    if track.hub == 'sent':
        reached = f'{track.hub_to} app' + ('' if track.hub_to == 1 else 's')
        items.append(li('hub', 'done', f'In force on {reached} on the line',
                        'Apps from 5.0 that are open got it at once and say so as they apply it.'))
    elif track.hub == 'asleep':
        items.append(li('hub', 'off', 'Nobody on the line just now',
                        'The hub was asleep (no app from 5.0 open); each takes it the moment it opens.'))
    elif track.hub == 'failed':
        items.append(li('hub', 'failed', 'The hub did not take it', esc(track.hub_why or 'no answer')))
    if track.hub in ('sent', 'asleep'):
        items.append(_confirm_step(track, confirm, ctx.now))
    if mirror:
        if track.mirror == 'done':
            items.append(li('mirror', 'done', 'On the public mirror', f'Commit <code>{esc(track.commit[:10])}</code> on the control branch.'))
        else:
            items.append(li('mirror', 'failed', 'Public mirror failed', esc(track.mirror_why or 'not reached')))
    if hook:
        if track.hook == 'sent':
            items.append(li('hook', 'done', 'Sent to the live host', 'Its deploy hook took it; the host is building.'))
            if track.host == 'live':
                items.append(li('host', 'done', f'Live on the host (v{track.version})', f'Served since {esc(ctx.both(track.host_at))}.'))
            elif track.host == 'late':
                items.append(li('host', 'failed', 'Not on the host yet',
                                f'After 3 minutes it still served v{track.host_version}. Send it again, or check the dannify-live build on Render.'))
            else:
                items.append(li('host', 'active', 'Live on the host…', f'Waiting for v.json to say v{track.version} '
                                f'(now v{track.host_version or "?"}). Usually under a minute.'))
        else:
            items.append(li('hook', 'failed', 'The live host was not reached', esc(track.hook_why or 'no answer') +
                            '. The file is in this site’s feed: the host takes it at its next build. Send it again below.'))
    reach = []
    if hook:
        reach.append(li('quick', 'wait' if track.host != 'live' else 'active', 'Apps from 4.18 pick it up',
                        'Within about 30 seconds of the host serving it while on screen, 2 minutes otherwise.'))
    if mirror:
        reach.append(li('old', 'wait', 'Older apps, through the public mirror',
                        'Within about 20 minutes (GitHub’s cache), and every app that is off as it starts.'))
    elif hook:
        reach.append(li('old', 'off', 'Older apps', 'The public mirror is off: apps older than 4.18 do not get it.'))
    return f'<ol class="steps" data-track="{track.version}">{"".join(items + reach)}</ol>'


def _publish_where(mirror: bool, hook: bool) -> str:
    parts = [f'{icon("relay")} Every app from 5.0 on the line, at once (through the hub)']
    if hook:
        parts.append(f'{icon("host")} The live host (apps from 4.18, within about a minute)')
    if mirror:
        parts.append(f'{icon("mirror")} The public mirror (older apps, within about 20 minutes)')
    if len(parts) == 1:
        return '<p class="bad">Nowhere: publishing is off.</p>'
    return '<ul class="where">' + ''.join(f'<li>{p}</li>' for p in parts) + '</ul>'


def _arrival(mirror: bool) -> str:
    """When the apps get a change, in plain words."""

    older = 'older ones within about 20 minutes' if mirror else 'apps older than 4.18 no longer get changes'
    return f'Apps that are open get it at once; the others within about a minute; {older}.'


# ---------------------------------------------------------------------------
# Home
# ---------------------------------------------------------------------------


def _hero(state: dict[str, Any], ctx: Ctx) -> str:
    pause = state.get('pause')
    csrf = csrf_field(ctx.csrf)
    quick_pause = (f'<form method="post" action="/pause" class="inline">{csrf}<input type="hidden" name="end" value="for">'
                   f'<input type="hidden" name="for" value="1h"><button class="btn danger-soft">{icon("pause")}<span>Pause for 1 hour</span></button></form>')
    if isinstance(pause, dict) and not describe.waiting(pause, ctx.now):
        until = pause.get('until')
        ends = f'<p class="hero-time">{icon("clock")} Ends by itself {moment(until, ctx)}</p>' if isinstance(until, (int, float)) else \
            f'<p class="hero-time">{icon("clock")} Until you resume it.</p>'
        resume = (f'<form method="post" action="/resume" class="inline">{csrf}<input type="hidden" name="welcome" value="1">'
                  f'<button class="btn primary">{icon("play")}<span>Resume with a welcome</span></button></form>')
        return f'''<section class="hero paused">
<span class="hero-mark" aria-hidden="true">{icon("pause")}</span>
<div class="hero-text"><p class="eyebrow">{pill("Paused", "bad")}</p>
<h2>Every app is paused</h2><p>{esc(describe.pause_line(pause, ctx.now))}</p>{ends}
<div class="hero-actions">{resume}<a class="btn" href="/pause">{icon("clock")}<span>Change the end</span></a></div></div>
</section>'''
    if isinstance(pause, dict):
        start = pause['from']
        return f'''<section class="hero scheduled">
<span class="hero-mark" aria-hidden="true">{icon("clock")}</span>
<div class="hero-text"><p class="eyebrow">{pill("Pause set", "warn", name="clock")}</p>
<h2>A pause starts {countdown(start, ctx.now)}</h2><p>{esc(describe.pause_line(pause, ctx.now))}</p>
<p class="hero-time">{icon("play")} Starts {moment(start, ctx, relative=False)}</p>
<div class="hero-actions"><a class="btn" href="/pause">{icon("settings")}<span>Change or cancel it</span></a></div></div>
</section>'''
    off = state.get('off') or {}
    text = ('Nothing is stopping Dannify anywhere.' if not off else
            f'{len(off)} part{"s" if len(off) != 1 else ""} switched off; everything else runs.')
    return f'''<section class="hero running">
<span class="hero-mark" aria-hidden="true">{icon("check")}</span>
<div class="hero-text"><p class="eyebrow">{pill("Running", "ok", name="check")}</p>
<h2>Every app is running</h2><p>{esc(text)}</p>
<div class="hero-actions">{quick_pause}<a class="btn" href="/pause">{icon("clock")}<span>Pause for a time…</span></a></div></div>
</section>'''


def online_tile(rooms: Optional[dict[str, Any]]) -> str:
    """The "apps online" card's insides: kept fresh by the script."""

    if rooms is None:
        value, sub = '…', 'Asking the relay…'
    elif isinstance(rooms.get('apps'), dict):
        people, rooms_n = rooms.get('people', 0), rooms.get('rooms', 0)
        value = f'{rooms["apps"]["online"]:,}'
        sub = f'{esc(people)} listening together in {esc(rooms_n)} room{"" if rooms_n == 1 else "s"}'
    elif 'rooms' in rooms:
        value, sub = '—', 'The relay does not count apps yet'
    else:
        value, sub = '—', 'The relay is not answering'
    return tile_inner('Apps online now', value, sub=sub, name='relay')


def status_tiles(state: dict[str, Any], ctx: Ctx, releases: Any, rooms: Optional[dict[str, Any]]) -> str:
    """The friendly cards at the top of the home page: apps online, the
    newest version, what is paused, lyrics waiting."""

    online = (f'<div class="stat"><span class="tile-in" data-refresh="online" data-every="{15 if rooms is None else 30}">'
              f'{online_tile(rooms)}</span></div>')
    # The newest release, and the version most apps on the line run.
    latest = next((r for r in releases if not r.get('prerelease')), releases[0]) if isinstance(releases, list) and releases else None
    most = ''
    if isinstance(rooms, dict) and isinstance(rooms.get('apps'), dict) and rooms['apps'].get('versions'):
        v, n = max(rooms['apps']['versions'].items(), key=lambda kv: kv[1])
        most = f'Most apps online run {esc(v)} ({n:,})'
    if latest:
        version = tile('Newest version', esc(latest['tag_name']), sub=most or f'Published {esc(latest.get("published_at", "")[:10])}',
                       name='updates', href='/updates')
    elif releases is False:
        version = tile('Newest version', '…', sub=most or 'Asking GitHub…', name='updates', href='/updates')
    else:
        version = tile('Newest version', '—', sub=most or 'GitHub did not answer', name='updates', href='/updates')
    pause = state.get('pause')
    off = state.get('off') or {}
    if isinstance(pause, dict) and not describe.waiting(pause, ctx.now):
        paused = tile('Paused now', 'Every app', sub='Until you resume' if not pause.get('until') else
                      f'Ends {countdown(pause["until"], ctx.now)}', name='pause', kind='bad', href='/pause')
    elif isinstance(pause, dict):
        paused = tile('Paused now', 'Nothing yet', sub=f'A pause starts {countdown(pause["from"], ctx.now)}', name='clock',
                      kind='warn', href='/pause')
    elif off:
        names = ', '.join(FEATURES.get(p, p).split(' (')[0] for p in off)
        paused = tile('Paused now', f'{len(off)} part{"s" if len(off) != 1 else ""}', sub=esc(names), name='parts',
                      kind='warn', href='/parts')
    else:
        paused = tile('Paused now', 'Nothing', sub='Every app and every part runs', name='check', kind='ok', href='/pause')
    waiting = ctx.lyrics_waiting
    lyrics_tile = tile('Lyrics to review', str(waiting), sub='Waiting for you' if waiting else 'All caught up', name='mic',
                       kind='info' if waiting else '', href='/lyrics')
    return f'<div class="stats">{online}{version}{paused}{lyrics_tile}</div>'


QUICK = (
    ('/pause', 'pause', 'Pause the apps', 'Stop Dannify everywhere, now or later'),
    ('/parts', 'parts', 'Switch a part off', 'Downloads, lyrics, sharing…'),
    ('/notice', 'notice', 'Make an announcement', 'A message everyone sees once'),
    ('/updates', 'updates', 'Require an update', 'Or send an emergency fix'),
    ('/lyrics', 'mic', 'Review lyrics', 'Approve what people sent'),
    ('/history', 'restore', 'Go back to before', 'Restore an earlier state'),
)


def quick_actions(ctx: Ctx) -> str:
    items = []
    for href, name, title, sub in QUICK:
        badge = f'<span class="badge">{ctx.lyrics_waiting}</span>' if href == '/lyrics' and ctx.lyrics_waiting else ''
        items.append(f'<a class="action" href="{href}"><span class="action-i">{icon(name)}</span>'
                     f'<span class="action-t"><b>{esc(title)}</b><small>{esc(sub)}</small></span>{badge}{icon("chevron", "action-go")}</a>')
    return f'<div class="actions">{"".join(items)}</div>'


def releases_card(releases: Optional[list[dict[str, Any]]]) -> str:
    if releases is None:
        return '<p class="muted">GitHub did not answer. It is asked again in a while.</p>'
    if not releases:
        return empty('No releases yet', name='chart')
    latest = next((r for r in releases if not r.get('prerelease')), releases[0])
    ring, rows = charts.per_platform(latest)
    legend = ''.join(
        f'<li><i class="sw {esc(p)}" aria-hidden="true"></i>{esc(charts.PLATFORM_NAMES.get(p, p))}<b>{n:,}</b></li>' for p, n in rows
    )
    everything = sum(a['downloads'] for r in releases for a in r['assets'] if a.get('platform'))
    published = esc(latest.get('published_at', '')[:10])
    return f'''<div class="rel-top"><div><p class="big-num">{esc(latest["tag_name"])}</p>
<p class="muted small">Latest{" (pre-release)" if latest.get("prerelease") else ""}, published {published}</p></div>
<div class="ring-wrap">{ring}<ul class="legend">{legend}</ul></div></div>
{charts.downloads(releases)}
<p class="muted small">{everything:,} downloads over the last {len(releases)} releases. <a href="/updates">All releases</a></p>'''


QUIET_OLD = 'Apps older than 5.0 do not report to the hub, so they are not counted here.'


def _version_order(text: str) -> tuple:
    return tuple(int(p) if p.isdigit() else 0 for p in text.split('.'))


def faults_card(rooms: Any) -> str:
    """The errors apps told about by themselves (no names, no songs), the
    ones on the most apps first; since the relay last started."""

    rows = (rooms or {}).get('faults') if isinstance(rooms, dict) else None
    if not rows:
        return empty('No problems reported', 'None told since the relay started. Apps from 5.0 tell what went wrong '
                     'and where in Dannify, never anything about the person.', name='check')
    items = []
    for row in rows[:12]:
        versions = ', '.join(f'{esc(v)} ({n})' for v, n in sorted(row['versions'].items(), key=lambda kv: -kv[1])[:4])
        platforms = ', '.join(f'{esc(p)} ({n})' for p, n in sorted(row['platforms'].items(), key=lambda kv: -kv[1]))
        items.append(
            f'<li class="fault"><span class="fault-n">{row["apps"]}</span><div><code>{esc(row["msg"])}</code>'
            f'<span class="small muted"> at {esc(row["at"] or "?")} · {row["apps"]} app{"" if row["apps"] == 1 else "s"}, '
            f'{row["count"]} time{"" if row["count"] == 1 else "s"} · {versions} · {platforms}</span></div></li>'
        )
    return f'<ul class="fault-list">{"".join(items)}</ul>'


def rooms_card(rooms: Optional[dict[str, Any]], samples: list[tuple[float, int, int]],
               apps_samples: Optional[list[tuple[float, int]]] = None) -> str:
    """The hub, live: apps on its line now (by platform and by version),
    rooms, and people in them."""

    if rooms is None:
        return skeleton('rooms', 4)
    if 'rooms' not in rooms:
        kind = 'warn' if rooms.get('up') else 'bad'
        return f'<p>{pill("Up" if rooms.get("up") else "Not answering", kind)}</p><p class="muted">{esc(rooms.get("why", ""))}</p>'
    ms = f'<span class="muted small">answered in {rooms.get("ms", 0)} ms</span>' if rooms.get('ms') is not None else ''
    apps = rooms.get('apps')
    online = f'<div class="lead-num"><dt>Apps online now</dt><dd>{apps["online"]:,}</dd></div>' if apps else ''
    counts = (f'<dl class="counts">{online}'
              f'<div><dt>Rooms</dt><dd>{esc(rooms["rooms"])}</dd></div>'
              f'<div><dt>People in rooms</dt><dd>{esc(rooms["people"])}</dd></div>'
              f'<div><dt>Away for a moment</dt><dd>{esc(rooms["away"])}</dd></div></dl>')
    head = f'<p class="live-head">{pill("Live", "ok", name="relay")} {ms}</p>'
    if not apps:
        spark = charts.sparkline([(t, p) for t, p, _ in samples])
        return (head + counts + spark + note('The hub does not count apps yet: it is older than the one for 5.0.', 'quiet'))
    spark = charts.sparkline(list(apps_samples or []), label='Apps online lately')
    platforms = sorted(apps['platforms'].items(), key=lambda kv: (-kv[1], kv[0]))
    by_platform = charts.hbars([(charts.PLATFORM_NAMES.get(p, p.capitalize()), n, p) for p, n in platforms],
                               'Apps online by platform')
    versions = sorted(apps['versions'].items(), key=lambda kv: _version_order(kv[0]), reverse=True)
    shown, rest = versions[:6], sum(n for _, n in versions[6:])
    rows = [(v, n, 'version') for v, n in shown] + ([('older', rest, 'version old')] if rest else [])
    by_version = charts.hbars(rows, 'Apps online by version')
    none = '<p class="muted small">None just now.</p>'
    return (f'{head}<div class="live-top">{counts}{spark}</div><div class="live-grid">'
            f'<div><h3>By platform</h3>{by_platform or none}</div>'
            f'<div><h3>By version</h3>{by_version or none}</div></div>'
            f'<p class="hint quiet-line">{esc(QUIET_OLD)}</p>')


def confirm_card(rooms: Optional[dict[str, Any]], target: int) -> str:
    """For the newest control file: how many apps on the hub's line said
    they applied it, of how many are online, as a ring."""

    if not target:
        return empty('Nothing published yet', 'Once you publish a change, this shows how many apps have it.', name='check')
    if rooms is None:
        return skeleton('confirm', 3)
    found = confirmed(rooms, target)
    if found is None or found == NO_COUNTS:
        why = rooms.get('why') if 'rooms' not in rooms else 'it does not count apps yet (it is older than the one for 5.0)'
        return f'<p class="muted">The hub cannot say which apps have v{target}: {esc(why or "no answer")}.</p>'
    done, online = found
    words = (f'Confirmed by {done:,} of {online:,} app{"s" if online != 1 else ""} online' if online
             else 'No app on the line just now')
    extra = ' Some that confirmed it have closed the app since.' if done > online else ''
    return (f'<div class="confirm-box">{charts.progress_ring(done, online)}<div><p class="confirm-words"><b>{esc(words)}</b></p>'
            f'<p class="muted small">Your newest change (v{target}). Each app says when it has it; this follows them.{esc(extra)}</p>'
            f'</div></div><p class="hint quiet-line">{esc(QUIET_OLD)}</p>')


def history_list(entries: Optional[list[dict[str, Any]]], ctx: Ctx, limit: int = 6) -> str:
    if entries is None:
        return skeleton('history', 4)
    if not entries:
        return empty('Nothing published yet', 'Changes you publish are listed here.', name='history')
    items = ''.join(
        f'<li><span class="ev-dot" aria-hidden="true"></span><div><a href="/history#v{e["v"]}"><b>{esc(describe.on_screen(e["s"]))}</b></a>'
        f'<br><span class="muted small">v{e["v"]} · {esc(ctx.both(e["t"]))} · {countdown(e["t"], ctx.now)}</span></div></li>'
        for e in entries[:limit]
    )
    return f'<ol class="events">{items}</ol>'


def files_card(snap: Any, ctx: Ctx, branch: str) -> str:
    rows = []
    for source in snap.sources:
        what = 'Release key' if source.which == 'main' else 'Control key'
        if source.error:
            status = pill('Not reached', 'bad')
            detail = esc(source.error)
        elif not source.found:
            status = pill('None there', 'quiet')
            detail = ''
        else:
            status = pill('Believed', 'ok', name='check') if source.believed else pill('Not believed', 'bad')
            detail = f'version {source.version}'
        rows.append(f'<tr><td>{esc(source.name)}<br><span class="muted small">{what}</span></td><td>{status}</td><td class="num">{detail}</td></tr>')
    decided = {
        'control': 'The control file is the newer: it decides.',
        'main': 'The release key’s file is the newer: it decides.',
        'none': 'Neither file is believed: apps keep what they last took.',
    }[snap.decided_by]
    signed = snap.control.fields.get('signed_at') if snap.control.believed else None
    when = f' The control file was signed {moment(signed, ctx)}.' if isinstance(signed, (int, float)) and not isinstance(signed, bool) else ''
    key = snap.site_key
    return (f'<div class="table-wrap"><table class="table"><tbody>{"".join(rows)}</tbody></table></div>'
            f'<p class="small">{esc(decided)}{when} The next file is version <b>{snap.next_version}</b>.</p>'
            f'<p class="small muted">This site’s key {esc(key[:8])}…{esc(key[-6:])} '
            f'{pill("believed", "ok") if snap.site_believed else pill("NOT believed", "bad")}</p>'
            f'<form method="post" action="/resign" class="inline">{csrf_field(ctx.csrf)}'
            f'<button class="btn quiet small">{icon("refresh")}<span>Sign again now</span></button></form>')


def live_card(live: Optional[dict[str, int]], seen: dict[str, tuple[int, float]], ctx: Ctx, *, mirror: bool, hook: bool,
              track: Any, site: str, signed: Optional[dict[str, float]] = None,
              confirm: Optional[tuple[int, int]] = None) -> str:
    host = esc(site.split('://', 1)[-1])
    if live is None:
        head = f'<p>{pill("Not answering", "bad")} <span class="muted small">{host}</span></p>'
        nums = ''
    else:
        head = f'<p>{pill("Serving", "ok", name="host")} <span class="muted small">{host}</span></p>'
        cells = []
        for key, title in (('control', 'Control file'), ('base', 'Release file'), ('support', 'Support file')):
            if key in live:
                since = seen.get(key)
                stamp = (signed or {}).get(f'{key}:{live[key]}')
                if stamp:
                    when = f'<span class="muted small">signed {countdown(stamp, ctx.now)}</span>'
                elif since:
                    when = f'<span class="muted small">seen here since {countdown(since[1], ctx.now)}</span>'
                else:
                    when = ''
                cells.append(f'<div><dt>{title}</dt><dd>v{esc(live[key])}</dd>{when}</div>')
        nums = f'<dl class="counts small-counts">{"".join(cells)}</dl>'
    mirror_line = (
        f'<div class="note {"info" if mirror else "quiet"}">{icon("mirror")}<p><b>Public mirror {"on" if mirror else "off"}.</b> '
        + ('Apps older than 4.18 still read it (the public repository’s control branch). Turn it off (PUBLIC_MIRROR=0) when they have updated.'
           if mirror else 'Only the live host gets new files; apps older than 4.18 no longer hear from you.')
        + '</p></div>'
    )
    hook_line = '' if hook else note('No LIVE_DEPLOY_HOOK: the live host only takes a new file at its next build.', 'warn')
    last = ''
    if track is not None:
        last = f'<details class="more-box"{" open" if track.host in ("waiting", "late") else ""}><summary>The last publish (v{track.version})</summary>' \
               f'<div class="compact">{track_steps(track, mirror=mirror, hook=hook, ctx=ctx, confirm=confirm)}</div></details>'
    return head + nums + mirror_line + hook_line + last


def _signed_times(snap: Any) -> dict[str, float]:
    """When each file the live host may serve was signed, by 'kind:version'."""

    out = {}
    for key, f in (('base', snap.main), ('control', snap.control)):
        stamp = f.fields.get('signed_at') if f.believed else None
        if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
            out[f'{key}:{f.version}'] = float(stamp)
    return out


def security_card(summary: dict[str, Any], ctx: Ctx) -> str:
    last = summary.get('last_signin')
    rows = [
        ('Signed in', f'{esc(summary.get("sessions", 1))} session{"s" if summary.get("sessions", 1) != 1 else ""} open'),
        ('Last sign-in', (f'{esc(last["ua"])} from {esc(last["ip"])}, {countdown(last["t"], ctx.now)}' if last else 'None kept yet')),
        ('Recovery codes', f'{summary.get("recovery", 0)} left' if summary.get('recovery') else '<span class="warn-t">None made</span>'),
        ('Kept in', esc(summary.get('kept', ''))),
    ]
    if summary.get('failed'):
        rows.insert(2, ('Wrong tries, last day', f'<span class="warn-t">{summary["failed"]}</span>'))
    return kv(rows)


def overview(ctx: Ctx, *, snap: Any, state: dict[str, Any], gone: list[str], releases: Any, rooms: Any,
             samples: list, history: Any, live: Any, live_seen: dict, plans: list[dict[str, Any]],
             security: dict[str, Any], branch: str, mirror: bool, hook: bool, track: Any, site: str,
             publish_off: str, lock: Optional[dict], apps_samples: Optional[list] = None, target: int = 0,
             confirm: Optional[tuple[int, int]] = None) -> str:
    warnings = list(snap.errors)
    if not snap.site_believed:
        warnings.append(
            f'Apps do not believe this site’s key ({snap.site_key[:12]}…): what it signs will be ignored. They believe '
            'the control key built into them, or the ones the release key’s file names (control_keys).'
        )
    if snap.main.found and not snap.main.believed:
        warnings.append('The release key’s file is not believed by apps (its signature does not hold).')
    if publish_off:
        warnings.insert(0, publish_off)
    fresh_by = fresh_deadline(state, snap)
    if fresh_by and fresh_by - ctx.now < 3 * 86400:
        warnings.append(f'The lease takes only fresh files: sign again before {ctx.both(fresh_by)}, or every app stops.')
    due = [p for p in plans if p.get('due', 0) <= ctx.now + 600]
    plan_box = ''
    if due:
        items = ''.join(
            f'<li><div><b>{esc(describe.on_screen(p["title"]))}</b><br><span class="muted small">due {moment(p["due"], ctx)}</span></div>'
            f'<form method="post" action="/plans/{esc(p["id"])}/run" class="inline">{csrf_field(ctx.csrf)}'
            f'<button class="btn primary small">{icon("bolt")}<span>Review &amp; publish</span></button></form></li>'
            for p in due
        )
        plan_box = f'<section class="due">{icon("calendar")}<div><h2>Plans due now</h2><ul class="due-list">{items}</ul></div></section>'
    items = timeline_items(state, plans, ctx, lock, fresh_by)
    timeline = (f'<div class="gantt-wrap">{charts.timeline(items, ctx.now, ctx.tz, "7d")}</div>'
                f'<details class="more-box"><summary>Coming up, in words</summary>{upcoming(items, ctx)}</details>')
    ended = f'<p class="small muted">Ended by itself and left out of the next change: {esc("; ".join(gone))}.</p>' if gone else ''
    top = f'{_hero(state, ctx)}{status_tiles(state, ctx, releases, rooms)}{plan_box}{warn_list(warnings)}'
    todo = section('What would you like to do?', quick_actions(ctx))
    now_in_force = card('In force right now', state_rows(state, ctx) + ended, name='overview',
                        sub='Everything every app is told, in plain words. Tap a line to change it.')
    apps = ('<div class="grid two-one">'
            + card('Your apps, live', f'<div data-refresh="rooms" data-every="30">{rooms_card(rooms, samples, apps_samples)}</div>',
                   name='relay', ident='rooms-card')
            + card('Has the newest change', f'<div data-refresh="confirm" data-every="20">{confirm_card(rooms, target)}</div>',
                   name='check', ident='confirm-card')
            + '</div>')
    coming = card('The next 7 days', timeline, name='timeline', link='/timeline', link_text='Plans & timeline')
    more = ('<div class="grid two-one">'
            + card('Downloads', releases_card(releases) if releases is not False else skeleton('releases', 5), name='chart',
                   link='/updates', link_text='Updates')
            + card('Recent changes', history_list(history, ctx), name='history', link='/history', link_text='History',
                   ident='history-card')
            + '</div>'
            + '<div class="grid two-one">'
            + card('Problems the apps met', faults_card(rooms), name='alert')
            + card('Security', security_card(security, ctx), name='account', link='/account', link_text='Security')
            + '</div>')
    technical = tech('Technical details: delivery and the signed files',
                     '<div class="grid two">'
                     + card('Delivery', live_card(live, live_seen, ctx, mirror=mirror, hook=hook, track=track, site=site,
                                                  signed=_signed_times(snap), confirm=confirm), name='host')
                     + card('The signed files', files_card(snap, ctx, branch), name='file')
                     + '</div>')
    body = (top + todo
            + section('Right now', now_in_force)
            + section('Your apps', apps)
            + section('Coming up', coming)
            + section('Lately', more)
            + technical)
    panel = (f'<div class="ctx-sec"><h3>{icon("info")} How fast a change arrives</h3>'
             f'<p>Apps from 5.0 that are open get it at once. Apps from 4.18 check every 30 seconds while on screen (2 minutes otherwise). '
             f'Older ones read through GitHub’s cache: 5 to 20 minutes. An app that is off takes it when it starts.</p></div>'
             f'<div class="ctx-sec"><h3>{icon("clock")} Times</h3><p>Shown in your time zone and in UTC side by side. Countdowns tick live.</p></div>')
    return layout(ctx, 'Home', body, panel=panel, panel_title='How it works')


# ---------------------------------------------------------------------------
# Pause and resume
# ---------------------------------------------------------------------------


def _welcome_fields(ctx: Ctx, values: Optional[Values], *, checked_default: bool = True) -> str:
    on = (values.get('welcome') or [''])[0] == '1' if values else checked_default
    days = (values.get('welcome_days') or ['3'])[0] if values else '3'
    words = lang_fields("welcome", values, "The welcome words", rows=2, group="welcome", defaults=DEFAULT_WELCOME, preview="welcome")
    days_html = f'<div class="field"><span class="label">Show it for</span>{chips("welcome_days", [("1", "1 day"), ("3", "3 days"), ("7", "1 week")], days)}</div>'
    return f'''<div class="welcome-box">
<label class="switch"><input type="checkbox" name="welcome" value="1"{" checked" if on else ""}><span class="sw-track" aria-hidden="true"></span>
<span><b>{icon("sparkles")} Say “welcome back”</b><small>Apps from 4.18 celebrate once, with confetti, when they run again.</small></span></label>
<div class="welcome-more">
{with_preview(words + days_html, welcome_preview(DEFAULT_WELCOME), 'The welcome back, roughly')}
</div></div>'''


def _name_box(values: Optional[Values], what: str, extra: str = '') -> str:
    return (f'<details class="more-box"><summary>{icon("tag")} A name for this {esc(what)} (optional)</summary>'
            f'<label class="field"><span class="label">Name</span><input name="id" maxlength="40" value="{val(values, "id")}" '
            f'placeholder="made from the date"></label>{extra}</details>')


def pause_page(ctx: Ctx, state: dict[str, Any], values: Optional[Values] = None, error: str = '', *,
               can_plan: bool = True, plan_why: str = '', releases: Any = None) -> str:
    pause = state.get('pause')
    csrf = csrf_field(ctx.csrf)
    now_box = ''
    if isinstance(pause, dict):
        waiting = describe.waiting(pause, ctx.now)
        until = pause.get('until')
        resume_values = values if values and values.get('_form') == ['resume'] else None
        end_values = values if values and values.get('_form') == ['end'] else None
        resume_title = 'Cancel the pause set for later' if waiting else 'Resume every app'
        resume = f'''<details class="choice" name="pause-what"{"" if end_values else " open"}>
<summary>{icon("play")}<span><b>{esc(resume_title)}</b><small>{"Nothing pauses after all." if waiting else "Every app runs again, with a welcome back if you like."}</small></span></summary>
<form method="post" action="/resume" class="stack choice-body">{csrf}
{"" if waiting else _welcome_fields(ctx, resume_values)}
<input type="hidden" name="_form" value="resume">
<div class="form-foot"><button class="btn primary big" data-busy><span>{"Next: check it" if waiting else "Next: check the resume"}</span>{icon("arrow")}</button></div>
</form></details>'''
        extend = ''
        if isinstance(until, (int, float)) and not waiting:
            buttons = ''.join(
                f'<button class="chip big-chip" name="by" value="{k}">+ {esc(w)}</button>'
                for k, w in (('15m', '15 min'), ('1h', '1 hour'), ('6h', '6 hours'), ('1d', '1 day'))
            )
            extend = f'''<details class="choice" name="pause-what">
<summary>{icon("refresh")}<span><b>Make it longer</b><small>Add time to the end; you check it before it goes out.</small></span></summary>
<form method="post" action="/pause/extend" class="choice-body">{csrf}<div class="chips">{buttons}</div></form></details>'''
        change_end = f'''<details class="choice" name="pause-what"{" open" if end_values else ""}>
<summary>{icon("clock")}<span><b>Change when it ends</b><small>End it yourself, after a while, or at a time.</small></span></summary>
<form method="post" action="/pause/end" class="stack choice-body">{csrf}
<input type="hidden" name="_form" value="end">
{timing_fields(ctx, end_values, kind="pause", allow_start=False, end_label="Ends", legend=False)}
<details class="more-box"><summary>{icon("sparkles")} And a welcome back when it ends</summary>{_welcome_fields(ctx, end_values, checked_default=False)}</details>
<div class="form-foot"><button class="btn primary big" data-busy><span>Next: check the new end</span>{icon("arrow")}</button></div>
</form></details>'''
        now_box = f'''<section class="card now-card {"scheduled" if waiting else "paused"}">
<div class="card-head"><span class="card-icon">{icon("pause")}</span><div class="card-titles"><h2>{"A pause is set" if waiting else "Paused now"}</h2></div>{_entry_pill(pause, ctx.now, on_text="Paused")}</div>
<p class="now-line">{esc(describe.pause_line(pause, ctx.now))}</p>{_times(pause, ctx)}
<h3 class="choices-title">What would you like to do?</h3>
<div class="choices">{resume}{extend}{change_end}</div>
</section>'''
    form_values = _mine(values, 'pause')
    words = lang_fields("text", form_values, "Words everyone sees", group="pause", preview="pause", legend=False)
    steps = [
        ('What people will see',
         'Every paused app shows only your words and a “Check again” button. Nothing plays and downloads stop where they are; '
         'saved music and settings are not touched.',
         with_preview(words, pause_preview(None), 'The pause screen, roughly')),
        ('When', 'Start now or at a time. End it yourself, after a while, or at a time.',
         timing_fields(ctx, form_values, kind="pause", can_plan=can_plan, plan_why=plan_why, legend=False)),
        ('Which apps', 'Every app, unless you choose only some: try it on a few first if you like.',
         scope_fields(form_values, releases, target="the pause’s name",
                      target_more="A new pause picks a new share: give it the same name to keep the same apps. ")
         + _name_box(form_values, 'pause')),
    ]
    form = (f'<form method="post" action="/pause" class="card flow-card" id="pause-form">{csrf}'
            f'<input type="hidden" name="_form" value="pause">'
            f'{flow(steps, finish="Check the pause")}</form>')
    if isinstance(pause, dict):
        form = (f'<details class="tech alt"{" open" if form_values else ""}><summary>{icon("pause")}<span>Start a different pause instead</span></summary>'
                f'<div class="tech-body">{form}</div></details>')
    panel = (f'<div class="ctx-sec"><h3>{icon("info")} Good to know</h3><p>A pause set for later is obeyed by apps from 4.18; older apps would pause at once, so by default they are left out of it.</p>'
             f'<p>A clock set forward on someone’s device ends a timed pause early there: for one that must hold, choose “When I undo it”.</p>'
             f'<p>Send an emergency fix with a pause, and paused apps take the fix and come back.</p>'
             f'<p>To pause only a few first, use “Only some apps”: a share of apps, or devices by their install ids (apps from 5.0). '
             f'The welcome back then goes to the same apps.</p></div>')
    body = error_box(error) + now_box + form
    return layout(ctx, 'Pause apps', body, panel=panel, panel_title='Good to know',
                  lead='' if pause else 'Stop Dannify everywhere at once: three short steps, then you check it and confirm with a code.')


# ---------------------------------------------------------------------------
# Parts
# ---------------------------------------------------------------------------


def parts_page(ctx: Ctx, state: dict[str, Any], values: Optional[Values] = None, error: str = '', *,
               preselect: str = '', can_plan: bool = True, plan_why: str = '', releases: Any = None) -> str:
    off = state.get('off') or {}
    csrf = csrf_field(ctx.csrf)
    if off:
        rows = []
        for name, entry in off.items():
            label = FEATURES.get(name, name)
            rows.append(
                f'<li class="off-row"><span class="srow-i">{icon(PART_ICONS.get(name, "parts"))}</span>'
                f'<div class="srow-b"><div class="srow-h"><b>{esc(label)}</b>{_entry_pill(entry, ctx.now, on_text="Off")}</div>'
                f'<p>{esc(describe.off_line(name, entry, ctx.now))}</p>{_times(entry, ctx)}</div>'
                f'<div class="off-a"><form method="post" action="/parts/on" class="inline">{csrf}<input type="hidden" name="part" value="{esc(name)}">'
                f'<button class="btn primary small" data-busy>{icon("play")}<span>Switch on</span></button></form>'
                f'<a class="btn quiet small" href="/parts?part={esc(name)}#off-form">{icon("settings")}<span>Change</span></a></div></li>'
            )
        all_on = (f'<form method="post" action="/parts/on" class="inline">{csrf}<input type="hidden" name="part" value="all">'
                  f'<button class="btn quiet small" data-busy>{icon("refresh")}<span>Switch every part back on</span></button></form>') if len(off) > 1 else ''
        now_box = card(f'Switched off now ({len(off)})', f'<ul class="off-list">{"".join(rows)}</ul>', name='parts',
                       extra_head=all_on, cls='now-card')
    else:
        now_box = f'<section class="card now-card ok">{empty("Every part is on", "Everything in Dannify works as usual.", name="check")}</section>'
    form_values = _mine(values, 'off')
    picked = set(form_values.get('part') or []) if form_values else ({preselect} if preselect else set())
    entry = off.get(preselect) if preselect else None
    if form_values is None and isinstance(entry, dict):
        # Changing a part already off: start from what it says now.
        form_values = {f'text_{k}': [v] for k, v in (entry.get('text') or {}).items() if isinstance(v, str)}
        if entry.get('platforms'):
            form_values['platforms'] = list(entry['platforms'])
        if entry.get('versions'):
            form_values['from'] = [entry['versions'].get('from', '')]
            form_values['to'] = [entry['versions'].get('to', '')]
        if isinstance(entry.get('devices'), list) and entry['devices']:
            form_values['devices'] = ['\n'.join(str(d) for d in entry['devices'])]
        percent = entry.get('percent')
        if isinstance(percent, int) and not isinstance(percent, bool) and 0 < percent < 100:
            preset = str(percent) in ('1', '5', '10', '25', '50')
            form_values['share'] = [str(percent) if preset else 'other']
            form_values['share_n'] = [str(percent)]
    boxes = ''.join(
        f'<label class="pick"><input type="checkbox" name="part" value="{esc(n)}"{" checked" if n in picked else ""}>'
        f'<span class="pick-box"><span class="pick-i">{icon(PART_ICONS.get(n, "parts"))}</span>'
        f'<span class="pick-t"><b>{esc(l)}</b><small>{esc(PART_DETAILS.get(n, "A part this site does not know (a newer app’s)."))}</small></span>'
        f'{pill("Off now", "bad") if n in off else pill("On", "ok")}<span class="pick-tick" aria-hidden="true">{icon("check")}</span></span></label>'
        for n, l in FEATURES.items()
    )
    steps = [
        ('Which parts', 'Tick one or more. The rest of Dannify keeps working.',
         f'<fieldset class="sub"><legend class="visually-hidden">Which parts</legend><div class="picks">{boxes}</div></fieldset>'),
        ('What people are told', 'Optional: people who use that part see your words (or the app’s own) where it would have been.',
         lang_fields("text", form_values, "What people are told (optional)", rows=2, group="off", legend=False)),
        ('When', 'Switch it off now or at a time; back on by itself, or when you say.',
         timing_fields(ctx, form_values, kind="off", can_plan=can_plan, plan_why=plan_why, legend=False)),
        ('Which apps', 'Every app, unless you choose only some.',
         scope_fields(form_values, releases, target="the part", target_more="Each part has its own share. ")),
    ]
    form = (f'<form method="post" action="/parts/off" class="card flow-card" id="off-form">{csrf}'
            f'<input type="hidden" name="_form" value="off">'
            f'<div class="card-head"><span class="card-icon">{icon("parts")}</span><div class="card-titles"><h2>Switch parts off</h2></div></div>'
            f'{flow(steps, finish="Check: switch off")}</form>')
    panel = (f'<div class="ctx-sec"><h3>{icon("target")} Trying it on a few first</h3><p>Under “Only some apps”, switch a part off for a share of apps '
             f'(1%, 5%, 10% …) or for a few devices by their install ids. Each part has its own steady share: raise it step by step and the apps '
             f'already in it stay in. Apps from 5.0 only.</p></div>'
             f'<div class="ctx-sec"><h3>{icon("alert")} Careful</h3><p>Switching off <b>Updating from inside the app</b> also stops apps fetching an emergency fix.</p></div>')
    return layout(ctx, 'Switch parts off', error_box(error) + now_box + form, panel=panel, panel_title='Good to know',
                  lead='Switch one part of Dannify off everywhere while the rest keeps working.')


# ---------------------------------------------------------------------------
# Announcements (notices)
# ---------------------------------------------------------------------------


def notice_page(ctx: Ctx, state: dict[str, Any], values: Optional[Values] = None, error: str = '', *,
                can_plan: bool = True, plan_why: str = '') -> str:
    notice = state.get('notice')
    csrf = csrf_field(ctx.csrf)
    if isinstance(notice, dict):
        now_box = (f'<section class="card now-card"><div class="card-head"><span class="card-icon">{icon("notice")}</span>'
                   f'<div class="card-titles"><h2>Showing now</h2></div>{_entry_pill(notice, ctx.now, on_text="Showing")}</div>'
                   f'<div class="with-preview small-preview"><div class="wp-fields"><p class="now-line">{esc(describe.notice_line(notice, ctx.now))}</p>{_times(notice, ctx)}'
                   f'<form method="post" action="/notice/clear" class="inline">{csrf}<button class="btn quiet" data-busy>{icon("close")}<span>Take it down…</span></button></form></div>'
                   f'<figure class="wp-preview">{notice_preview(notice.get("text"), "notice-now", link=notice.get("link"), link_text=notice.get("link_text"))}</figure></div>'
                   f'</section>')
    else:
        now_box = f'<section class="card now-card">{empty("No announcement is showing", "Write one below: everyone sees it once, in their language.", name="notice")}</section>'
    form_values = _mine(values, 'notice')
    words = lang_fields("text", form_values, "The notice", required=True, rows=2, group="notice", preview="notice", legend=False)
    link = f'''<div class="stack">
<label class="field"><span class="label">Address</span><input name="link" type="url" inputmode="url" maxlength="300" spellcheck="false" autocapitalize="none" value="{val(form_values, "link")}" placeholder="https://example.com/news" data-link-input></label>
<p class="hint">https only: a safe link. People open it from the announcement, in their browser. Leave it empty for no link.</p>
{lang_fields("link_text", form_values, "Words on the link (optional, a few at most)", rows=1)}
</div>'''
    steps = [
        ('The message', 'One line everyone sees once, for something people should know: a service down, a fix on its way.',
         with_preview(words, notice_preview(None), 'At the bottom of the window, for 15 seconds, once')),
        ('A link (optional)', 'Add a page people can open from it, or skip this step.', link),
        ('When', 'Show it now or at a time; take it down by itself, or when you say.',
         timing_fields(ctx, form_values, kind="notice", can_plan=can_plan, plan_why=plan_why, end_label="Taken down", legend=False)
         + _name_box(form_values, 'announcement', '<p class="hint">Each app shows an announcement once per name: a new name shows again to everyone.</p>')),
    ]
    form = (f'<form method="post" action="/notice" class="card flow-card">{csrf}'
            f'<input type="hidden" name="_form" value="notice">'
            f'<div class="card-head"><span class="card-icon">{icon("notice")}</span><div class="card-titles"><h2>{"Show a new announcement" if notice else "Show an announcement"}</h2></div></div>'
            f'{flow(steps, finish="Check the announcement")}</form>')
    panel = (f'<div class="ctx-sec"><h3>{icon("globe")} Six languages and a link</h3><p>Write the words in any of the six languages the app speaks: '
             f'each person sees their own, or English. A link (https only) opens in their browser, with your words on it or the app’s own.</p></div>'
             f'<div class="ctx-sec"><h3>{icon("clock")} Set for later</h3><p>No app waits for an announcement’s start time yet, so one for later is best planned: '
             f'it waits in Plans &amp; timeline and you publish it at its time.</p></div>')
    return layout(ctx, 'Announcements', error_box(error) + now_box + form, panel=panel, panel_title='Good to know',
                  lead='A line of news for everyone using Dannify, in their language.')


# ---------------------------------------------------------------------------
# Updates: required version and emergency fix
# ---------------------------------------------------------------------------


def _release_table(releases: Optional[list[dict[str, Any]]]) -> str:
    if releases is None:
        return '<p class="muted">GitHub did not answer. It is asked again in a while.</p>'
    if not releases:
        return empty('No releases yet', name='chart')
    head = ''.join(f'<th class="num">{esc(name)}</th>' for name in PLATFORMS.values())
    rows = []
    for r in releases:
        per = {p: 0 for p in PLATFORMS}
        have = set()
        for a in r['assets']:
            if a.get('platform') in per:
                per[a['platform']] += a['downloads']
                have.add(a['platform'])
        cells = ''.join(f'<td class="num">{per[p]:,}</td>' if p in have else '<td class="num muted">none</td>' for p in PLATFORMS)
        tag = esc(r['tag_name'])
        rows.append(f'<tr><td><b>{tag}</b>{" " + pill("pre-release", "warn") if r.get("prerelease") else ""}'
                    f'<br><span class="muted small">{esc(r.get("published_at", "")[:10])}</span></td>{cells}'
                    f'<td class="num"><b>{sum(per.values()):,}</b></td></tr>')
    return (f'<div class="table-wrap"><table class="table"><thead><tr><th>Release</th>{head}<th class="num">All</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def updates_page(ctx: Ctx, state: dict[str, Any], releases: Any, values: Optional[Values] = None, error: str = '',
                 which: str = '') -> str:
    csrf = csrf_field(ctx.csrf)
    latest = next((r for r in releases or [] if not r.get('prerelease')), None)
    latest_tag = str(latest['tag_name']).lstrip('vV') if latest else ''
    lst = version_list(releases, 'rel-list')
    attr = ' list="rel-list"' if lst else ''
    required = state.get('required')
    em = state.get('emergency')
    rv = values if which == 'required' else None
    ev = values if which == 'emergency' else None
    req_now = f'<p>{esc(describe.required_line(required))}</p>'
    if required:
        req_now += (f'<form method="post" action="/required/clear" class="inline">{csrf}'
                    f'<button class="btn quiet small" data-busy>{icon("close")}<span>Review: stop requiring it</span></button></form>')
    em_now = f'<p>{esc(describe.emergency_line(em))}</p>'
    if em:
        em_now += (f'<form method="post" action="/emergency/clear" class="inline">{csrf}'
                   f'<button class="btn quiet small" data-busy>{icon("close")}<span>Review: take it back</span></button></form>')
    now_box = ('<div class="grid two">'
               + card('Required version', req_now, name='updates', cls='now-card' + (' warn' if required else ''))
               + card('Emergency fix', em_now, name='bolt', cls='now-card' + (' warn' if em else ''))
               + '</div>')
    boxes = ''.join(
        f'<label class="chip"><input type="checkbox" name="platforms" value="{code}"'
        f'{" checked" if rv and code in (rv.get("platforms") or []) else ""}><span>{esc(name)}</span></label>'
        for code, name in PLATFORMS.items()
    )
    req_steps = [
        ('Which version', 'An app older than this shows only “update to keep using Dannify”, with the button that updates it. '
                          'Make sure the release is out for every platform first.',
         f'<label class="field"><span class="label">Oldest version allowed</span><input name="version" maxlength="40" required value="{val(rv, "version")}" placeholder="{esc(latest_tag or "4.18.0")}"{attr}></label>'
         f'<fieldset class="sub"><legend>Only on</legend><div class="chips">{boxes}</div><p class="hint">None ticked is every platform.</p></fieldset>'),
        ('Why (optional)', 'A few words people see on the update screen.', lang_fields("notes", rv, "Why (optional)", rows=2, legend=False)),
    ]
    em_steps = [
        ('The fix', 'Publish the fix as a release first. Apps between “from” and the fix fetch it straight away; a paused app is offered it too.',
         f'<div class="row"><label class="field"><span class="label">The fix’s version</span><input name="version" maxlength="40" required value="{val(ev, "version")}" placeholder="{esc(latest_tag or "4.18.0")}.1"{attr}></label>'
         f'<label class="field"><span class="label">For apps from</span><input name="from" maxlength="40" value="{val(ev, "from")}" placeholder="any older"{attr}></label></div>'),
        ('What it puts right', 'Apps say this plainly as they fetch the fix.',
         lang_fields("notes", ev, "What it puts right", required=True, rows=2, legend=False)),
    ]
    req_form = (f'<details class="choice big" id="required"{" open" if which == "required" else ""}>'
                f'<summary>{icon("updates")}<span><b>Make older apps update</b><small>Require a version: older apps ask people to update.</small></span></summary>'
                f'<form method="post" action="/required" class="choice-body">{csrf}{flow(req_steps, finish="Check it")}</form></details>')
    em_form = (f'<details class="choice big" id="emergency"{" open" if which == "emergency" else ""}>'
               f'<summary>{icon("bolt")}<span><b>Send an emergency fix</b><small>Apps fetch a fix release straight away.</small></span></summary>'
               f'<form method="post" action="/emergency" class="choice-body">{csrf}{flow(em_steps, finish="Check the fix")}</form></details>')
    body = (error_box(error) + lst + now_box
            + section('What would you like to do?', f'<div class="choices">{req_form}{em_form}</div>')
            + section('Releases', card('Downloads per release', _release_table(releases), name='chart', cls='flat')))
    panel = (f'<div class="ctx-sec"><h3>{icon("info")} Checked against the releases</h3><p>The versions come from the real releases on GitHub (kept for 10 minutes). '
             f'You are warned when a version has no release, is a pre-release, or has no file for a platform you name. Apps older than 4.16.0 read the required version too.</p></div>'
             + (f'<div class="ctx-sec"><h3>{icon("chart")} Latest</h3><p class="big-num">{esc(latest["tag_name"])}</p></div>' if latest else ''))
    return layout(ctx, 'Updates', body, panel=panel, panel_title='Good to know',
                  lead='Send every older app to a version that is safe to use, or push an emergency fix now.')


# ---------------------------------------------------------------------------
# Offline time (the lease)
# ---------------------------------------------------------------------------


def lease_page(ctx: Ctx, state: dict[str, Any], snap: Any, values: Optional[Values] = None, error: str = '') -> str:
    lease = state.get('lease')
    csrf = csrf_field(ctx.csrf)
    if values:
        days = (values.get('days') or [''])[0]
        fresh = (values.get('fresh') or [''])[0] == '1'
    else:
        days = str(lease.get('days')) if isinstance(lease, dict) else str(DEFAULT_LEASE_DAYS)
        fresh = bool(isinstance(lease, dict) and lease.get('fresh') is True)
    presets = [('0', 'Off'), ('7', '7 days'), ('14', '14 days'), ('30', '30 days'), ('60', '60 days'), ('90', '90 days')]
    custom = days if days not in [p for p, _ in presets] else ''
    now_text = describe.lease_line(lease)
    fresh_by = fresh_deadline(state, snap)
    deadline = ''
    if fresh_by:
        kind = 'bad' if fresh_by - ctx.now < 3 * 86400 else 'info'
        deadline = note(f'Fresh files only: sign again before {esc(ctx.both(fresh_by))} ({countdown(fresh_by, ctx.now)}), '
                        f'or every app stops. Every publish signs again.', kind, raw=True)
    built_in = ''
    if lease is not None:
        built_in = (f'<form method="post" action="/lease/built-in" class="inline">{csrf}'
                    f'<button class="btn quiet small" data-busy>{icon("restore")}<span>Review: back to the built-in {DEFAULT_LEASE_DAYS} days</span></button></form>')
    diagram = f'''<svg class="chart lease-d" viewBox="0 0 320 90" role="img" aria-label="Online, then offline for the lease, then stopped until it connects">
<rect class="ld-on" x="4" y="34" width="80" height="22" rx="6"/><text x="44" y="26" text-anchor="middle">heard</text>
<rect class="ld-off" x="88" y="34" width="150" height="22" rx="6"/><text x="163" y="26" text-anchor="middle">offline: the lease</text>
<rect class="ld-stop" x="242" y="34" width="74" height="22" rx="6"/><text x="279" y="26" text-anchor="middle">stops</text>
<text class="ld-small" x="163" y="76" text-anchor="middle">{esc(days if days.isdigit() else DEFAULT_LEASE_DAYS)} days</text></svg>'''
    steps = [
        ('How long', 'Days an app may go without hearing from you. After that it stops, as for a pause, until it connects once. '
                     'So an offline app cannot hide from a pause or a required version for longer than this.',
         f'{diagram}<div class="field"><span class="label">Days</span>'
         f'{chips("days", presets + [("custom", "Other…")], days if not custom else "custom")}'
         f'<label class="field t-custom-days"><span class="label">Other: days</span><input name="days_custom" inputmode="decimal" maxlength="10" value="{esc(custom)}" placeholder="45"></label></div>'),
        ('Fresh files only?', 'Stricter: only a file signed within the time counts.',
         f'<label class="switch"><input type="checkbox" name="fresh" value="1"{" checked" if fresh else ""}><span class="sw-track" aria-hidden="true"></span>'
         f'<span><b>Fresh files only</b><small>Only a file signed within the lease counts: an old signed file put back by someone in the middle does not keep an app going.</small></span></label>'),
        ('What a stopped app says (optional)', 'Leave it empty for the app’s own words.',
         lang_fields("text", values, "What a stopped app says (optional)", rows=2, legend=False)),
    ]
    form = (f'<form method="post" action="/lease" class="card flow-card">{csrf}'
            f'<div class="card-head"><span class="card-icon">{icon("lease")}</span><div class="card-titles"><h2>Set the offline time</h2></div></div>'
            f'{flow(steps, finish="Check the offline time")}</form>')
    body = (error_box(error) + f'<section class="card now-card"><div class="card-head"><span class="card-icon">{icon("lease")}</span>'
            f'<div class="card-titles"><h2>The offline time now</h2></div></div>'
            f'<p class="now-line">{esc(now_text)}</p>{deadline}{built_in}</section>' + form)
    panel = (f'<div class="ctx-sec"><h3>{icon("info")} What it is</h3><p>“Heard” means a good answer from the live host or GitHub. A clock set back gains nothing: '
             f'the app counts the server’s time and how long it has run.</p>'
             f'<p>0 turns it off. Unset, apps from 4.17 use {DEFAULT_LEASE_DAYS} days.</p></div>')
    return layout(ctx, 'Offline time', body, panel=panel, panel_title='Good to know',
                  lead='How long an app may go without hearing from you (the lease).')


# ---------------------------------------------------------------------------
# Room limits
# ---------------------------------------------------------------------------

LIMIT_GROUPS = (
    ('Chat in a room', 'quote', ('edit_window',), 'How long a chat message can still be changed or unsent.'),
    ('Music left paused', 'pause', ('idle_remind', 'idle_end'),
     'When a room whose music is paused is reminded, and then freed. The end has to come after the reminder.'),
    ('What can be sent', 'upload', ('image_max', 'file_max'),
     'How large a picture or a document sent to a room may be. 1.5 MB is 1,500,000 bytes.'),
)


def limits_page(ctx: Ctx, state: dict[str, Any], values: Optional[Values] = None, error: str = '') -> str:
    found = state.get('limits') if isinstance(state.get('limits'), dict) else {}
    effective = livefile.limits_in_force(state)
    csrf = csrf_field(ctx.csrf)
    steps = []
    for title, mark, names, hint in LIMIT_GROUPS:
        fields = ''.join(
            limit_field(n, LIMITS[n], values, effective[n] if n in found and effective[n] == found[n] else None)
            for n in names
        )
        steps.append((title, esc(hint), f'<div class="limit-group">{fields}</div>'))
    form = (f'<form method="post" action="/limits" class="card flow-card" id="limits-form">{csrf}'
            f'<div class="card-head"><span class="card-icon">{icon("gauge")}</span><div class="card-titles"><h2>Change the limits</h2>'
            f'<p class="card-sub">For listening rooms: apps from 5.0 and the rooms relay keep to them. Each is built in until you set it.</p></div></div>'
            f'{flow(steps, finish="Check the limits")}</form>')
    rows = []
    for name, spec in LIMITS.items():
        set_here = name in found
        rows.append((spec['label'], f'{esc(describe.limit_value(name, effective[name]))} '
                                    f'{pill("Set" if set_here else "Built in", "ok" if set_here else "quiet")}'))
    unknown = [k for k in found if k not in LIMITS]
    if unknown:
        rows.append(('Others (a newer app’s)', esc(', '.join(f'{k}: {found[k]}' for k in unknown))))
    built_in = ''
    if found:
        built_in = (f'<form method="post" action="/limits/built-in" class="inline">{csrf}'
                    f'<button class="btn quiet small" data-busy>{icon("restore")}<span>Review: all back to the built-in ones</span></button></form>')
    now_card = (f'<section class="card now-card"><div class="card-head"><span class="card-icon">{icon("gauge")}</span>'
                f'<div class="card-titles"><h2>The limits now</h2></div></div>{kv(rows)}{built_in}</section>')
    panel = (f'<div class="ctx-sec"><h3>{icon("info")} How they go out</h3>'
             f'<p>They go out like any change: the rooms relay takes them at once, and so does every app from 5.0 '
             f'as it takes the change. Apps older than 5.0 have no rooms of this kind.</p><p>Each limit stays between sensible bounds, shown under it.</p></div>')
    return layout(ctx, 'Room limits', error_box(error) + now_card + form, panel=panel, panel_title='Good to know',
                  lead='How long and how much, in listening rooms: edits, music left paused, pictures and documents.')


# ---------------------------------------------------------------------------
# Servers (the services on Render)
# ---------------------------------------------------------------------------

RENDER_STEPS = (
    'On Render, open <b>Account settings</b>, then <b>API keys</b>, and choose <b>Create API key</b>. Call it '
    '“dannify-control”.',
    'Copy the key: it starts with <code>rnd_</code>, and Render shows it only once.',
    'Open the <b>dannify-control</b> service, then <b>Environment</b>, and add a variable: key <code>RENDER_API_KEY</code>, value '
    'the key. Save: the site restarts with it in about a minute.',
    'Come back here. The key is never shown or written to the logs. To stop it, remove the variable or revoke the key on Render.',
)
SERVICE_ACTIONS = {
    'suspend': ('Suspend', 'pause', 'danger',
                'It stops: its pages, its line and its jobs no longer answer until you resume it. Nothing in it is deleted.'),
    'resume': ('Resume', 'play', 'primary', 'It starts again from its last deploy, in about a minute.'),
    'redeploy': ('Deploy again', 'refresh', '', 'Render builds its branch’s newest commit again and swaps it in. '
                 'A web service on the free plan is down for a moment while it does.'),
}


def _service_row(s: Any, ctx: Ctx, this: bool) -> str:
    words, kind = s.deploy_words()
    when = ''
    if s.deploy_at:
        stamp = timefmt.parse_iso(s.deploy_at)
        when = f' · {countdown(stamp, ctx.now)}' if stamp else ''
    commit = f'<br><span class="muted small">{esc(s.deploy_commit)}</span>' if s.deploy_commit else ''
    marks = [pill('Dannify', 'ok', name='check') if s.dannify else pill('Not Dannify', 'quiet')]
    if this:
        marks.append(pill('This site', 'info'))
    state = pill('Suspended', 'bad', name='pause') if s.suspended else pill('Running', 'ok')
    facts = ' · '.join(x for x in (s.kind_words, s.region, s.plan) if x)
    buttons = []
    if s.suspended:
        buttons.append(('resume', 'primary'))
    elif not this:
        buttons.append(('suspend', 'quiet'))
    if not s.suspended:
        buttons.append(('redeploy', 'quiet'))
    actions = ''.join(
        f'<a class="btn small {cls}" href="/services/{esc(s.id)}/{a}">{icon(SERVICE_ACTIONS[a][1])}<span>{esc(SERVICE_ACTIONS[a][0])}…</span></a>'
        for a, cls in buttons
    )
    link = f' <a class="muted small" href="{esc(s.dashboard)}" rel="noopener noreferrer" target="_blank">On Render ↗</a>' if s.dashboard else ''
    return (f'<li class="svc{" mine" if s.dannify else ""}{" stopped" if s.suspended else ""}">'
            f'<div class="svc-head"><span class="svc-i">{icon("host" if s.kind != "static_site" else "globe")}</span>'
            f'<div class="svc-name"><b>{esc(s.name)}</b><span class="muted small">{esc(facts)}</span></div>{state}</div>'
            f'<div class="svc-marks">{" ".join(marks)}</div>'
            f'<p class="small">Last deploy: {pill(words, kind)}{when}{commit}</p>'
            f'<div class="svc-actions">{actions}{link}</div></li>')


def services_page(ctx: Ctx, *, configured: bool, services: Optional[list[Any]], error: str = '',
                  this_sites: frozenset = frozenset()) -> str:
    if not configured:
        steps = ''.join(f'<li>{s}</li>' for s in RENDER_STEPS)
        body = card('Manage the servers here', f'<p>Add <code>RENDER_API_KEY</code> on Render to manage services here: see each one, '
                    f'and suspend, resume or deploy it again, each with a fresh code.</p><ol class="numbered">{steps}</ol>', name='cloud')
    else:
        listing = ''
        if services is not None:
            mine = [s for s in services if s.dannify]
            others = [s for s in services if not s.dannify]
            rows = ''.join(_service_row(s, ctx, s.id in this_sites) for s in mine + others)
            listing = (f'<ul class="svcs">{rows}</ul>' if rows else empty('No servers', 'The key sees no services.', name='cloud'))
            listing = (f'<p class="muted small">{len(mine)} of Dannify’s, {len(others)} other{"s" if len(others) != 1 else ""}. '
                       f'Asked of Render just now (kept 30 seconds).</p>') + listing
        body = error_box(error) + card('Your servers on Render', listing or '<p class="muted">Render did not answer.</p>', name='cloud',
                                       link='/services?fresh=1', link_text='Ask again')
    panel = (f'<div class="ctx-sec"><h3>{icon("info")} What this does</h3><p>Lists every service the API key can see, with its region, plan, '
             f'whether it is suspended and its last deploy.</p><p>Each action is for the one service you pick, and needs a fresh code, '
             f'like a publish. Every one is written to your activity.</p></div>'
             f'<div class="ctx-sec"><h3>{icon("alert")} Careful</h3><p>This site cannot suspend itself from here: nothing could resume it. '
             f'Suspending <b>dannify-relay</b> stops listening rooms and every app’s line; suspending <b>dannify-live</b> leaves apps '
             f'reading GitHub.</p></div>')
    return layout(ctx, 'Servers', body, panel=panel, panel_title='Good to know',
                  lead='The services Dannify runs on (at Render): Dannify’s marked, and anything else in the workspace.')


def service_confirm(ctx: Ctx, service: Any, action: str, *, this: bool, error: str = '') -> str:
    title, mark, kind, what = SERVICE_ACTIONS[action]
    warnings = []
    if not service.dannify:
        warnings.append(f'{service.name} is not one of Dannify’s services.')
    if service.name.lower() == 'dannify-relay' and action != 'resume':
        warnings.append('Every app’s line and every listening room go through this one: they drop while it is down.')
    if service.name.lower() == 'dannify-live' and action == 'suspend':
        warnings.append('Apps from 4.18 read the live host first: suspended, they fall back to GitHub, slower.')
    body = f'''{stepper(("Choose", ) + DONE_STEPS, 1)}{error_box(error)}{warn_list(warnings)}
<div class="confirm-grid">
<section class="card"><div class="card-head"><span class="card-icon">{icon(mark)}</span><div class="card-titles"><h2>{esc(title)}: {esc(service.name)}</h2></div></div>
<p class="now-line">{esc(what)}</p>
{kv([("Service", f"<b>{esc(service.name)}</b> <code>{esc(service.id)}</code>"), ("What it is", esc(" · ".join(x for x in (service.kind_words, service.region, service.plan) if x))),
     ("Now", "Suspended" if service.suspended else "Running")])}
</section>
<section class="card sign-card"><div class="card-head"><span class="card-icon">{icon("key")}</span><div class="card-titles"><h2>Confirm with a code</h2></div></div>
<form method="post" action="/services/{esc(service.id)}/{esc(action)}" class="stack">{csrf_field(ctx.csrf)}
{stepup(button=f"{title} {service.name}", danger=kind == "danger", autofocus=True)}
</form>
<p><a class="btn quiet small" href="/services">Cancel</a></p>
</section></div>'''
    ctx.here = ctx.here or '/services'
    return layout(ctx, f'{title}: {service.name}', body, lead='Only this service, and only with a fresh code.')


# ---------------------------------------------------------------------------
# Lyrics people sent
# ---------------------------------------------------------------------------


def _at(seconds: Any) -> str:
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
        return ''
    whole = int(seconds)
    return f'{whole // 60}:{whole % 60:02d}'


def _lyrics_head(e: dict[str, Any], ctx: Ctx, *, link: bool = True) -> str:
    title = esc(e.get('title') or '(no title)')
    if link:
        title = f'<a href="/lyrics/{esc(e["id"])}">{title}</a>'
    synced = pill('Synced', 'ok', name='clock') if e.get('synced') else pill('Plain', 'quiet')
    lines = len(e.get('lines') or []) or int(e.get('lines_count') or 0)
    video = (f'<a class="muted small" href="https://www.youtube.com/watch?v={esc(e["video_id"])}" rel="noopener noreferrer" '
             f'target="_blank">{esc(e["video_id"])} ↗</a>')
    sent = int(e.get('received_at') or 0)
    return (f'<div class="ly-head"><div><b class="ly-title">{title}</b><span class="muted"> · {esc(e.get("artist") or "unknown artist")}</span></div>'
            f'<div class="ly-meta">{synced}<span class="muted small">{lines} lines · {video} · from app {esc(str(e.get("from_app", ""))[:8])}… · '
            f'{countdown(sent, ctx.now) if sent else ""}</span></div></div>')


def _lines(e: dict[str, Any], limit: int = 0) -> str:
    lines = e.get('lines') or []
    shown = lines[:limit] if limit else lines
    rows = ''.join(f'<li><span class="ly-t">{esc(_at(l.get("t")))}</span><span>{esc(l.get("text") or "")}</span></li>'
                   for l in shown if isinstance(l, dict))
    more = f'<li class="ly-more muted small">… and {len(lines) - limit} more</li>' if limit and len(lines) > limit else ''
    return f'<ol class="ly-lines">{rows}{more}</ol>'


LYRICS_TABS = (('waiting', 'Waiting'), ('approved', 'Approved'), ('rejected', 'Rejected'))


def lyrics_page(ctx: Ctx, *, box: Any, tab: str, setup: str = '', error: str = '', served: Optional[int] = None,
                hook: bool = True) -> str:
    counts = {'waiting': len(box.waiting()), 'approved': len(box.approved()), 'rejected': len(box.rejected())}
    tabs = ''.join(
        f'<a class="tab{" on" if key == tab else ""}" href="/lyrics?tab={key}"{CURRENT if key == tab else ""}>'
        f'<span>{esc(label)}</span><span class="tab-n">{counts[key]}</span></a>'
        for key, label in LYRICS_TABS
    )
    csrf = csrf_field(ctx.csrf)
    off = note(setup, 'warn') if setup else ''
    tick_all = '<button type="button" class="btn quiet small js-only" data-tick-all>Tick all</button>'
    if tab == 'waiting':
        items = box.waiting()
        rows = ''.join(
            f'<li class="ly"><label class="ly-pick"><input type="checkbox" name="id" value="{esc(e["id"])}">'
            f'<span class="visually-hidden">Pick {esc(e.get("title", ""))}</span></label>'
            f'<div>{_lyrics_head(e, ctx)}{_lines(e, 4)}<a class="more small" href="/lyrics/{esc(e["id"])}">Read every line{icon("chevron")}</a></div></li>'
            for e in items
        )
        if rows:
            buttons = (f'<button class="btn primary" name="decision" value="approve" data-busy>{icon("check")}<span>Approve the ticked</span></button>'
                       f'<button class="btn danger" name="decision" value="reject" data-busy>{icon("close")}<span>Reject the ticked</span></button>')
            listing = (f'<form method="post" action="/lyrics/decide" class="stack" data-ticks>{csrf}<input type="hidden" name="tab" value="waiting">'
                       f'<div class="list-head"><p class="hint">1. Tick the ones to decide on. 2. Type a code and approve or reject.</p>{tick_all}</div>'
                       f'<ul class="lys">{rows}</ul><fieldset class="plainfs decide-box"{" disabled" if setup else ""}>{stepup(buttons=buttons)}</fieldset></form>')
        else:
            listing = empty('All caught up', 'Nothing is waiting. Lyrics people send from the app come here first.', name='inbox')
    elif tab == 'approved':
        items = box.approved()
        rows = ''.join(
            f'<li class="ly"><label class="ly-pick"><input type="checkbox" name="id" value="{esc(e["id"])}">'
            f'<span class="visually-hidden">Pick {esc(e.get("title", ""))}</span></label>'
            f'<div>{_lyrics_head(e, ctx)}<p class="muted small">Approved {countdown(int(e.get("approved_at") or 0), ctx.now)}</p></div></li>'
            for e in items
        )
        if rows:
            buttons = f'<button class="btn quiet" name="decision" value="withdraw" data-busy>{icon("restore")}<span>Take back the ticked</span></button>'
            listing = (f'<form method="post" action="/lyrics/decide" class="stack" data-ticks>{csrf}<input type="hidden" name="tab" value="approved">'
                       f'<div class="list-head"><p class="hint">Tick any to take back: the apps stop showing them.</p>{tick_all}</div>'
                       f'<ul class="lys">{rows}</ul><fieldset class="plainfs decide-box"{" disabled" if setup else ""}>{stepup(buttons=buttons)}</fieldset></form>')
        else:
            listing = empty('None approved yet', 'Lyrics you approve are listed here.', name='mic')
    else:
        items = box.rejected()
        rows = ''.join(
            f'<li class="ly"><div>{_lyrics_head(e, ctx, link=False)}<p class="muted small">{esc(str(e.get("why") or "rejected").capitalize())} '
            f'{countdown(int(e.get("decided_at") or 0), ctx.now)}</p></div></li>'
            for e in items
        )
        listing = f'<ul class="lys">{rows}</ul>' if rows else empty('None rejected', name='check')
    body = (f'<nav class="tabs" aria-label="Lyrics">{tabs}</nav>{off}{error_box(error)}'
            + card({'waiting': 'Waiting for you', 'approved': 'Approved', 'rejected': 'Rejected lately'}[tab], listing, name='mic'))
    version = box.published[0]
    out = (f'Version {version} goes out now' if version else 'Nothing approved yet')
    on_host = (f'; the live host serves version {served}.' if served is not None else '; the live host has not said which it serves.')
    rebuild = '' if hook else ' Without LIVE_DEPLOY_HOOK, the live host takes it only at its next build.'
    panel = (f'<div class="ctx-sec"><h3>{icon("info")} Where these come from</h3><p>People send lyrics from the app; the rooms relay passes '
             f'them here. Nothing reaches anyone else until you approve it.</p><p>Approving keeps them, sealed, in your state repository, '
             f'and sends them to the apps: signed with the control key, through the live host, within a couple of minutes. '
             f'Rejecting keeps only the title, not the lines.</p></div>'
             f'<div class="ctx-sec"><h3>{icon("host")} To the apps</h3><p>{esc(out + on_host + rebuild)}</p></div>'
             f'<div class="ctx-sec"><h3>{icon("key")} A fresh code</h3><p>Approving, rejecting and taking back need a fresh code, like a '
             f'publish. Tick several to do them with one code.</p></div>')
    return layout(ctx, 'Lyrics', body, panel=panel, panel_title='Good to know', lead='Lyrics people sent from the app, to approve or reject.')


def lyrics_review(ctx: Ctx, entry: dict[str, Any], *, setup: str = '', error: str = '') -> str:
    csrf = csrf_field(ctx.csrf)
    status = entry.get('status')
    if status == 'waiting':
        buttons = (f'<button class="btn primary" name="decision" value="approve" data-busy>{icon("check")}<span>Approve</span></button>'
                   f'<button class="btn danger" name="decision" value="reject" data-busy>{icon("close")}<span>Reject</span></button>')
    elif status == 'approved':
        buttons = f'<button class="btn quiet" name="decision" value="withdraw" data-busy>{icon("restore")}<span>Take back</span></button>'
    else:
        buttons = ''
    decide = ''
    if buttons:
        decide = (f'<section class="card sign-card"><div class="card-head"><span class="card-icon">{icon("key")}</span><div class="card-titles"><h2>Decide</h2>'
                  f'<p class="card-sub">Read every line, then type a code.</p></div></div>'
                  f'<form method="post" action="/lyrics/decide" class="stack">{csrf}<input type="hidden" name="id" value="{esc(entry["id"])}">'
                  f'<input type="hidden" name="tab" value="{esc(status)}"><input type="hidden" name="from" value="review">'
                  f'<fieldset class="plainfs"{" disabled" if setup else ""}>'
                  f'{stepup(buttons=buttons, autofocus=True)}</fieldset></form></section>')
    state = {'waiting': pill('Waiting', 'warn'), 'approved': pill('Approved', 'ok', name='check')}.get(status, pill('Rejected', 'quiet'))
    lines = _lines(entry) if entry.get('lines') else '<p class="muted">Only the title is kept of a rejected one.</p>'
    body = (f'<p><a class="back-link" href="/lyrics?tab={esc(status or "waiting")}">{icon("back")}<span>Back to the list</span></a></p>'
            f'{note(setup, "warn") if setup else ""}{error_box(error)}<div class="confirm-grid">'
            f'<section class="card"><div class="card-head"><span class="card-icon">{icon("mic")}</span><div class="card-titles"><h2>The lyrics</h2></div>{state}</div>'
            f'{_lyrics_head(entry, ctx, link=False)}{lines}'
            f'</section>{decide}</div>')
    return layout(ctx, entry.get('title') or 'Lyrics', body, lead='Read every line before you decide.')


# ---------------------------------------------------------------------------
# Plans & timeline
# ---------------------------------------------------------------------------


def timeline_page(ctx: Ctx, state: dict[str, Any], plans: list[dict[str, Any]], *, span: str, can_plan: bool,
                  plan_why: str, lock: Optional[dict], snap: Any) -> str:
    fresh_by = fresh_deadline(state, snap)
    items = timeline_items(state, plans, ctx, lock, fresh_by)
    ranges = ''.join(f'<a class="seg-link{" on" if key == span else ""}" href="/timeline?span={key}">{label}</a>'
                     for key, label in (('1d', '24 hours'), ('7d', '7 days'), ('30d', '30 days')))
    legend = ('<ul class="legend row-legend">'
              '<li><i class="sw sw-pause"></i>Pause</li><li><i class="sw sw-off"></i>A part off</li><li><i class="sw sw-notice"></i>Announcement</li>'
              '<li><i class="sw sw-welcome"></i>Welcome back</li><li><i class="sw sw-plan"></i>Plan (not out yet)</li><li><i class="sw sw-lock"></i>Sign-in locked</li>'
              '<li><i class="sw sw-lease"></i>Sign again by</li></ul>')
    chart = (f'<div class="seg links">{ranges}</div><div class="gantt-wrap">{charts.timeline(items, ctx.now, ctx.tz, span)}</div>'
             f'{legend}<p class="hint">An arrow means it holds until undone.</p>')
    plan_rows = []
    for plan in plans:
        due = plan.get('due', 0)
        is_due = due <= ctx.now + 600
        plan_rows.append(
            f'<li class="plan{" due" if is_due else ""}"><div class="plan-b"><b>{esc(describe.on_screen(plan.get("title", "")))}</b>'
            f'<span class="muted small">{esc(plan.get("what", ""))}</span><span class="small">Due {moment(due, ctx)}</span></div>'
            f'<div class="plan-a"><form method="post" action="/plans/{esc(plan["id"])}/run" class="inline">{csrf_field(ctx.csrf)}'
            f'<button class="btn {"primary" if is_due else ""} small" data-busy>{icon("bolt")}<span>Review &amp; publish{" now" if not is_due else ""}</span></button></form>'
            f'<a class="btn quiet small" href="/plans/{esc(plan["id"])}.ics" download>{icon("calendar")}<span>Calendar</span></a>'
            f'<form method="post" action="/plans/{esc(plan["id"])}/drop" class="inline">{csrf_field(ctx.csrf)}'
            f'<button class="btn quiet small">{icon("close")}<span>Remove</span></button></form></div></li>'
        )
    plans_html = (f'<ul class="plans">{"".join(plan_rows)}</ul>' if plan_rows else
                  empty('No plans', 'When you set a pause, a switch or an announcement for later, choose “Plan it” to keep it here.',
                        name='calendar'))
    if not can_plan:
        plans_html = note(plan_why, 'warn') + plans_html
    body = ('<div class="grid two">'
            + card('Plans', plans_html + '<p class="hint">This site sleeps on Render’s free plan, so it cannot publish by itself at a time: '
                   'a plan waits for you, and every publish needs a fresh code anyway. The home page shows plans when they are due; the calendar file reminds you.</p>',
                   name='calendar')
            + card('Coming up', upcoming(items, ctx), name='clock')
            + '</div>'
            + card('Timeline', chart, name='timeline', cls='flat'))
    return layout(ctx, 'Plans & timeline', body,
                  lead='Everything set for a time, at a glance: what is in force, what starts and ends by itself, and what you planned.')


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------


def _pretty(raw: bytes) -> str:
    try:
        return json.dumps(json.loads(raw.decode('utf-8')), indent=2, ensure_ascii=False)
    except (ValueError, UnicodeDecodeError):
        return raw.decode('utf-8', 'replace')


def _diff(old: bytes, new: bytes) -> str:
    lines = difflib.unified_diff(_pretty(old).splitlines() if old else [], _pretty(new).splitlines(), lineterm='', n=2)
    out = []
    for line in list(lines)[2:]:
        cls = 'add' if line.startswith('+') else 'del' if line.startswith('-') else 'hunk' if line.startswith('@@') else ''
        out.append(f'<span class="{cls}">{esc(line)}</span>')
    return f'<pre class="diff">{chr(10).join(out) or esc("(the same)")}</pre>'


def history_page(ctx: Ctx, entries: list[dict[str, Any]], *, source: str, restorable: bool) -> str:
    rows = []
    for index, entry in enumerate(entries):
        older = entries[index + 1] if index + 1 < len(entries) else None
        fields = entry.get('fields') or {}
        before = (older or {}).get('fields') or {}
        changed, _ = describe.changes(livefile.in_force(before, entry['t'])[0], livefile.in_force(fields, entry['t'])[0], entry['t'])
        said = ''.join(f'<li>{esc(c)}</li>' for c in changed) or '<li>Signed again, nothing else changed.</li>'
        restore = ''
        if restorable and index > 0 and entry.get('raw'):
            restore = (f'<form method="post" action="/history/restore" class="inline">{csrf_field(ctx.csrf)}'
                       f'<input type="hidden" name="version" value="{entry["v"]}">'
                       f'<button class="btn small" data-busy>{icon("restore")}<span>Restore this state…</span></button></form>')
        badges = []
        if index == 0:
            badges.append(pill('In force', 'ok'))
        rows.append(f'''<li class="hist" id="v{entry["v"]}">
<div class="hist-dot" aria-hidden="true"></div>
<details class="hist-card"{" open" if index == 0 else ""}><summary><span class="hist-s"><b>{esc(describe.on_screen(entry["s"]))}</b>
<span class="hist-t muted small">v{entry["v"]} · {esc(ctx.both(entry["t"]))} · {countdown(entry["t"], ctx.now)}</span></span>{" ".join(badges)}</summary>
<div class="hist-body"><h3>What changed</h3><ul class="plain">{said}</ul>
{restore}
{tech("The file, line by line", _diff(older.get("raw", b"") if older else b"", entry.get("raw", b"")) + (f'<p class="small muted">Commit <code>{esc(entry["commit"][:10])}</code></p>' if entry.get("commit") else ""))}
</div></details></li>''')
    listing = (f'<ol class="hist-list">{"".join(rows)}</ol>' if rows else
               f'<section class="card">{empty("Nothing published yet", "Every change you publish is kept here, with the way back.", name="history")}</section>')
    body = listing + f'<p class="hint source-note">{icon("info")} {esc(source)}</p>'
    panel = (f'<div class="ctx-sec"><h3>{icon("restore")} Restoring</h3><p>“Restore this state” puts everything back as that version had it, signed now as the next version. '
             f'What has ended since (a pause whose time is up) is left out, and you check it all before it goes out.</p></div>'
             f'<div class="ctx-sec"><h3>{icon("history")} Where this comes from</h3><p>Every change this site publishes is kept in the state repository, so the history '
             f'does not depend on the public repository.</p></div>')
    return layout(ctx, 'History', body, panel=panel, panel_title='Good to know',
                  lead='Every change you published, newest first, in plain words; and the way back to any of them.')


# ---------------------------------------------------------------------------
# Security (the account)
# ---------------------------------------------------------------------------

ACCOUNT_TABS = (
    ('/account', 'Overview', 'account'),
    ('/account/password', 'Password', 'key'),
    ('/account/2fa', 'Authenticator', 'qr'),
    ('/account/recovery', 'Recovery codes', 'lock'),
    ('/account/sessions', 'Signed in', 'devices'),
)


def _account_tabs(here: str) -> str:
    links = ''.join(
        f'<a class="tab{" on" if href == here else ""}" href="{href}"{CURRENT if href == here else ""}>{icon(name)}<span>{esc(label)}</span></a>'
        for href, label, name in ACCOUNT_TABS
    )
    return f'<nav class="tabs" aria-label="Security">{links}</nav>'


def _account_layout(ctx: Ctx, here: str, title: str, body: str, *, setup: str, error: str = '', panel: str = '') -> str:
    off = note(setup, 'warn') if setup else ''
    panel = panel or (f'<div class="ctx-sec"><h3>{icon("account")} Every change is guarded</h3><p>Each one needs a fresh code from your authenticator '
                      f'(or a recovery code), is saved in your private state repository before it is used, and is written to your activity.</p>'
                      f'<p>A new password, phrase or authenticator signs out every other session.</p></div>')
    ctx.here = '/account'
    return layout(ctx, 'Security', _account_tabs(here) + off + error_box(error) + body, panel=panel, panel_title='How it is kept',
                  lead=title)


def _disabled(setup: str) -> str:
    return ' disabled' if setup else ''


def account_page(ctx: Ctx, *, account: Any, sessions: int, setup: str, audit: list[dict[str, Any]], error: str = '',
                 lock_code: str = '') -> str:
    creds = account.creds
    since = creds.since

    def changed(key: str) -> str:
        return f'changed {countdown(since[key], ctx.now)}' if key in since else 'as set up on Render'

    lock = account.locked()
    csrf = csrf_field(ctx.csrf)
    left = account.recovery_left()
    tiles = ''.join([
        f'<a class="tile" href="/account/password">{icon("key")}<b>Password</b><span>{changed("password")}</span></a>',
        f'<a class="tile" href="/account/password">{icon("quote")}<b>Security phrase</b><span>{changed("phrase")}</span></a>',
        f'<a class="tile" href="/account/password">{icon("user")}<b>Username</b><span>{esc(creds.user)}</span></a>',
        f'<a class="tile" href="/account/2fa">{icon("qr")}<b>Authenticator</b><span>{changed("totp")}</span></a>',
        f'<a class="tile{" warn" if not left else ""}" href="/account/recovery">{icon("lock")}<b>Recovery codes</b>'
        f'<span>{left} left</span></a>',
        f'<a class="tile" href="/account/sessions">{icon("devices")}<b>Signed in</b><span>{sessions} session{"s" if sessions != 1 else ""} open</span></a>',
    ])
    if lock:
        until = lock.get('until')
        lock_body = (f'<p>{pill("Locked", "bad", name="lock")} No one can sign in'
                     f'{" until " + moment(until, ctx) if until else " until you unlock it"}. Sessions already open keep working.</p>'
                     f'<form method="post" action="/account/unlock" class="stack">{csrf}{stepup(button="Unlock signing in")}</form>')
    else:
        lock_body = (f'<p class="muted">Refuse every sign-in, from anywhere, until you turn it off: for when you think your password and phone are both at risk. '
                     f'Sessions already open (this one) keep working.</p>'
                     f'<form method="post" action="/account/lock" class="stack">{csrf}'
                     f'<div class="field"><span class="label">Until</span>{seg("end", [("none", "I unlock it"), ("at", "A time")], "none", cls="t-end")}'
                     f'<div class="t-when t-end-at"><input type="datetime-local" name="end_at" value="{timefmt.to_input(ctx.now + 86400, ctx.tz)}"></div></div>'
                     f'<fieldset class="locked-fs"{_disabled(setup)}>{stepup(button="Lock signing in", danger=True)}</fieldset></form>')
    code_box = ''
    if lock_code:
        code_box = note(f'Locked. Keep this lock code somewhere safe: <code class="big">{esc(lock_code)}</code>. If you are ever signed out '
                        f'while locked, set UNLOCK_SITE={esc(lock_code)} on Render and restart the site to lift the lock (then remove it).', 'warn', raw=True)
    rows = ''.join(
        f'<li><span class="ev-dot{" bad" if a.get("bad") else ""}" aria-hidden="true"></span><div><b>{esc(describe.on_screen(a.get("w", "")))}</b><br><span class="muted small">'
        f'{esc(ctx.both(a["t"]))} · {esc(a.get("ua", ""))} {esc(a.get("ip", ""))}</span></div></li>'
        for a in sorted(audit, key=lambda e: -e.get('t', 0))[:25]
    )
    body = (f'<div class="tiles">{tiles}</div>'
            + code_box
            + card('Your activity', f'<ol class="events">{rows}</ol>' if rows else empty('Nothing yet', name='activity'), name='activity',
                   sub='Every sign-in and every change, newest first.')
            + card('Lock signing in', lock_body, name='lock', cls='danger-zone')
            + tech('Where your account lives', f'<p>{esc(account.where())}</p>'))
    return _account_layout(ctx, '/account', 'Your password, phrase, username, authenticator, recovery codes, where you are signed in, and the lock.',
                           body, setup=setup, error=error)


def password_page(ctx: Ctx, *, setup: str, user: str, error: str = '', which: str = '') -> str:
    csrf = csrf_field(ctx.csrf)
    dis = _disabled(setup)
    pw = f'''<form method="post" action="/account/password" class="stack">{csrf}<fieldset{dis} class="stack plainfs">
<label class="field"><span class="label">Your password now</span><input type="password" name="current" autocomplete="current-password" maxlength="1024" required></label>
<label class="field"><span class="label">New password</span><input type="password" name="new" autocomplete="new-password" minlength="12" maxlength="1024" required data-strength></label>
<div class="meter" aria-hidden="true"><i></i></div>
<label class="field"><span class="label">The new password again</span><input type="password" name="repeat" autocomplete="new-password" maxlength="1024" required></label>
<p class="hint">At least 12 characters; a few unusual words together are strong and easy to keep.</p>
{stepup(button="Change the password")}</fieldset></form>'''
    ph = f'''<form method="post" action="/account/phrase" class="stack">{csrf}<fieldset{dis} class="stack plainfs">
<label class="field"><span class="label">Your phrase now</span><input type="password" name="current" autocomplete="off" maxlength="1024" required></label>
<label class="field"><span class="label">New phrase</span><input type="password" name="new" autocomplete="off" minlength="16" maxlength="1024" required></label>
<label class="field"><span class="label">The new phrase again</span><input type="password" name="repeat" autocomplete="off" maxlength="1024" required></label>
<p class="hint">Three words or more, 16 characters or more. Extra spaces between words do not count.</p>
{stepup(button="Change the phrase")}</fieldset></form>'''
    un = f'''<form method="post" action="/account/username" class="stack">{csrf}<fieldset{dis} class="stack plainfs">
<label class="field"><span class="label">New username</span><input name="new" autocomplete="username" autocapitalize="none" spellcheck="false" maxlength="64" required placeholder="{esc(user)}"></label>
<label class="field"><span class="label">Your password</span><input type="password" name="current" autocomplete="current-password" maxlength="1024" required></label>
{stepup(button="Change the username")}</fieldset></form>'''
    choices = (f'<div class="choices">'
               f'<details class="choice big" id="password"><summary>{icon("key")}<span><b>Change the password</b><small>Your password now, the new one twice, and a code.</small></span></summary><div class="choice-body">{pw}</div></details>'
               f'<details class="choice big" id="phrase"><summary>{icon("quote")}<span><b>Change the security phrase</b><small>The second secret you sign in with.</small></span></summary><div class="choice-body">{ph}</div></details>'
               f'<details class="choice big" id="username"><summary>{icon("user")}<span><b>Change the username</b><small>Now: {esc(user)}</small></span></summary><div class="choice-body">{un}</div></details>'
               f'</div>')
    return _account_layout(ctx, '/account/password', 'Change what you sign in with: pick one.', choices, setup=setup, error=error)


def totp_page(ctx: Ctx, *, setup: str, pending: Optional[dict[str, str]], since: Optional[float], error: str = '') -> str:
    csrf = csrf_field(ctx.csrf)
    if pending:
        secret = pending['secret']
        grouped = ' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))
        body = f'''{stepper(("Make a new key", "Add it to your app", "Prove it works"), 1)}
<div class="grid two">
<section class="card qr-card"><div class="card-head"><span class="card-icon">{icon("qr")}</span><div class="card-titles"><h2>Add the new one</h2></div></div>
<p class="muted">Scan this with your authenticator app, or type the key into it. Keep the old one until this is done: it still works.</p>
<div class="qr-wrap">{pending["svg"]}</div>
<p class="label">Or type this key</p><p class="secret"><code data-copy>{esc(grouped)}</code>
<button type="button" class="btn quiet small" data-copy-btn>{icon("app")}<span>Copy</span></button></p>
<details class="more-box"><summary>The address (for apps that take a link)</summary><p class="break"><code>{esc(pending["uri"])}</code></p></details>
</section>
<section class="card"><div class="card-head"><span class="card-icon">{icon("check")}</span><div class="card-titles"><h2>Prove it works</h2></div></div>
<form method="post" action="/account/2fa/finish" class="stack">{csrf}
<label class="field"><span class="label">A code from the NEW entry in your app</span><input class="code-input big" name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9 ]{{6,7}}" maxlength="7" required autofocus></label>
<p class="hint">Only then does the new one replace the old. Every other session is signed out.</p>
<button class="btn primary big" data-busy>Switch to the new authenticator</button></form>
<form method="post" action="/account/2fa/cancel" class="inline">{csrf}<button class="btn quiet small">Cancel: keep the old one</button></form>
</section></div>'''
    else:
        when = f'Your authenticator was set {countdown(since, ctx.now)}.' if since else 'Your authenticator is the one set up on Render.'
        body = card('Replace your authenticator', f'''<p>{when}</p><p class="muted">For a new phone, or if the secret may have been seen. You get a new key
(a QR code drawn here, never by anyone else); the old one keeps working until a code from the new one proves it is in your app.</p>
<form method="post" action="/account/2fa/start" class="stack">{csrf}<fieldset{_disabled(setup)} class="stack plainfs">
{stepup(label="A code from your authenticator now (or a recovery code)", button="Make a new key")}</fieldset></form>''', name='qr')
    return _account_layout(ctx, '/account/2fa', 'The app that gives you one-time codes, to sign in and to confirm changes.', body,
                           setup=setup, error=error)


def recovery_page(ctx: Ctx, *, setup: str, account: Any, error: str = '') -> str:
    items = sorted(account.creds.recovery, key=lambda r: (r['i'] - 1) % 10)
    cells = ''.join(
        f'<li class="{"used" if r.get("used") else ""}"><b>#{r["i"]}</b><span>{"used " + countdown(r["used"], ctx.now) if r.get("used") else "unused"}</span></li>'
        for r in items
    )
    made = account.creds.since.get('recovery')
    status = (f'<p>{account.recovery_left()} of {len(items)} left, made {countdown(made, ctx.now)}.</p><ul class="rc-grid">{cells}</ul>' if items
              else note('You have no recovery codes. Make them now: they are how you get in if you lose your phone.', 'warn'))
    body = card('Recovery codes', f'''{status}
<p class="muted">Each code works once, instead of a code from your authenticator, to sign in or to confirm a change. They are kept only as scrypt hashes: they are shown once, when made.</p>
<form method="post" action="/account/recovery" class="stack">{csrf_field(ctx.csrf)}<fieldset{_disabled(setup)} class="stack plainfs">
{stepup(button="Make 10 new codes" + (" (the old ones stop working)" if items else ""))}</fieldset></form>''', name='lock')
    return _account_layout(ctx, '/account/recovery', 'Your way in when your phone is lost.', body, setup=setup, error=error)


def recovery_show(ctx: Ctx, codes: list[str]) -> str:
    cells = ''.join(f'<li><code>{esc(c)}</code></li>' for c in codes)
    text = esc('\n'.join(codes))
    body = f'''<section class="card show-once">
<div class="card-head"><span class="card-icon">{icon("lock")}</span><div class="card-titles"><h2>Your new recovery codes</h2></div>{pill("Shown once", "warn")}</div>
<p>Write them down or print them, and keep them away from your phone. This page will not show them again.</p>
<ol class="codes">{cells}</ol>
<textarea class="visually-hidden" data-copy readonly aria-hidden="true" tabindex="-1">{text}</textarea>
<div class="row-btns"><button type="button" class="btn" data-copy-btn>{icon("app")}<span>Copy all</span></button>
<button type="button" class="btn quiet" data-print>{icon("file")}<span>Print</span></button>
<a class="btn primary" href="/account/recovery">I have kept them</a></div>
</section>'''
    return _account_layout(ctx, '/account/recovery', 'Keep these safe.', body, setup='')


def sessions_page(ctx: Ctx, *, sessions: list[Any], current: Any, signins: list[dict[str, Any]], error: str = '') -> str:
    csrf = csrf_field(ctx.csrf)
    rows = []
    for s in sessions:
        this = s is current
        end = '' if this else (f'<form method="post" action="/account/sessions/end" class="inline">{csrf}'
                               f'<input type="hidden" name="session" value="{esc(s.handle)}"><button class="btn quiet small">Sign it out</button></form>')
        rows.append(f'<li class="sess{" this" if this else ""}"><span class="sess-i">{icon("devices")}</span><div><b>{esc(s.browser or "A browser")}</b>'
                    f'{" " + pill("This one", "ok") if this else ""}<br><span class="muted small">{esc(s.address)} · signed in {countdown(s.created, ctx.now)}'
                    f' · last seen {countdown(s.seen, ctx.now)}</span></div>{end}</li>')
    others = ''
    if len(sessions) > 1:
        others = (f'<form method="post" action="/account/sessions/others" class="inline">{csrf}'
                  f'<button class="btn danger small">{icon("signout")}<span>Sign out every other session</span></button></form>')
    hist = ''.join(
        f'<tr class="{"bad-row" if not str(e.get("r", "")).startswith("ok") else ""}"><td>{esc(ctx.both(e["t"]))}</td><td>{esc(e.get("ip", ""))}</td>'
        f'<td>{esc(e.get("ua", ""))}</td><td>{pill(e.get("r", ""), "ok" if str(e.get("r", "")).startswith("ok") else "bad")}</td></tr>'
        for e in reversed(signins[-60:])
    )
    body = (card('Where you are signed in', f'<ul class="sessions">{"".join(rows)}</ul>{others}'
                 '<p class="hint">At most five at a time; a session ends after 15 minutes without use, and 8 hours after signing in.</p>', name='devices')
            + card('Every try to sign in', f'<div class="table-wrap"><table class="table"><thead><tr><th>When</th><th>From</th><th>Browser</th><th>Result</th></tr></thead>'
                   f'<tbody>{hist}</tbody></table></div>' if hist else empty('None kept yet', name='activity'), name='activity'))
    return _account_layout(ctx, '/account/sessions', 'Where you are signed in, and every try to sign in.', body, setup='', error=error)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


def settings_page(ctx: Ctx, *, info: list[tuple[str, str]], zones: tuple[str, ...]) -> str:
    csrf = csrf_field(ctx.csrf)
    options = ''.join(f'<option value="{esc(z)}"{" selected" if z == ctx.tz else ""}>{esc(z)} ({esc(timefmt.offset(ctx.now, z))})</option>'
                      for z in (zones if ctx.tz in zones else (ctx.tz, *zones)))
    form = f'''<form method="post" action="/settings" class="stack">{csrf}
<label class="field"><span class="label">{icon("globe")} Your time zone</span><select name="tz">{options}</select>
<span class="hint">Times are shown in it, with UTC beside them, and the times you type are read in it. Now: {esc(ctx.both(ctx.now))}.</span></label>
<div class="field"><span class="label">{icon("sparkles")} Light or dark</span>{seg("theme", [("auto", "As my device says"), ("light", "Light"), ("dark", "Dark")], ctx.theme)}</div>
<div class="field"><span class="label">{icon("refresh")} Motion</span>{seg("motion", [("auto", "As my device says"), ("full", "Full"), ("reduce", "Calm")], ctx.motion)}</div>
<label class="field"><span class="label">Language of this site</span><select name="lang"><option value="en" selected>English</option></select>
<span class="hint">What the apps show is written in six languages on each page.</span></label>
<div class="form-foot"><button class="btn primary big">Save</button></div></form>'''
    body = card('How this site looks to you', form, name='settings') + tech('How this site is set up', kv(info), open_=False)
    return layout(ctx, 'Settings', body, lead='Your time zone, light or dark, and motion.')


# ---------------------------------------------------------------------------
# Check and confirm, and after
# ---------------------------------------------------------------------------

REVIEW_STEPS = ('Your choices',) + DONE_STEPS
# What a change does to the apps, if it is a stop: its button is red.
DANGER_KINDS = {'pause', 'off', 'required', 'emergency', 'restore'}


def confirm(ctx: Ctx, pid: str, proposal: Any, *, mirror: bool, hook: bool, error: str = '') -> str:
    changed = ''.join(f'<li>{icon("arrow")}<span>{esc(line)}</span></li>' for line in proposal.changed) or \
        f'<li>{icon("refresh")}<span>Nothing changes: the same, signed again.</span></li>'
    kept = ''.join(f'<li>{esc(line)}</li>' for line in proposal.kept) or '<li>Nothing else is in force.</li>'
    gone = ''.join(f'<li>{esc(line)}</li>' for line in proposal.gone)
    gone_box = f'<h3>Ended by itself, left out</h3><ul class="plain">{gone}</ul>' if gone else ''
    pretty = _pretty(proposal.raw)
    preview = ''
    state = proposal.state
    if proposal.kind in ('pause',) and isinstance(state.get('pause'), dict):
        preview = pause_preview(state['pause'].get('text'), until=state['pause'].get('until'), now=ctx.now)
    elif proposal.kind == 'notice' and isinstance(state.get('notice'), dict):
        preview = notice_preview(state['notice'].get('text'), link=state['notice'].get('link'),
                                 link_text=state['notice'].get('link_text'))
    elif proposal.kind == 'resume' and isinstance(state.get('welcome'), dict):
        preview = welcome_preview(state['welcome'].get('text'))
    preview_html = (f'<figure class="review-preview">{preview}<figcaption class="hint">What people see, roughly</figcaption></figure>'
                    if preview else '')
    kept_count = len(proposal.kept)
    details = tech('Technical details: where it goes, and the exact file',
                   f'<h3>Goes to</h3>{_publish_where(mirror, hook)}'
                   f'<h3>The file, exactly as it will be signed</h3><pre class="json">{esc(pretty)}</pre>'
                   f'<p class="small muted">Version {esc(proposal.version)}, signed {esc(ctx.both(proposal.signed_at))}. SHA-256 <code class="break">{esc(proposal.sha256)}</code>.<br>'
                   f'Recorded as “{esc(proposal.message)}”.</p>')
    danger = proposal.kind in DANGER_KINDS
    body = f'''{stepper(REVIEW_STEPS, 1)}{error_box(error)}{warn_list(proposal.warnings)}
<div class="confirm-grid">
<section class="card summary-card"><div class="card-head"><span class="card-icon">{icon("file")}</span><div class="card-titles"><h2>Here is what will change</h2>
<p class="card-sub">Read it once more: this is exactly what every app will be told.</p></div></div>
<div class="review-grid{" has-preview" if preview else ""}"><ul class="changes">{changed}</ul>{preview_html}</div>
<details class="more-box"{" open" if kept_count <= 3 else ""}><summary>Everything else stays as it is ({kept_count or "nothing else in force"})</summary><ul class="plain">{kept}</ul></details>
{gone_box}
{details}
</section>
<section class="card sign-card"><div class="card-head"><span class="card-icon">{icon("key")}</span><div class="card-titles"><h2>Confirm with a code</h2></div></div>
<p class="small">{esc(_arrival(mirror))}</p>
<form method="post" action="/confirm/{esc(pid)}" class="stack" data-publish>{csrf_field(ctx.csrf)}
{stepup(button="Confirm and publish", danger=danger, autofocus=True)}
</form>
<form method="post" action="/confirm/{esc(pid)}/cancel" class="inline">{csrf_field(ctx.csrf)}<button class="btn quiet small">{icon("close")}<span>Cancel: change nothing</span></button></form>
<p class="hint">This check expires in 10 minutes.</p>
</section>
</div>'''
    return layout(ctx, 'Check and confirm', body, lead='Nothing has gone out yet.')


def confirm_live(track: Any, rooms: Optional[dict[str, Any]]) -> str:
    """The published page's ring, refreshed by the script with the steps."""

    return f'<div class="confirm-live" data-confirm="{track.version}">{confirm_card(rooms, track.version)}</div>'


def published(ctx: Ctx, track: Any, *, mirror: bool, hook: bool, rooms: Optional[dict[str, Any]] = None,
              confirm: Optional[tuple[int, int]] = None, changed: Optional[list[str]] = None) -> str:
    resend = ''
    if hook and track.hook == 'failed' or track.host == 'late':
        resend = (f'<form method="post" action="/delivery/{track.version}/resend" class="inline">{csrf_field(ctx.csrf)}'
                  f'<button class="btn" data-busy>{icon("refresh")}<span>Send it to the live host again</span></button></form>')
    if changed:
        lines = ''.join(f'<li>{icon("check")}<span>{esc(c)}</span></li>' for c in changed)
        what = f'<ul class="changes done-list">{lines}</ul>'
    else:
        what = f'<p>{esc(describe.on_screen(track.message.removesuffix(" (owner)")))}</p>'
    body = f'''{stepper(REVIEW_STEPS, 2, finished=True)}
<section class="result">
<div class="done-mark" aria-hidden="true"><svg viewBox="0 0 52 52"><circle cx="26" cy="26" r="24"/><path d="m15 27 7 7 15-16"/></svg></div>
<div class="result-text"><p class="eyebrow">{pill(f"Published · version {track.version}", "ok")}</p>
<h2>Done. Here is what changed</h2>
{what}
<p class="hero-time">{icon("clock")} {esc(_arrival(mirror))}</p>
<div class="hero-actions"><a class="btn primary" href="/">{icon("overview")}<span>Back to Home</span></a>
<a class="btn" href="/history">{icon("history")}<span>See the history</span></a></div></div>
</section>
<div class="grid two">
{card("Has it arrived?", confirm_live(track, rooms), name="check")}
{card("On its way", track_steps(track, mirror=mirror, hook=hook, ctx=ctx, confirm=confirm) + resend, name="host")}
</div>'''
    return layout(ctx, 'Published', body)


def planned(ctx: Ctx, plan: dict[str, Any]) -> str:
    body = f'''{stepper(("Your choices", "Kept as a plan", "Publish it at its time"), 1)}
<section class="result planned">
<span class="hero-mark" aria-hidden="true">{icon("calendar")}</span>
<div class="result-text"><p class="eyebrow">{pill("Planned", "warn", name="calendar")}</p>
<h2>Kept as a plan</h2><p>{esc(describe.on_screen(plan["title"]))}</p>
<p class="hero-time">{icon("clock")} Due {moment(plan["due"], ctx)}. Nothing went out: publish it then, with a fresh code.</p>
<div class="hero-actions"><a class="btn primary" href="/plans/{esc(plan["id"])}.ics" download>{icon("calendar")}<span>Add a reminder to my calendar</span></a>
<a class="btn" href="/timeline">{icon("timeline")}<span>Plans &amp; timeline</span></a></div></div>
</section>'''
    return layout(ctx, 'Planned', body)


def message_page(title: str, text: str, ctx: Optional[Ctx] = None, link: str = '/', link_text: str = 'Back to Home') -> str:
    body = f'<section class="auth-card"><h1>{esc(title)}</h1><p>{esc(text)}</p><a class="btn primary" href="{esc(link)}">{esc(link_text)}</a></section>'
    if ctx is None:
        return plain_layout(title, body)
    return layout(ctx, title, f'<section class="card narrow message"><p>{esc(text)}</p><a class="btn primary" href="{esc(link)}">{esc(link_text)}</a></section>')


def fragment(name: str, html_text: str) -> str:
    return f'<div data-fragment-body="{esc(name)}">{html_text}</div>'
