"""Charts, drawn by the server as SVG: downloads per release, downloads per
platform, the relay's people over time, and the timeline of everything
set for a time. Colours come from the stylesheet (classes), so they follow
the site's look; every chart has a text equivalent next to it.
"""

from __future__ import annotations

import html
import math
from typing import Any

from . import timefmt

PLATFORM_NAMES = {'windows': 'Windows', 'android': 'Android', 'macos': 'macOS', 'linux': 'Linux'}


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _short(n: int) -> str:
    if n >= 1_000_000:
        return f'{n / 1_000_000:.1f}M'.replace('.0M', 'M')
    if n >= 10_000:
        return f'{n / 1000:.0f}k'
    if n >= 1000:
        return f'{n / 1000:.1f}k'.replace('.0k', 'k')
    return str(n)


def downloads(releases: list[dict[str, Any]], limit: int = 12) -> str:
    """Bars: downloads of each release, oldest on the left."""

    items = []
    for release in releases[:limit]:
        total = sum(a['downloads'] for a in release.get('assets') or [] if a.get('platform'))
        items.append((str(release.get('tag_name') or ''), total, bool(release.get('prerelease'))))
    items.reverse()
    if not items:
        return ''
    width, height, top, bottom = 640, 210, 26, 34
    peak = max(1, max(n for _, n, _ in items))
    step = width / len(items)
    bar = min(46.0, step * 0.62)
    parts = []
    for i in range(1, 4):
        y = top + (height - top - bottom) * (1 - i / 3)
        parts.append(f'<line class="gridline" x1="0" x2="{width}" y1="{y:.1f}" y2="{y:.1f}"/>')
    for index, (tag, count, pre) in enumerate(items):
        h = (height - top - bottom) * (count / peak)
        x = index * step + (step - bar) / 2
        y = height - bottom - h
        latest = index == len(items) - 1
        cls = 'bar latest' if latest else ('bar pre' if pre else 'bar')
        parts.append(
            f'<g class="bar-g"><title>{esc(tag)}: {count:,} downloads</title>'
            f'<rect class="{cls}" x="{x:.1f}" y="{y:.1f}" width="{bar:.1f}" height="{max(h, 1.5):.1f}" rx="5"/>'
            f'<text class="val" x="{x + bar / 2:.1f}" y="{y - 7:.1f}" text-anchor="middle">{_short(count)}</text>'
            f'<text class="tag" x="{x + bar / 2:.1f}" y="{height - 12}" text-anchor="middle">{esc(tag.lstrip("vV"))}</text></g>'
        )
    return (f'<svg class="chart bars" viewBox="0 0 {width} {height}" role="img" '
            f'aria-label="Downloads per release, oldest to newest">{"".join(parts)}</svg>')


def per_platform(release: dict[str, Any]) -> tuple[str, list[tuple[str, int]]]:
    """A ring of the latest release's downloads by platform, and the numbers."""

    totals: dict[str, int] = {}
    for asset in release.get('assets') or []:
        if asset.get('platform'):
            totals[asset['platform']] = totals.get(asset['platform'], 0) + asset['downloads']
    rows = sorted(totals.items(), key=lambda kv: -kv[1])
    total = sum(n for _, n in rows)
    if not total:
        return '', rows
    r = 54
    circumference = 2 * math.pi * r
    offset = 0.0
    arcs = []
    for platform, count in rows:
        length = circumference * count / total
        arcs.append(
            f'<circle class="arc {esc(platform)}" cx="70" cy="70" r="{r}" fill="none" stroke-width="16" '
            f'stroke-dasharray="{max(length - 2, 0.5):.2f} {circumference:.2f}" stroke-dashoffset="{-offset:.2f}" '
            f'transform="rotate(-90 70 70)"><title>{esc(PLATFORM_NAMES.get(platform, platform))}: {count:,}</title></circle>'
        )
        offset += length
    svg = (f'<svg class="chart ring" viewBox="0 0 140 140" role="img" aria-label="Downloads by platform">'
           f'<circle class="ring-bg" cx="70" cy="70" r="{r}" fill="none" stroke-width="16"/>{"".join(arcs)}'
           f'<text class="ring-num" x="70" y="72" text-anchor="middle">{_short(total)}</text>'
           f'<text class="ring-cap" x="70" y="90" text-anchor="middle">downloads</text></svg>')
    return svg, rows


def sparkline(samples: list[tuple[float, int]], width: int = 220, height: int = 44,
              label: str = 'People in rooms lately') -> str:
    if len(samples) < 2:
        return ''
    values = [v for _, v in samples]
    peak = max(1, max(values))
    step = width / (len(values) - 1)
    points = ' '.join(f'{i * step:.1f},{height - 4 - (height - 8) * v / peak:.1f}' for i, v in enumerate(values))
    area = f'0,{height} {points} {width},{height}'
    return (f'<svg class="chart spark" viewBox="0 0 {width} {height}" role="img" aria-label="{esc(label)}">'
            f'<polygon class="spark-area" points="{area}"/><polyline class="spark-line" points="{points}" fill="none"/></svg>')


def hbars(rows: list[tuple[str, int, str]], label: str, width: int = 260) -> str:
    """Bars across, one per row (name, count, class), the longest first:
    apps online by platform or by version."""

    rows = [r for r in rows if r[1] > 0][:8]
    if not rows:
        return ''
    row_h, name_w = 26, 72
    height = row_h * len(rows) + 4
    peak = max(n for _, n, _ in rows)
    plot = width - name_w - 44
    parts = []
    for index, (name, count, cls) in enumerate(rows):
        y = index * row_h + 4
        w = max(plot * count / peak, 3)
        parts.append(
            f'<g class="hbar-g"><title>{esc(name)}: {count:,}</title>'
            f'<text class="hbar-l" x="0" y="{y + 14}">{esc(name[:14])}</text>'
            f'<rect class="hbar-bg" x="{name_w}" y="{y + 2}" width="{plot}" height="16" rx="5"/>'
            f'<rect class="hbar {esc(cls)}" x="{name_w}" y="{y + 2}" width="{w:.1f}" height="16" rx="5"/>'
            f'<text class="hbar-v" x="{name_w + w + 6:.1f}" y="{y + 14}">{_short(count)}</text></g>'
        )
    return (f'<svg class="chart hbars" viewBox="0 0 {width} {height}" role="img" aria-label="{esc(label)}">'
            f'{"".join(parts)}</svg>')


