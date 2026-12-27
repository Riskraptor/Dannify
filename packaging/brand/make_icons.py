"""Every Dannify icon, from one drawing.

The mark is a D folded from one green ribbon, a play button in its hollow and
sound rising on either side, lit on a dark glass tile with a glowing rim. This
script draws it once, as vectors, and writes every file that shows it: the
Windows icon, the web PNGs, Linux's at every size its desktops ask for, the
splash's mark, the macOS icon source, Android's
adaptive, legacy, themed, notification and splash icons, the installer's
vector logo, the SVGs the interface uses and the social preview image.

    pip install resvg-py
    python packaging/brand/make_icons.py [--preview DIR] [--desktop]

Change the drawing here, run it, and commit what it wrote. --preview also
writes a contact sheet of every icon, at the sizes and in the shapes they are
seen in, to DIR.

Everything is drawn in a square of 1254 units (the picture the design was
taken from), with the tile's centre at (627, 622).
"""

from __future__ import annotations

import argparse
import pathlib
import struct

import resvg_py

ROOT = pathlib.Path(__file__).resolve().parents[2]
ART = 1254.0

# --- The drawing -------------------------------------------------------------

# The glass tile: x, y, width, height, corner.
TILE = (80.0, 74.0, 1096.0, 1096.0, 236.0)
TILE_CX, TILE_CY = TILE[0] + TILE[2] / 2, TILE[1] + TILE[3] / 2

# The D: its back (the stem, folded like a page) and its round front (the
# bowl, one ribbon from the top of the stem round to its foot, whose inner
# edge waves). Between them, the hollow the play button sits in.
STEM = ('M330,302 Q330,270 362,270 L378,271 C452,286 494,350 494,432 L494,716 '
        'C494,816 424,896 356,948 Q330,962 330,930 Z')
BOWL = ('M362,270 H688 C846,270 962,420 962,610 C962,800 846,950 688,950 H352 '
        'C420,892 482,842 562,816 C642,792 702,774 736,744 C776,710 792,660 792,606 '
        'C792,546 770,496 730,470 C690,446 622,430 570,400 C500,360 442,290 362,270 Z')
# The ribbon's inner side, where it turns: darker, fading into the bowl.
FACE = ('M680,444 C800,466 868,534 868,610 C868,694 806,748 724,764 L736,744 '
        'C776,710 792,660 792,606 C792,546 770,496 730,470 Z')
# Light along the fold of the stem.
EDGE = 'M380,272 C452,288 492,350 492,432 L492,700'
PLAY = ('M548,508 C548,492 562,484 575,493 L706,588 C720,598 720,618 706,628 '
        'L575,723 C562,732 548,724 548,708 Z')
# The sound: (centre x, top, foot), three a side, tallest beside the D.
BARS = ((160, 545, 670), (207, 488, 722), (254, 428, 782),
        (1000, 428, 782), (1047, 488, 722), (1094, 545, 670))
BAR_W = 28.0
# Bounds: the D alone, and the D with its sound.
D_BOX = (330.0, 270.0, 962.0, 950.0)
MARK_BOX = (146.0, 270.0, 1108.0, 950.0)

# Faint grooves in the glass, as a record has.
RINGS = (300, 360, 420, 480)

# Colours: (offset, colour) stops, and the lines they run along.
# 5.2: a deeper emerald light behind the D, for depth.
BG = ((0.0, '#15402A'), (0.42, '#0A1D13'), (1.0, '#020604'))
RIM = ((0.0, '#7CF77E'), (0.45, '#2FE27A'), (0.8, '#29E07C'), (1.0, '#9BFF3C'))
STEM_FILL = ((0.0, '#B2F743'), (0.4, '#5BE36A'), (1.0, '#14B98C'))
BOWL_FILL = ((0.0, '#D2FA78'), (0.28, '#74F07A'), (0.55, '#2EE97C'), (0.82, '#17C98A'), (1.0, '#0FA88A'))
FACE_FILL = ((0.0, '#075A3E', 0.95), (0.55, '#0B7A52', 0.55), (1.0, '#14A065', 0.0))
PLAY_FILL = ((0.0, '#B4FFCB'), (1.0, '#26DDB6'))
BAR_FILL = ((0.0, '#3CF488'), (1.0, '#12CDA0'))
GLOW = '#1ED877'
INK = '#08080A'  # the app's background, behind the splash
FLAT = {'d': '#3BEA80', 'play': '#9BF7B8', 'tile': '#07120D', 'rim': '#34E57D'}  # at 16 to 32 px

