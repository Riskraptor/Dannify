"""Writes Backend/dannify/radio_zones.py (live radio: where a time zone is)
from the tz database's zone.tab and tzdata.zi (public domain), as shipped in
the tzdata package (packaging/requirements-windows-build.txt has it):

    Backend/.venv/Scripts/python packaging/make_radio_zones.py
"""

import importlib.resources as res
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
out_path = sys.argv[1] if len(sys.argv) > 1 else str(HERE.parent / 'Backend' / 'dannify' / 'radio_zones.py')
base = res.files('tzdata.zoneinfo')
zone_tab = base.joinpath('zone.tab').read_text(encoding='utf-8')
zi = base.joinpath('tzdata.zi').read_text(encoding='utf-8')


def coord(text):
    sign = -1 if text[0] == '-' else 1
    digits = text[1:]
    if len(digits) in (4, 5):  # DDMM / DDDMM
        deg, mins, secs = digits[:-2], digits[-2:], '0'
    else:  # DDMMSS / DDDMMSS
        deg, mins, secs = digits[:-4], digits[-4:-2], digits[-2:]
    return sign * (int(deg) + int(mins) / 60 + int(secs) / 3600)


def split_coords(text):
    # +DDMM+DDDMM or +DDMMSS+DDDMMSS: the second sign starts the longitude
    i = max(text.rfind('+'), text.rfind('-'))
    return coord(text[:i]), coord(text[i:])


zones = {}
for line in zone_tab.splitlines():
    if not line or line.startswith('#'):
        continue
    cc, coords, name = line.split('\t')[:3]
    lat, lon = split_coords(coords)
    zones[name] = (cc, round(lat, 2), round(lon, 2))

links = {}
for line in zi.splitlines():
    if line.startswith('L '):
        _, target, link = line.split()[:3]
        if target in zones and link not in zones:
            links[link] = target

lines = [
    '"""Time zones: the country each is in and the place it is named after.',
    '',
    'Made from the tz database (zone.tab and its links; public domain) by',
    'packaging/make_radio_zones.py. Live radio uses it to find stations near',
    'someone without asking where they are: the time zone a device is set to',
    'is a city, and that city is near enough to put the local stations first.',
    '"""',
    '',
    '# zone: (ISO country, latitude, longitude)',
    'ZONES: dict[str, tuple[str, float, float]] = {',
]
for name in sorted(zones):
    cc, lat, lon = zones[name]
    lines.append(f'    {name!r}: ({cc!r}, {lat}, {lon}),')
lines.append('}')
lines.append('')
lines.append('# Older names browsers still give (Asia/Calcutta), and the zone each means.')
lines.append('LINKS: dict[str, str] = {')
for name in sorted(links):
    lines.append(f'    {name!r}: {links[name]!r},')
lines.append('}')
lines.append('')
with open(out_path, 'w', encoding='utf-8', newline='\n') as fh:
    fh.write('\n'.join(lines))
print(len(zones), 'zones', len(links), 'links')
