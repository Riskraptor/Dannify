"""Picking which of a Google account's channels (brand accounts) Dannify acts
as. Against stand-ins for YouTube: nothing here touches a real account, and
YouTube's answers are written in the shapes its channel switcher has used."""

from __future__ import annotations

import pytest

from dannify import account, control

BRAND = '112233445566778899001'
OTHER = '998877665544332211009'


def item(name, page='', selected=False, handle='', disabled=False, renderer='accountItem'):
    tokens = [{'accountStateToken': {'hasChannel': True, 'obfuscatedGaiaId': 'x'}}]
    if page:
        tokens.insert(0, {'pageIdToken': {'pageId': page}})
    body = {
        'accountName': {'simpleText': name},
        'accountPhoto': {'thumbnails': [{'url': f'https://yt3.ggpht.com/{name}=s88-c-k'}]},
        'isSelected': selected,
        'isDisabled': disabled,
        'hasChannel': True,
        'serviceEndpoint': {'selectActiveIdentityEndpoint': {'supportedTokens': tokens}},
    }
    if handle:
        body['channelHandle'] = {'runs': [{'text': handle}]}
    return {renderer: body}


def menu(*sections):
    """The account menu's shape: sections, each one Google account's."""

    return {'actions': [{'getMultiPageMenuAction': {'menu': {'multiPageMenuRenderer': {'sections': [
        {'accountSectionListRenderer': {'contents': [{'accountItemSectionRenderer': {'contents': list(items)}}]}}
        for items in sections
    ]}}}}]}


def test_the_accounts_own_channel_comes_first_then_its_brand_accounts():
    got = account.parse_channels(menu([
        item('Brand Music', BRAND, handle='@brandmusic'),
        item('David', selected=True, handle='@david'),
        item('Old one', OTHER, disabled=True),
    ]))
    assert [(c['id'], c['name'], c['handle']) for c in got] == [
        ('', 'David', '@david'), (BRAND, 'Brand Music', '@brandmusic'),
    ]
    assert got[1]['photo'] == 'https://yt3.ggpht.com/Brand Music=s120'


def test_the_channel_switcher_page_is_read_too():
    response = {'contents': [{'channelSwitcherPageRenderer': {'contents': [
        item('David', renderer='accountItemRenderer', selected=True),
        item('Brand Music', BRAND, renderer='accountItemRenderer'),
        item('Brand Music', BRAND, renderer='accountItemRenderer'),  # listed twice: once
    ]}}]}
    assert [c['id'] for c in account.parse_channels(response)] == ['', BRAND]


def test_only_the_google_account_in_use_counts():
    got = account.parse_channels(menu(
        [item('Someone else'), item('Their brand', OTHER)],
        [item('David', selected=True), item('Brand Music', BRAND)],
    ))
    assert [c['name'] for c in got] == ['David', 'Brand Music']


@pytest.mark.parametrize('response', [
    {}, None, [], 'nonsense', {'actions': [{'openPopupAction': {}}]},
    # Brand accounts with no item that is the account itself: not told apart
    # from another account's, so nothing is offered.
    menu([item('Brand Music', BRAND)]),
])
def test_an_answer_that_cannot_be_read_is_no_list(response):
    assert account.parse_channels(response) == []


class FakeYT:
    """A client as some user: get_account_info answers as *answers_as*."""

    made: list = []

    def __init__(self, user, listing, answers_as):
        self.user = user
        self.listing = listing
        self.answers_as = answers_as

    def _send_request(self, endpoint, body):
        assert endpoint == 'account/accounts_list'
        return self.listing

    def get_account_info(self):
        who = self.answers_as(self.user)
        if isinstance(who, Exception):
            raise who
        return who