LINES = {
    'rim': (80, 74, 1176, 1170),
    'stem': (330, 270, 470, 950),
    'bowl': (420, 270, 820, 950),
    'face': (785, 0, 872, 0),
    'play': (560, 495, 700, 725),
    'edge': (0, 270, 0, 760),
    'sheen': (80, 74, 600, 700),
}

# Where the tile sits in each composition, in its own units.
ANDROID_TILE = 56.0    # dp, on Android's 108 dp adaptive canvas (72 dp show): whole inside a circle too
ANDROID_MONO = 52.0    # dp: the width of the themed icon's mark and sound
STATUS_D = 20.0        # dp: the D's height in the 24 dp notification icon
SPLASH_TILE = 150.0    # dp, in Android 12's 288 dp splash square
SPLASH_PX = 864        # the splash picture's side (288 dp at 3x)
SMALL = (16, 20, 22, 24, 32)
# The sizes a Linux desktop asks its theme for: panels and trays 16 to 24,
# menus and lists 32 to 64, docks and app grids up to 512.
LINUX_SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)


def _n(v: float) -> str:
    return f'{v:.2f}'.rstrip('0').rstrip('.')


def rounded_rect(x, y, w, h, r):
    return (f'M{_n(x + r)},{_n(y)} H{_n(x + w - r)} A{_n(r)},{_n(r)} 0 0 1 {_n(x + w)},{_n(y + r)} '
            f'V{_n(y + h - r)} A{_n(r)},{_n(r)} 0 0 1 {_n(x + w - r)},{_n(y + h)} H{_n(x + r)} '
            f'A{_n(r)},{_n(r)} 0 0 1 {_n(x)},{_n(y + h - r)} V{_n(y + r)} A{_n(r)},{_n(r)} 0 0 1 {_n(x + r)},{_n(y)} Z')


def bar_paths():
    """Each bar of sound as a closed path with round ends."""
    out = []
    r = BAR_W / 2
    for cx, top, foot in BARS:
        x0, x1 = cx - r, cx + r
        out.append(f'M{_n(x0)},{_n(top + r)} A{_n(r)},{_n(r)} 0 0 1 {_n(x1)},{_n(top + r)} '
                   f'V{_n(foot - r)} A{_n(r)},{_n(r)} 0 0 1 {_n(x0)},{_n(foot - r)} Z')
    return out


def fit(box, width=None, height=None, cx=None, cy=None):
    """The scale and offset that put *box* at a *width* (or *height*),
    centred on (cx, cy): as (k, dx, dy) for x' = k*x + dx."""
    x0, y0, x1, y1 = box
    k = width / (x1 - x0) if width else height / (y1 - y0)
    return k, cx - k * (x0 + x1) / 2, cy - k * (y0 + y1) / 2


# --- SVG ---------------------------------------------------------------------------

def _stops(stops):
    out = []
    for stop in stops:
        offset, colour = stop[0], stop[1]
        extra = f' stop-opacity="{stop[2]}"' if len(stop) > 2 else ''
        out.append(f'<stop offset="{offset}" stop-color="{colour}"{extra}/>')
    return ''.join(out)


def _linear(p, name, stops):
    x1, y1, x2, y2 = LINES[name]
    return (f'<linearGradient id="{p}-{name}" gradientUnits="userSpaceOnUse" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}">'
            f'{_stops(stops)}</linearGradient>')


def svg_defs(p='dn'):
    tile = rounded_rect(*TILE)
    return (
        f'<radialGradient id="{p}-bg" gradientUnits="userSpaceOnUse" cx="627" cy="600" r="640">{_stops(BG)}</radialGradient>'
        + _linear(p, 'rim', RIM) + _linear(p, 'stem', STEM_FILL) + _linear(p, 'bowl', BOWL_FILL)
        + _linear(p, 'face', FACE_FILL) + _linear(p, 'play', PLAY_FILL)
        + _linear(p, 'edge', ((0.0, '#F0FFC0', 0.9), (1.0, '#C8FFD0', 0.0)))
        + _linear(p, 'sheen', ((0.0, '#FFFFFF', 0.1), (1.0, '#FFFFFF', 0.0)))
        + f'<linearGradient id="{p}-bar" x1="0" y1="0" x2="0" y2="1">{_stops(BAR_FILL)}</linearGradient>'
        + f'<radialGradient id="{p}-hollow" gradientUnits="userSpaceOnUse" cx="640" cy="610" r="190">'
          f'<stop offset="0" stop-color="#0E4A2C" stop-opacity="0.9"/><stop offset="1" stop-color="#0E4A2C" stop-opacity="0"/></radialGradient>'
        + f'<filter id="{p}-glow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="16"/></filter>'
        + f'<filter id="{p}-soft" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="24"/></filter>'
        + f'<clipPath id="{p}-clip"><path d="{tile}"/></clipPath>'
    )


