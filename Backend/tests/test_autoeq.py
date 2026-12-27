"""The headphones' correction from AutoEq (autoeq.py, routes/sound.py), with
the network stood in for: the list read and searched, a model's filters
read, only listed models ever fetched, and both kept for use offline."""

from __future__ import annotations

import asyncio
import os
import time

import pytest
from fastapi import HTTPException

from dannify import autoeq
from dannify.routes import sound as route

INDEX = """# Index
This is a list of all equalization profiles.

- [Sennheiser HD 600](./oratory1990/over-ear/Sennheiser%20HD%20600) by oratory1990
- [Sennheiser HD 600](./crinacle/GRAS%2043AG-7%20over-ear/Sennheiser%20HD%20600) by crinacle on GRAS 43AG-7
- [Denon AH-D600](./Innerfidelity/over-ear/Denon%20AH-D600) by Innerfidelity
- [1MORE Aero (ANC Off)](./HypetheSonics/GRAS%20RA0045%20in-ear/1MORE%20Aero%20(ANC%20Off)) by HypetheSonics on GRAS RA0045
- [Apple EarPods](./Rtings/earbud/Apple%20EarPods) by Rtings
- [Bad](./../../etc/passwd) by nobody
not a model line
"""

HD600 = """Preamp: -6.3 dB
Filter 1: ON LSC Fc 105 Hz Gain 6.5 dB Q 0.70
Filter 2: ON PK Fc 125 Hz Gain -2.7 dB Q 0.55
Filter 3: OFF PK Fc 8445 Hz Gain 3.3 dB Q 1.61
Filter 4: ON HSC Fc 10000 Hz Gain -3.1 dB Q 0.70
Filter 5: ON PK Fc 99999 Hz Gain 3.0 dB Q 1.00
Filter 6: ON LP Fc 18000 Hz Gain 0.0 dB Q 0.70
"""


@pytest.fixture
def net(monkeypatch, tmp_path):
    """AutoEq as a dict of address to text; what was asked is kept in order."""

    pages = {f'{autoeq.BASE}/INDEX.md': INDEX}
    asked = []

    def fetch(url):
        asked.append(url)
        if url not in pages:
            if pages.get('offline'):
                raise autoeq.Offline('no line')
            raise autoeq.Unknown(url)
        if pages.get('offline'):
            raise autoeq.Offline('no line')
        return pages[url]

    monkeypatch.setattr(autoeq, '_fetch', fetch)
    monkeypatch.setattr(autoeq, '_entries', None)
    autoeq.init(tmp_path)
    yield pages, asked, tmp_path / 'autoeq'
    autoeq._entries = None
    autoeq.init(None)


def test_reads_the_list_with_brackets_rigs_and_forms():
    got = autoeq.parse_index(INDEX)
    names = [e['name'] for e in got]
    assert names == ['Sennheiser HD 600', 'Sennheiser HD 600', 'Denon AH-D600', '1MORE Aero (ANC Off)', 'Apple EarPods']
    assert got[1]['source'] == 'crinacle' and got[1]['rig'] == 'GRAS 43AG-7' and got[1]['form'] == 'over-ear'
    assert got[3]['path'] == './HypetheSonics/GRAS%20RA0045%20in-ear/1MORE%20Aero%20(ANC%20Off)'
    assert got[3]['form'] == 'in-ear' and got[4]['form'] == 'earbud'


def test_search_puts_the_model_asked_for_first_with_or_without_spaces(net):
    for query in ('hd 600', 'HD600', 'sennheiser hd-600', 'SENNHEISER'):
        found = autoeq.search(query)
        assert found[0]['name'] == 'Sennheiser HD 600', query
        assert found[0]['source'] == 'oratory1990', 'the better rig first'
    assert [e['name'] for e in autoeq.search('aero anc')] == ['1MORE Aero (ANC Off)']
    assert autoeq.search('   ') == [] and autoeq.search('nothing like this') == []
    assert len(autoeq.search('e', limit=2)) == 2
    assert 'key' not in autoeq.search('earpods')[0]


def test_reads_a_models_filters_leaving_out_what_cannot_be_played():
    got = autoeq.parse_parametric(HD600)
    assert got['preamp'] == -6.3
    assert got['filters'] == [
        {'type': 'lowshelf', 'f': 105.0, 'gain': 6.5, 'q': 0.7},
        {'type': 'peaking', 'f': 125.0, 'gain': -2.7, 'q': 0.55},
        {'type': 'highshelf', 'f': 10000.0, 'gain': -3.1, 'q': 0.7},
    ]
    with pytest.raises(ValueError):
        autoeq.parse_parametric('Preamp: -1 dB\n')


def test_fetches_only_a_listed_model_and_keeps_it_for_offline(net):
    pages, asked, folder = net
    url = f'{autoeq.BASE}/HypetheSonics/GRAS%20RA0045%20in-ear/1MORE%20Aero%20%28ANC%20Off%29/1MORE%20Aero%20%28ANC%20Off%29%20ParametricEQ.txt'
    pages[url] = HD600
    got = autoeq.profile('./HypetheSonics/GRAS%20RA0045%20in-ear/1MORE%20Aero%20(ANC%20Off)')
    assert got['name'] == '1MORE Aero (ANC Off)' and got['source'] == 'HypetheSonics' and len(got['filters']) == 3
    assert asked[-1] == url
    with pytest.raises(autoeq.Unknown):
        autoeq.profile('./../../somewhere/else')
    assert all('somewhere' not in a for a in asked), 'nothing unlisted is fetched'
    # Offline, the kept copy answers.
    pages['offline'] = True
    again = autoeq.profile('./HypetheSonics/GRAS%20RA0045%20in-ear/1MORE%20Aero%20(ANC%20Off)')
    assert again['filters'] == got['filters']
    assert (folder / 'INDEX.md').exists() and any((folder / 'models').iterdir())


def test_the_list_is_kept_for_a_month_and_an_old_copy_beats_none_offline(net):
    pages, asked, folder = net
    autoeq.search('hd600')
    assert asked == [f'{autoeq.BASE}/INDEX.md']
    autoeq._entries = None
    autoeq.search('hd600')
    assert len(asked) == 1, 'a fresh copy is not fetched again'
    month_ago = time.time() - autoeq.INDEX_FRESH_FOR - 60
    os.utime(folder / 'INDEX.md', (month_ago, month_ago))
    autoeq._entries = None
    pages['offline'] = True
    assert autoeq.search('hd600')[0]['name'] == 'Sennheiser HD 600'
    assert len(asked) == 2, 'it tried for a new one first'
    (folder / 'INDEX.md').unlink()
    autoeq._entries = None
    with pytest.raises(autoeq.Offline):
        autoeq.search('hd600')


def test_the_addresses_answer_as_documented(net):
    pages, _, _ = net
    assert asyncio.run(route.autoeq_search_endpoint(q=''))['results'] == []
    assert asyncio.run(route.autoeq_search_endpoint(q='earpods'))['results'][0]['form'] == 'earbud'
    with pytest.raises(HTTPException) as e:
        asyncio.run(route.autoeq_profile_endpoint(path='./nowhere/at/all'))
    assert e.value.status_code == 404 and e.value.detail == 'unknown'
    pages['offline'] = True
    autoeq._entries = None
    (autoeq._dir() / 'INDEX.md').unlink()
    with pytest.raises(HTTPException) as e:
        asyncio.run(route.autoeq_search_endpoint(q='hd600'))
    assert e.value.status_code == 503 and e.value.detail == 'offline'
