# Third-party notices

Dannify is licensed under the MIT License (see [LICENSE](LICENSE)). It is
built with, and ships, the components below. Each remains under its own licence, and nothing
in Dannify's licence limits the rights those licences give you.

## Code Dannify grew from

Dannify's user interface began as the web interface of spotDL, used under the
MIT License:

```
MIT License

Copyright (c) 2023 spotDL

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Components in the installed app

| Component | Licence |
| --- | --- |
| Python runtime | Python Software Foundation License 2.0 |
| PyInstaller bootloader | GPL-2.0-or-later with the bootloader exception, which allows it in programs under any licence |
| pywebview | BSD-3-Clause |
| FastAPI | MIT |
| Starlette | BSD-3-Clause |
| Uvicorn | BSD-3-Clause |
| Pydantic | MIT |
| AnyIO | MIT |
| websockets | BSD-3-Clause |
| yt-dlp | Unlicense (public domain) |
| yt-dlp challenge solver scripts (yt-dlp-ejs) | Unlicense, with the parts it bundles under MIT and ISC |
| QuickJS-ng (`dnfjs.exe`, `dnfjs` on macOS), the JavaScript engine those scripts run in | MIT |
| ytmusicapi | MIT |
| requests | Apache-2.0 |
| urllib3 | MIT |
| idna | BSD-3-Clause |
| charset-normalizer | MIT |
| certifi | MPL-2.0 |
| Loguru | MIT |
| tinytag | MIT |
| Python.NET (pythonnet), clr-loader | MIT |
| PyObjC (macOS only) | MIT |
| Microsoft Edge WebView2 SDK libraries (`Microsoft.Web.WebView2.Core.dll`, `Microsoft.Web.WebView2.WinForms.dll`, `WebView2Loader.dll`) | Microsoft WebView2 SDK licence, which allows them to ship with apps |
| Vue, Vue Router | MIT |
| axios, uuid | MIT |
| Iconify, Phosphor icons | MIT |
| Inter, Plus Jakarta Sans (fonts) | SIL Open Font License 1.1 |
| Readings of Han characters for romanised lyrics (`Backend/dannify/lyrics_roman_data.py`), from the Unicode Character Database's Unihan files | Unicode License V3 (below) |

### Unicode Character Database

The Mandarin and Japanese readings of Han characters that romanised lyrics
use are taken from the Unihan database (Unihan_Readings.txt and
Unihan_OtherMappings.txt, <https://www.unicode.org/Public/UCD/latest/ucd/>),
by `packaging/make_lyrics_roman.py`.

```
UNICODE LICENSE V3

COPYRIGHT AND PERMISSION NOTICE

Copyright © 1991-2026 Unicode, Inc.

NOTICE TO USER: Carefully read the following legal agreement. BY
DOWNLOADING, INSTALLING, COPYING OR OTHERWISE USING DATA FILES, AND/OR
SOFTWARE, YOU UNEQUIVOCALLY ACCEPT, AND AGREE TO BE BOUND BY, ALL OF THE
TERMS AND CONDITIONS OF THIS AGREEMENT. IF YOU DO NOT AGREE, DO NOT
DOWNLOAD, INSTALL, COPY, DISTRIBUTE OR USE THE DATA FILES OR SOFTWARE.

Permission is hereby granted, free of charge, to any person obtaining a
copy of data files and any associated documentation (the "Data Files") or
software and any associated documentation (the "Software") to deal in the
Data Files or Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, and/or sell
copies of the Data Files or Software, and to permit persons to whom the
Data Files or Software are furnished to do so, provided that either (a)
this copyright and permission notice appear with all copies of the Data
Files or Software, or (b) this copyright and permission notice appear in
associated Documentation.

THE DATA FILES AND SOFTWARE ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY
KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF
THIRD PARTY RIGHTS.

IN NO EVENT SHALL THE COPYRIGHT HOLDER OR HOLDERS INCLUDED IN THIS NOTICE
BE LIABLE FOR ANY CLAIM, OR ANY SPECIAL INDIRECT OR CONSEQUENTIAL DAMAGES,
OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION,
ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THE DATA
FILES OR SOFTWARE.

Except as contained in this notice, the name of a copyright holder shall
not be used in advertising or otherwise to promote the sale, use or other
dealings in these Data Files or Software without prior written
authorization of the copyright holder.
```

### FFmpeg and LAME

Dannify's media tool (`dnfmedia.exe`, `dnfmedia` on macOS) is FFmpeg 7.1.2
with the LAME MP3 encoder, built as a separate program that Dannify runs. FFmpeg is licensed
under the GNU Lesser General Public License, version 2.1 or later, and LAME
under the GNU Library General Public License, version 2 or later; it is built
without any of FFmpeg's GPL-only or non-free parts. Their source code is
available from <https://ffmpeg.org> and <https://lame.sourceforge.io>, and the
exact configuration used to build the media tool is available from the author
on request. On macOS it uses the system's own Secure Transport for https.

### AutoEq headphone corrections (fetched when asked, not shipped)

The headphones' correction in the sound panel uses the measurements and
filters published by the AutoEq project (<https://github.com/jaakkopasanen/AutoEq>).
None of it is shipped with Dannify: the list of models and the one model a
listener picks are fetched from the project's published results when they are
asked for, and kept on that device (`Backend/dannify/autoeq.py`). The project
is used under the MIT License:

```
MIT License

Copyright (c) 2018-2022 Jaakko Pasanen

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Not shipped

The Microsoft Edge WebView2 Runtime, which draws Dannify's window, is part of
Windows and is not distributed with Dannify. On macOS the window is drawn by
the system's own WebKit, which is not distributed with Dannify either.