def svg_bars(p):
    return ''.join(f'<path d="{d}" fill="url(#{p}-bar)"/>' for d in bar_paths())


def svg_mark(p='dn', bars=True, glow=True):
    """The D, its play button and (with *bars*) its sound, in ART units."""
    out = ''
    if glow:
        # The D lifted off the glass by a soft shadow under it (5.2).
        out += (f'<path d="{BOWL}" fill="#000" opacity="0.5" transform="translate(6,22)" filter="url(#{p}-glow)"/>'
                f'<path d="{STEM}" fill="#000" opacity="0.4" transform="translate(6,22)" filter="url(#{p}-glow)"/>')
    if bars:
        if glow:
            out += f'<g filter="url(#{p}-glow)" opacity="0.55">{svg_bars(p)}</g>'
        out += svg_bars(p)
    out += (f'<path d="{BOWL}" fill="url(#{p}-bowl)"/><path d="{FACE}" fill="url(#{p}-face)"/>'
            f'<path d="{STEM}" fill="url(#{p}-stem)"/>'
            f'<path d="{EDGE}" fill="none" stroke="url(#{p}-edge)" stroke-width="5" stroke-linecap="round"/>')
    if glow:
        out += f'<path d="{PLAY}" fill="#3CF08C" opacity="0.5" filter="url(#{p}-glow)"/>'
    return out + f'<path d="{PLAY}" fill="url(#{p}-play)"/>'


def svg_glass(p='dn'):
    """The tile's inside: dark glass, lit green toward its rim, with faint
    grooves and the D's light on it."""
    tile = rounded_rect(*TILE)
    rings = ''.join(f'<circle cx="627" cy="610" r="{r}" fill="none" stroke="#3CF08A" stroke-opacity="0.045" stroke-width="3"/>'
                    for r in RINGS)
    return (f'<path d="{tile}" fill="url(#{p}-bg)"/>'
            f'<g clip-path="url(#{p}-clip)">'
            f'<path d="{tile}" fill="none" stroke="{GLOW}" stroke-width="80" stroke-opacity="0.42" filter="url(#{p}-soft)"/>'
            f'<rect width="{ART:.0f}" height="{ART:.0f}" fill="url(#{p}-sheen)"/>{rings}'
            f'<path d="{BOWL}" fill="{GLOW}" opacity="0.28" filter="url(#{p}-soft)"/>'
            f'<circle cx="640" cy="610" r="190" fill="url(#{p}-hollow)"/></g>')


def svg_tile(p='dn'):
    """The whole icon in ART units: the rim's glow, the glass, the rim, the mark."""
    tile = rounded_rect(*TILE)
    # 5.2: a finer, calmer rim than the first neon one.
    return (f'<path d="{tile}" fill="none" stroke="{GLOW}" stroke-width="20" stroke-opacity="0.42" filter="url(#{p}-glow)"/>'
            + svg_glass(p)
            + f'<path d="{tile}" fill="none" stroke="url(#{p}-rim)" stroke-width="11"/>'
              f'<path d="{tile}" fill="none" stroke="#F2FFE6" stroke-opacity="0.4" stroke-width="2.5"/>'
            + svg_mark(p))


def _svg(body, size=256, view=f'0 0 {ART:.0f} {ART:.0f}', label=True):
    aria = ' role="img" aria-label="Dannify"' if label else ''
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view}" width="{size}" height="{size}"{aria}>'
            f'{body}</svg>\n')


def _placed(body, k, dx, dy):
    return f'<g transform="translate({_n(dx)},{_n(dy)}) scale({k:.5f})">{body}</g>'


def tile_svg(p='dn'):
    """The icon on the desktop, the web and in the app."""
    return _svg(f'<defs>{svg_defs(p)}</defs>{svg_tile(p)}')


