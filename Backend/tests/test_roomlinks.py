import pytest

from dannify import roomlinks


@pytest.mark.parametrize(
    'link',
    [
        'dannify://join/ABC234',
        'dannify://join/abc234',
        'dannify://join?code=ABC234',
        'dannify://join/?c=ABC234',
        'https://dannify-app.vercel.app/r/ABC234',
        'https://dannify-app.vercel.app/r/abc234?from=share',
        'https://riskraptor.github.io/Dannify/join/?c=ABC234&e=1798000000',
        'https://riskraptor.github.io/Dannify/join/#ABC234',
    ],
)
def test_every_form_of_an_invite_gives_its_code(link):
    assert roomlinks.room_code(link) == 'ABC234'


@pytest.mark.parametrize(
    'link',
    [
        '',
        'dannify://join/ABC2340',  # seven
        'dannify://join/ABO234',  # no O in a code
        'dannify://settings',
        'http://dannify-app.vercel.app/r/ABC234',  # not https
        'https://dannify-app.vercel.app/x/ABC234',
        'C:\\Music\\song.dnf',
    ],
)
def test_what_is_not_an_invite_gives_nothing(link):
    assert roomlinks.room_code(link) == ''


def test_a_link_is_told_from_a_file():
    assert roomlinks.is_link('dannify://join/ABC234')
    assert roomlinks.is_link('  DANNIFY://join/ABC234')
    assert not roomlinks.is_link('C:\\Music\\song.dnf')


@pytest.mark.parametrize(
    'link',
    [
        'dannify://pair/ABCDEFGHJKLMNPQR',
        'dannify://pair/abcd-efgh-jklm-npqr',
        'DANNIFY://pair/ABCD-EFGH-JKLM-NPQR',
        'https://dannify-app.vercel.app/pair/#ABCD-EFGH-JKLM-NPQR',
        'https://dannify-app.vercel.app/pair#abcdefghjklmnpqr',
    ],
)
def test_every_form_of_a_pair_link_gives_its_code(link):
    assert roomlinks.pair_code(link) == 'ABCDEFGHJKLMNPQR'
    assert roomlinks.room_code(link) == ''


@pytest.mark.parametrize(
    'link',
    [
        '',
        'ABCDEFGHJKLMNPQR',  # a code typed is not a link
        'dannify://pair/ABCDEFGHJKLMNPQ',  # fifteen
        'dannify://pair/ABCDEFGHJKLMNPQRS',  # seventeen
        'dannify://pair/OBCDEFGHJKLMNPQR',  # no O in a code
        'http://dannify-app.vercel.app/pair/#ABCDEFGHJKLMNPQR',  # not https
        'https://dannify-app.vercel.app/pair/?c=ABCDEFGHJKLMNPQR',  # the code is never sent to a server
        'dannify://join/ABC234',
    ],
)
def test_what_is_not_a_pair_link_gives_nothing(link):
    assert roomlinks.pair_code(link) == ''


def test_a_pair_link_opens_the_pairing_and_an_invite_still_opens_its_room(monkeypatch):
    import main

    told = []
    monkeypatch.setattr(main, '_tell_window', told.append)
    assert main.open_link('dannify://pair/abcd-efgh-jklm-npqr') == 'ABCDEFGHJKLMNPQR'
    assert main.open_link('https://dannify-app.vercel.app/r/ABC234') == 'ABC234'
    assert main.open_link('dannify://settings') == ''
    assert told == [{'type': 'open_pair', 'code': 'ABCDEFGHJKLMNPQR'}, {'type': 'open_room', 'code': 'ABC234'}]


def test_a_linux_launch_with_an_invite_hands_it_over():
    from dannify.shell import core

    assert core.link_argument(['--minimized', 'dannify://join/ABC234']) == 'dannify://join/ABC234'
    assert core.link_argument(['/home/a/song.dnf']) == ''