@pytest.fixture
def signed_in(monkeypatch, tmp_path):
    from dannify import vault

    monkeypatch.setattr(vault, '_protect', lambda raw: b'RAW0' + raw)
    monkeypatch.setattr(vault, '_unprotect', lambda blob: blob[4:])
    monkeypatch.setattr(vault, '_atomic_write', lambda path, blob: path.write_bytes(blob))
    monkeypatch.setitem(account._state, 'cookies', {'__Secure-3PAPISID': 'abc', 'SID': 'x'})
    monkeypatch.setitem(account._state, 'profile', {'name': 'David', 'handle': '@david', 'photo': ''})
    monkeypatch.setitem(account._state, 'channel', {})
    monkeypatch.setitem(account._state, 'path', tmp_path / 'account.dat')
    monkeypatch.setitem(account._state, 'visitor_id', account._state.get('visitor_id', ''))
    monkeypatch.setitem(account._state, 'visitor_gen', account._state.get('visitor_gen', -1))
    monkeypatch.setattr(control, 'require', lambda feature: None)
    listing = menu([item('David', selected=True, handle='@david'), item('Brand Music', BRAND, handle='@brandmusic')])
    answers = {'': {'accountName': 'David', 'channelHandle': '@david', 'accountPhotoUrl': 'https://p/d'},
               BRAND: {'accountName': 'Brand Music', 'channelHandle': '@brandmusic'}}
    state = {'answers': answers, 'made': []}

    def plain(user=''):
        state['made'].append(user)
        return FakeYT(user, listing, lambda u: state['answers'][u])

    monkeypatch.setattr(account, '_plain_client', plain)
    yield state
    # No stand-in client left cached for the tests after these.
    account._local.__dict__.clear()
    account._state['gen'] += 1


def test_a_brand_account_is_taken_once_youtube_answers_as_it(signed_in):
    gen = account._state['gen']
    got = account.set_channel(BRAND)
    assert got['channel'] == BRAND and got['profile']['name'] == 'Brand Music'
    assert account.channel_id() == BRAND and account._state['gen'] > gen
    # Asked as it before it was taken.
    assert BRAND in signed_in['made']
    # Kept with the session, and read back by the next start.
    account._state['channel'] = {}
    account.init(account._state['path'].parent)
    assert account.channel_id() == BRAND


def test_every_account_call_is_made_as_the_channel(signed_in, monkeypatch):
    made = []

    class Spy:
        def __init__(self, auth=None, user=None, requests_session=None):
            made.append(user)
            self.base_headers = {'X-Goog-Visitor-Id': 'v'}

    monkeypatch.setattr(account, 'YTMusic', Spy)
    account.set_channel(BRAND)
    account.client(require_auth=True)
    account.set_channel('')
    account.client(require_auth=True)
    assert made == [BRAND, None]


def test_back_to_the_accounts_own_channel(signed_in):
    account.set_channel(BRAND)
    got = account.set_channel('')
    assert got['channel'] == '' and got['profile'] == {'name': 'David', 'handle': '@david', 'photo': 'https://p/d'}
    assert account.channel_id() == ''


def test_a_switch_youtube_ignored_or_refused_changes_nothing(signed_in):
    # Answered as the account's own channel: YouTube did not switch.
    signed_in['answers'][BRAND] = {'accountName': 'David', 'channelHandle': '@david'}
    with pytest.raises(account.NotSwitched):
        account.set_channel(BRAND)
    signed_in['answers'][BRAND] = RuntimeError('Server returned HTTP 403')
    with pytest.raises(RuntimeError):
        account.set_channel(BRAND)
    assert account.channel_id() == '' and account.profile()['name'] == 'David'


@pytest.mark.parametrize('cid', [OTHER, 'not-a-number', '1' * 40])
def test_only_a_channel_the_account_lists_is_taken(signed_in, cid):
    with pytest.raises(ValueError):
        account.set_channel(cid)
    assert account.channel_id() == ''


def test_signing_out_or_in_again_starts_on_the_accounts_own(signed_in, monkeypatch):
    account.set_channel(BRAND)
    account.sign_out()
    assert account.channel_id() == '' and account.status()['channel'] == ''

    class Valid:
        def __init__(self, **kwargs):
            pass

        def get_account_info(self):
            return {'accountName': 'David'}

    monkeypatch.setitem(account._state, 'channel', {'id': BRAND, 'name': 'Brand Music'})
    monkeypatch.setattr(account, 'YTMusic', Valid)
    account.sign_in({'__Secure-3PAPISID': 'new', 'SID': 'y'})
    assert account.channel_id() == ''


def test_a_kept_channel_that_is_not_one_is_ignored():
    assert account._kept_channel({'id': '../x'}) == {}
    assert account._kept_channel('nope') == {}
    assert account._kept_channel({'id': BRAND, 'name': 'B'})['id'] == BRAND