def small_tile_svg(px, p='dn'):
    """The tile for 16 to 32 px: flat colours (glows and gradients blur into
    mud there), no sound, a larger D, and a rim one pixel wide. The play
    button only from 24 px."""
    g = ART / px  # units per pixel
    edge = g * 0.5
    side = ART - 2 * edge
    tile = rounded_rect(edge, edge, side, side, side * 0.215)
    k, dx, dy = fit(D_BOX, height=ART * (0.6 if px >= 24 else 0.62), cx=ART / 2 + g * 0.15, cy=ART / 2)
    play = f'<path d="{PLAY}" fill="{FLAT["play"]}"/>' if px >= 24 else ''
    mark = _placed(f'<path d="{BOWL}" fill="{FLAT["d"]}"/><path d="{STEM}" fill="{FLAT["d"]}"/>{play}', k, dx, dy)
    return _svg(f'<path d="{tile}" fill="{FLAT["tile"]}" stroke="{FLAT["rim"]}" stroke-width="{_n(g)}"/>{mark}', size=px)


def full_svg(p='dn'):
    """Edge to edge, no corners or rim: for iOS's home screen, which rounds
    it itself, and anything else that will cut its own shape."""
    k, dx, dy = fit(MARK_BOX, width=ART * 0.82, cx=ART / 2, cy=ART / 2)
    return _svg(f'<defs>{svg_defs(p)}</defs><rect width="{ART:.0f}" height="{ART:.0f}" fill="url(#{p}-bg)"/>'
                f'<rect width="{ART:.0f}" height="{ART:.0f}" fill="none" stroke="{GLOW}" stroke-width="120" '
                f'stroke-opacity="0.3" filter="url(#{p}-soft)"/>'
                + _placed(svg_mark(p), k, dx, dy))


def mac_svg(p='dn'):
    """Apple's grid: an 824 tile on a 1024 canvas, with its own shadow."""
    k = 824 / TILE[2]
    dx, dy = 100 - TILE[0] * k, 100 - TILE[1] * k
    shadow = (f'<filter id="{p}-lift" x="-20%" y="-20%" width="140%" height="150%">'
              f'<feDropShadow dx="0" dy="12" stdDeviation="14" flood-color="#000000" flood-opacity="0.45"/></filter>')
    return _svg(f'<defs>{svg_defs(p)}{shadow}</defs>'
                f'<path d="{rounded_rect(100, 100, 824, 824, TILE[4] * k)}" fill="#020604" filter="url(#{p}-lift)"/>'
                + _placed(svg_tile(p), k, dx, dy), size=1024, view='0 0 1024 1024')


def adaptive_foreground_svg(p='dn'):
    """Android's foreground layer, 108 dp: the tile, its glow and all, in the
    middle, on the black background layer."""
    k = ANDROID_TILE / TILE[2]
    body = _placed(svg_tile(p), k, 54 - TILE_CX * k, 54 - TILE_CY * k)
    return _svg(f'<defs>{svg_defs(p)}</defs>{body}', view='0 0 108 108', label=False)


ANDROID_BACK = '#000000'


def adaptive_svg(shape, size, p='dn'):
    """What a launcher shows: background and foreground, cut to *shape*
    (the middle 72 of the 108 dp)."""
    clip = {
        'circle': '<circle cx="54" cy="54" r="36"/>',
        'square': f'<path d="{rounded_rect(18, 18, 72, 72, 72 * 0.3)}"/>',
    }[shape]
    k = ANDROID_TILE / TILE[2]
    body = _placed(svg_tile(p), k, 54 - TILE_CX * k, 54 - TILE_CY * k)
    return _svg(f'<defs>{svg_defs(p)}<clipPath id="{p}-cut">{clip}</clipPath></defs>'
                f'<g clip-path="url(#{p}-cut)"><rect width="108" height="108" fill="{ANDROID_BACK}"/>{body}</g>',
                size=size, view='18 18 72 72', label=False)


def splash_svg(p='sp'):
    """Android 12's splash: the tile, 150 dp, in a 288 dp square whose middle
    192 dp circle is all that shows. Transparent around it: the window's own
    dark colour shows through."""
    k = SPLASH_TILE / TILE[2]
    body = _placed(svg_tile(p), k, 144 - TILE_CX * k, 144 - TILE_CY * k)
    return _svg(f'<defs>{svg_defs(p)}</defs>{body}', size=SPLASH_PX, view='0 0 288 288', label=False)


def tv_banner_svg(p='tv'):
    """A television launcher's banner: 320 by 180 dp, the tile and the name on
    the glass's own dark, edge to edge (the launcher rounds it)."""
    k = 112 / TILE[2]
    icon = _placed(svg_tile(p), k, 34 - TILE[0] * k, 90 - TILE_CY * k)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 320 180">'
            f'<defs>{svg_defs(p)}<radialGradient id="{p}-glow" cx="94" cy="90" r="190" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0" stop-color="{GLOW}" stop-opacity="0.22"/><stop offset="1" stop-color="{GLOW}" stop-opacity="0"/></radialGradient></defs>'
            f'<rect width="320" height="180" fill="#040A07"/><rect width="320" height="180" fill="url(#{p}-glow)"/>'
            f'{icon}'
            '<text x="164" y="102" font-family="Segoe UI, Inter, Roboto, Arial, sans-serif" font-weight="700" font-size="34" '
            'fill="#FFFFFF" letter-spacing="-1">Dannify</text></svg>')