def progress_ring(done: int, of: int, *, size: int = 140, caption: str = 'confirmed') -> str:
    """A ring filled as far as *done* of *of* (full at or past it), with the
    share in the middle."""

    share = min(1.0, done / of) if of > 0 else 0.0
    r = size * 0.39
    c = size / 2
    stroke = size * 0.11
    circumference = 2 * math.pi * r
    filled = circumference * share
    full = ' full' if of > 0 and done >= of else ''
    text = f'{round(share * 100)}%' if of > 0 else '–'
    arc = (f'<circle class="pr-arc{full}" cx="{c}" cy="{c}" r="{r:.2f}" fill="none" stroke-width="{stroke:.1f}" '
           f'stroke-dasharray="{filled:.2f} {circumference:.2f}" transform="rotate(-90 {c} {c})"/>' if filled else '')
    small = size < 80
    words = '' if small else (f'<text class="ring-cap" x="{c}" y="{c + size * 0.15:.1f}" text-anchor="middle">'
                              f'{esc(caption)}</text>')
    return (f'<svg class="chart pring{" small" if small else ""}" viewBox="0 0 {size} {size}" role="img" '
            f'aria-label="{esc(f"{done} of {of} apps online {caption}")}">'
            f'<circle class="ring-bg" cx="{c}" cy="{c}" r="{r:.2f}" fill="none" stroke-width="{stroke:.1f}"/>{arc}'
            f'<text class="ring-num" x="{c}" y="{c + (4 if small else size * 0.03):.1f}" text-anchor="middle">{esc(text)}</text>'
            f'{words}</svg>')


RANGES = {'1d': (86400, 3 * 3600), '7d': (7 * 86400, 86400), '30d': (30 * 86400, 5 * 86400)}


def timeline(items: list[dict[str, Any]], now: float, tz: str, span_key: str = '7d') -> str:
    """Rows of bars over time: what is in force and what is set for later.
    Each item: label, kind, start (None: before the chart), end (None: until
    undone), dashed (a plan)."""

    span, tick = RANGES.get(span_key, RANGES['7d'])
    before = span * 0.12
    left, right = now - before, now + span
    label_w, width, row_h, top = 150, 760, 34, 34
    rows = max(1, len(items))
    height = top + rows * row_h + 12
    plot_w = width - label_w - 10

    def x(ts: float) -> float:
        return label_w + plot_w * (min(max(ts, left), right) - left) / (right - left)

    parts = []
    # Day or hour lines, in the owner's zone.
    first = _first_tick(left, tick, tz)
    t = first
    while t <= right:
        px = x(t)
        if label_w <= px <= width:
            text = (timefmt.clock(t, tz) if tick < 86400 else timefmt.local(t, tz).strftime('%a %d').replace(' 0', ' '))
            parts.append(f'<line class="tick" x1="{px:.1f}" x2="{px:.1f}" y1="{top - 6}" y2="{height - 6}"/>'
                         f'<text class="tick-l" x="{px + 4:.1f}" y="{top - 12}">{esc(text)}</text>')
        t += tick
    if not items:
        parts.append(f'<text class="empty" x="{(x(now) + width) / 2:.0f}" y="{top + 22}" text-anchor="middle">Nothing is set to start or end by itself.</text>')
    for index, item in enumerate(items):
        y = top + index * row_h
        start = item.get('start')
        end = item.get('end')
        x1 = x(start) if start else label_w
        x2 = x(end) if end else width - 4
        kind = esc(item.get('kind', 'pause'))
        dashed = ' dashed' if item.get('dashed') else ''
        open_end = '' if end else ' open'
        label = esc(str(item.get('label', ''))[:22])
        tip = esc(item.get('tip') or item.get('label', ''))
        parts.append(
            f'<g class="row"><title>{tip}</title>'
            f'<text class="row-l" x="0" y="{y + row_h / 2 + 4:.1f}">{label}</text>'
            f'<rect class="lane" x="{label_w}" y="{y + 6}" width="{plot_w}" height="{row_h - 12}" rx="7"/>'
            f'<rect class="span {kind}{dashed}{open_end}" x="{x1:.1f}" y="{y + 8}" width="{max(x2 - x1, 3):.1f}" height="{row_h - 16}" rx="6"/>'
            + (f'<path class="arrow {kind}" d="M{width - 12} {y + 11} l7 6 -7 6z"/>' if not end else '')
            + '</g>'
        )
    nx = x(now)
    parts.append(f'<g class="now"><line x1="{nx:.1f}" x2="{nx:.1f}" y1="{top - 8}" y2="{height - 4}"/>'
                 f'<circle cx="{nx:.1f}" cy="{top - 8}" r="4"/><text x="{nx + 6:.1f}" y="{height - 6}">now</text></g>')
    return (f'<svg class="chart gantt" viewBox="0 0 {width} {height}" role="img" '
            f'aria-label="Timeline of what is in force and set for later">{"".join(parts)}</svg>')


def _first_tick(start: float, tick: int, tz: str) -> float:
    local = timefmt.local(start, tz)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    t = midnight
    while t < start:
        t += tick
    return t