def render(svg, size=None):
    kwargs = {'width': size, 'height': size} if size else {}
    return bytes(resvg_py.svg_to_bytes(svg_string=svg, **kwargs))


# --- Vector copies: Android and the installer --------------------------------------

VECTOR_HEAD = ('<?xml version="1.0" encoding="utf-8"?>\n'
               '<!-- Written by packaging/brand/make_icons.py: change the drawing there. -->\n'
               '<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
               '    android:width="{w}dp" android:height="{w}dp"\n'
               '    android:viewportWidth="{w}" android:viewportHeight="{w}">\n')


def _android_group(paths, k, dx, dy, colour):
    body = ''.join(f'        <path android:fillColor="{colour}" android:pathData="{d}" />\n' for d in paths)
    return (f'    <group android:translateX="{_n(dx)}" android:translateY="{_n(dy)}" '
            f'android:scaleX="{k:.6f}" android:scaleY="{k:.6f}">\n{body}    </group>\n')


def android_background():
    return VECTOR_HEAD.format(w=108) + f'    <path android:fillColor="{ANDROID_BACK}" android:pathData="M0,0 H108 V108 H0 Z" />\n</vector>\n'


def android_monochrome():
    """The themed icon (Android 13+): the D, its play button and its sound,
    in one colour the launcher tints."""
    k, dx, dy = fit(MARK_BOX, width=ANDROID_MONO, cx=54, cy=54)
    return VECTOR_HEAD.format(w=108) + _android_group([STEM, BOWL, PLAY, *bar_paths()], k, dx, dy, '#FFFFFFFF') + '</vector>\n'


def android_status():
    """The notification's icon: the D and its play button, white."""
    k, dx, dy = fit(D_BOX, height=STATUS_D, cx=12, cy=12)
    return VECTOR_HEAD.format(w=24) + _android_group([STEM, BOWL, PLAY], k, dx, dy, '#FFFFFFFF') + '</vector>\n'


def logo_cs():
    """The installer's logo: the same tile, as WPF geometry. WPF draws no
    blur in a DrawingImage: the glows are strokes, each wider and fainter."""
    x, y, w, h, r = TILE

    def colour(c, o=1.0):
        return f'#{round(o * 255):02X}{c.lstrip("#").upper()}'

    def brush(name, stops, line=None):
        if line is None:
            x1, y1, x2, y2 = LINES[name]
        else:
            x1, y1, x2, y2 = line
        out = (f'            var {name} = new LinearGradientBrush {{ MappingMode = BrushMappingMode.Absolute, '
               f'StartPoint = new Point({_n(x1)}, {_n(y1)}), EndPoint = new Point({_n(x2)}, {_n(y2)}) }};\n')
        for stop in stops:
            o = stop[2] if len(stop) > 2 else 1.0
            out += f'            {name}.GradientStops.Add(new GradientStop(C("{colour(stop[1], o)}"), {stop[0]}));\n'
        return out

    bars = ''.join(f'            all.Children.Add(new GeometryDrawing(bar, null, Geometry.Parse("{d}")));\n'
                   for d in bar_paths())
    halo = ''.join(f'            all.Children.Add(new GeometryDrawing(null, new Pen(new SolidColorBrush(C("{colour(GLOW, o)}")), {s}), tileShape));\n'
                   for s, o in ((40, 0.06), (28, 0.1), (18, 0.16)))
    inner = ''.join(f'            inside.Children.Add(new GeometryDrawing(null, new Pen(new SolidColorBrush(C("{colour(GLOW, o)}")), {s}), tileShape));\n'
                    for s, o in ((150, 0.05), (100, 0.07), (56, 0.1)))
    bg_stops = ''.join(f'            bg.GradientStops.Add(new GradientStop(C("{colour(c)}"), {o}));\n' for o, c in BG)
    return f'''using System.Windows;
using System.Windows.Media;

namespace Dannify.Setup.UI
{{
    /// <summary>
    /// The Dannify mark: a D folded from a green ribbon, a play button in its
    /// hollow and sound on either side, on a dark glass tile with a glowing
    /// rim. Written by packaging/brand/make_icons.py, from the drawing every
    /// other icon comes from; change it there. Built as vectors so it is
    /// sharp at any display scale.
    /// </summary>
    internal static class Logo
    {{
        private const string Stem = "F1 {STEM}";
        private const string Bowl = "F1 {BOWL}";
        private const string Face = "F1 {FACE}";
        private const string Play = "F1 {PLAY}";

        private static Color C(string hex) => (Color)ColorConverter.ConvertFromString(hex);

        public static DrawingImage Build()
        {{
            var tileShape = new RectangleGeometry(new Rect({_n(x)}, {_n(y)}, {_n(w)}, {_n(h)}), {_n(r)}, {_n(r)});
            var bg = new RadialGradientBrush {{ MappingMode = BrushMappingMode.Absolute,
                Center = new Point(627, 600), GradientOrigin = new Point(627, 600), RadiusX = 640, RadiusY = 640 }};
{bg_stops}{brush('rim', RIM)}{brush('stem', STEM_FILL)}{brush('bowl', BOWL_FILL)}{brush('face', FACE_FILL)}{brush('play', PLAY_FILL)}{brush('bar', BAR_FILL, (0, 428, 0, 782))}
            var all = new DrawingGroup();
            all.Children.Add(new GeometryDrawing(Brushes.Transparent, null, new RectangleGeometry(new Rect(0, 0, {ART:.0f}, {ART:.0f}))));

            // The rim's glow, outside the tile.
{halo}
            // The glass, lit green toward its rim.
            var inside = new DrawingGroup {{ ClipGeometry = tileShape }};
            inside.Children.Add(new GeometryDrawing(bg, null, tileShape));
{inner}            all.Children.Add(inside);
            all.Children.Add(new GeometryDrawing(null, new Pen(rim, 13), tileShape));

            // The sound, the D and its play button.
{bars}            all.Children.Add(new GeometryDrawing(bowl, null, Geometry.Parse(Bowl)));
            all.Children.Add(new GeometryDrawing(face, null, Geometry.Parse(Face)));
            all.Children.Add(new GeometryDrawing(stem, null, Geometry.Parse(Stem)));
            all.Children.Add(new GeometryDrawing(play, null, Geometry.Parse(Play)));

            all.Freeze();
            var image = new DrawingImage(all);
            image.Freeze();
            return image;
        }}
    }}
}}
'''


# --- Files ---------------------------------------------------------------------

def ico(images):
    """A .ico of PNG images (Windows Vista and later read these at every size)."""
    head = struct.pack('<HHH', 0, 1, len(images))
    entries, data = b'', b''
    offset = 6 + 16 * len(images)
    for size, png in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack('<BBBBHHII', dim, dim, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    return head + entries + data


def social_svg():
    """The 1280x640 picture a link to the project shows."""
    icon = _placed(svg_tile('so'), 300 / ART, 130, 170)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="640" viewBox="0 0 1280 640">'
            f'<defs>{svg_defs("so")}<radialGradient id="bg-glow" cx="280" cy="320" r="560" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0" stop-color="#16C062" stop-opacity="0.26"/><stop offset="1" stop-color="#16C062" stop-opacity="0"/></radialGradient></defs>'
            f'<rect width="1280" height="640" fill="{INK}"/><rect width="1280" height="640" fill="url(#bg-glow)"/>'
            + icon
            + '<text x="470" y="318" font-family="Segoe UI, Inter, Arial, sans-serif" font-weight="700" font-size="128" '
              'fill="#FFFFFF" letter-spacing="-3">Dannify</text>'
              '<text x="476" y="384" font-family="Segoe UI, Inter, Arial, sans-serif" font-size="34" fill="#A9B8B0">'
              'Search anything. Play it. Keep it.</text>'
              '<text x="476" y="436" font-family="Segoe UI, Inter, Arial, sans-serif" font-size="26" fill="#5FD994">'
              'Windows  ·  macOS  ·  Linux  ·  Android</text></svg>')


DENSITIES = {'mdpi': 1, 'hdpi': 1.5, 'xhdpi': 2, 'xxhdpi': 3, 'xxxhdpi': 4}


def tile_png(px):
    return render(small_tile_svg(px)) if px in SMALL else render(tile_svg(), px)


def mark_module(svg):
    """The splash's mark, as Python: drawn before the window and the server
    exist, so it cannot be fetched (Backend/dannify/shell/mark.py)."""
    flat = svg.strip()
    lines = '\n'.join(f'    {flat[i:i + 96]!r}' for i in range(0, len(flat), 96))
    return ('"""The Dannify mark, for the splash the window paints before anything\n'
            'else exists. Written by packaging/brand/make_icons.py: change the\n'
            'drawing there, not here."""\n\n'
            f'TILE_SVG = (\n{lines}\n)\n')


def write_desktop(put):
    """The computer's icons: Windows' (the program, the tray, the window, the
    installer), every size of Linux's, and the splash's mark."""
    big = tile_svg()
    windows = ico([(px, tile_png(px)) for px in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)])
    put('Backend/assets/dannify.ico', windows)
    put('installer/UI/Logo.cs', logo_cs())
    for px in LINUX_SIZES:
        put(f'Backend/assets/icons/dannify-{px}.png', tile_png(px))
    put('Backend/assets/icons/dannify.svg', big)
    put('Backend/dannify/shell/mark.py', mark_module(big))


def _put(rel, content):
    path = ROOT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        path.write_text(content, encoding='utf-8', newline='\n')
    else:
        path.write_bytes(content)
    print(f'  {rel}')


def write_all():
    def put(rel, content):
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            path.write_text(content, encoding='utf-8', newline='\n')
        else:
            path.write_bytes(content)
        print(f'  {rel}')

    big = tile_svg()

    # The interface, and the thank-you page.
    put('frontend/src/assets/dannify.svg', big)
    put('frontend/src/assets/dannify-small.svg', small_tile_svg(24))
    put('docs/thanks/dannify.svg', big)

    # Windows (the program, the tray, the installer), Linux and the splash.
    write_desktop(put)

    # The web, Linux and CasaOS.
    for folder in ('Backend/assets', 'frontend/public'):
        put(f'{folder}/favicon.ico', ico([(px, tile_png(px)) for px in (16, 24, 32, 48, 64)]))
        put(f'{folder}/favicon-16x16.png', tile_png(16))
        put(f'{folder}/favicon-32x32.png', tile_png(32))
        put(f'{folder}/android-chrome-192x192.png', render(big, 192))
        put(f'{folder}/android-chrome-512x512.png', render(big, 512))
        put(f'{folder}/apple-touch-icon.png', render(full_svg(), 180))
    put('Backend/assets/casaos-icon.png', render(big, 192))
    put('Backend/assets/icon-with-backgroud.svg', full_svg())
    put('Backend/assets/icon-without-backgroud.svg', big)
    put('Backend/assets/social-image.png', render(social_svg()))

    # macOS: the source of the .icns the build makes.
    put('packaging/macos/icon-1024.png', render(mac_svg(), 1024))

    # Android.
    res = 'android/app/src/main/res'
    put(f'{res}/drawable/ic_launcher_background.xml', android_background())
    put(f'{res}/drawable/ic_launcher_monochrome.xml', android_monochrome())
    put(f'{res}/drawable/ic_stat_dannify.xml', android_status())
    put(f'{res}/drawable-nodpi/splash_icon.png', render(splash_svg()))
    put(f'{res}/drawable-xhdpi/tv_banner.png', render(tv_banner_svg()))
    old_splash = ROOT / res / 'drawable' / 'splash_icon.xml'
    if old_splash.exists():
        old_splash.unlink()
        print(f'  {res}/drawable/splash_icon.xml (removed: now a picture)')
    foreground = adaptive_foreground_svg()
    for name, d in DENSITIES.items():
        put(f'{res}/mipmap-{name}/ic_launcher_foreground.png', render(foreground, round(108 * d)))
        put(f'{res}/mipmap-{name}/ic_launcher.png', render(adaptive_svg('square', round(48 * d)), round(48 * d)))
        put(f'{res}/mipmap-{name}/ic_launcher_round.png', render(adaptive_svg('circle', round(48 * d)), round(48 * d)))


# --- The contact sheet -----------------------------------------------------------

def preview(folder: pathlib.Path):
    import base64

    folder.mkdir(parents=True, exist_ok=True)

    def img(png, x, y, size, pixelated=False):
        style = ' style="image-rendering:pixelated"' if pixelated else ''
        b64 = base64.b64encode(png).decode()
        return f'<image x="{x}" y="{y}" width="{size}" height="{size}"{style} href="data:image/png;base64,{b64}"/>'

    def label(text, x, y, fill='#4a5550'):
        return f'<text x="{x}" y="{y}" font-family="Segoe UI, Arial" font-size="15" fill="{fill}">{text}</text>'

    parts = []
    # Row 1: desktop tile at sizes, true to pixel, on light and dark.
    y = 30
    for bg, x0 in (('#F3F5F4', 20), ('#1B1F1D', 640)):
        parts.append(f'<rect x="{x0}" y="{y}" width="600" height="300" rx="16" fill="{bg}"/>')
        x = x0 + 16
        for px in (256, 128, 64, 48, 32, 24, 20, 16):
            parts.append(img(tile_png(px), x, y + 20 + (256 - px) // 2 if px < 256 else y + 20, px))
            x += px + 8
    parts.append(label('Windows, Linux, web: 256 · 128 · 64 · 48 · 32 · 24 · 20 · 16 px', 24, y + 296))
    # Row 2: small sizes, enlarged so each pixel shows; macOS; iOS.
    y = 350
    x = 20
    for px in (16, 20, 24, 32, 48):
        parts.append(img(tile_png(px), x, y, 160, pixelated=True))
        parts.append(label(f'{px} px, enlarged', x, y + 178))
        x += 180
    parts.append(img(render(mac_svg(), 1024), x, y - 10, 180))
    parts.append(label('macOS', x + 60, y + 178))
    x += 200
    parts.append(img(render(full_svg(), 180), x, y, 160))
    parts.append(label('iOS home screen', x + 20, y + 178))
    # Row 3: Android launcher shapes, home screens, themed and notification.
    y = 570
    x = 20
    for shape in ('circle', 'square'):
        parts.append(img(render(adaptive_svg(shape, 160), 160), x, y, 160))
        x += 180
    for wall in ('#E7ECEF', '#0E1214'):
        parts.append(f'<rect x="{x}" y="{y}" width="200" height="160" rx="18" fill="{wall}"/>')
        parts.append(img(render(adaptive_svg('square', 64), 64), x + 22, y + 18, 64))
        parts.append(img(render(adaptive_svg('circle', 64), 64), x + 112, y + 18, 64))
        parts.append(img(render(adaptive_svg('circle', 44), 44), x + 32, y + 100, 44))
        parts.append(img(render(adaptive_svg('square', 44), 44), x + 122, y + 100, 44))
        x += 220
    k, dx, dy = fit(MARK_BOX, width=ANDROID_MONO, cx=54, cy=54)
    mono = ''.join(f'<path fill="#C8F1D7" d="{d}"/>' for d in (STEM, BOWL, PLAY, *bar_paths()))
    themed = _svg(f'<circle cx="54" cy="54" r="36" fill="#24342B"/>' + _placed(mono, k, dx, dy), view='18 18 72 72', label=False)
    parts.append(img(render(themed, 160), x, y, 160))
    parts.append(label('themed (Android 13+)', x + 10, y + 178))
    x += 180
    k, dx, dy = fit(D_BOX, height=STATUS_D, cx=12, cy=12)
    status = _svg('<rect width="24" height="24" fill="#1C1F1E"/>'
                  + _placed(''.join(f'<path fill="#FFFFFF" d="{d}"/>' for d in (STEM, BOWL, PLAY)), k, dx, dy),
                  view='0 0 24 24', label=False)
    parts.append(img(render(status, 24), x, y + 20, 24))
    parts.append(img(render(status, 72), x + 40, y, 72))
    parts.append(label('status bar', x, y + 110))
    # Row 4: the splash on the app's black, and the social preview.
    y = 790
    parts.append(f'<rect x="20" y="{y}" width="200" height="200" fill="{INK}"/>')
    parts.append(img(render(splash_svg(), 200), 20, y, 200))
    parts.append(label('Android splash', 20, y + 220))
    social = render(social_svg())
    b64 = base64.b64encode(social).decode()
    parts.append(f'<image x="260" y="{y}" width="480" height="240" href="data:image/png;base64,{b64}"/>')
    parts.append(label('social preview', 260, y + 260))
    sheet = (f'<svg xmlns="http://www.w3.org/2000/svg" width="1300" height="{y + 290}" viewBox="0 0 1300 {y + 290}">'
             f'<rect width="100%" height="100%" fill="#FFFFFF"/>' + ''.join(parts) + '</svg>')
    (folder / 'icons.png').write_bytes(render(sheet))
    print(f'  {folder / "icons.png"}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--preview', type=pathlib.Path, help='write a contact sheet to this folder, and nothing else')
    parser.add_argument('--desktop', action='store_true', help="write the computer's icons only")
    args = parser.parse_args()
    if args.preview:
        preview(args.preview)
    elif args.desktop:
        write_desktop(_put)
    else:
        write_all()
