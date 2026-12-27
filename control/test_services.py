"""The Render services: listed with the owner's API key (a secret never
shown or logged), Dannify's marked, and one service the owner picked
suspended, resumed or deployed again, each with a fresh code and in the
activity. Render's API is answered from memory: never the real one."""

from __future__ import annotations

import logging

import pytest

from control import config, render
from control.conftest import FakeRender, Owner, environment

KEY = FakeRender.KEY


def act(t: Owner, sid: str, action: str, **fields):
    page = t.client.get(f'/services/{sid}/{action}')
    assert page.status_code == 200, page.text
    return t.client.post(f'/services/{sid}/{action}', data={'csrf': t.csrf(page.text), **fields})


def test_without_a_key_the_page_says_calmly_how_to_add_one():
    t = Owner()
    t.sign_in()
    html = t.client.get('/services').text
    assert 'Add <code>RENDER_API_KEY</code> on Render to manage services here' in html
    assert 'API keys' in html and 'Environment' in html and 'rnd_' in html
    assert t.client.get('/services/srv-relay00001/suspend').headers['location'] == '/services'
    page = t.client.get('/services')
    done = t.client.post('/services/srv-relay00001/suspend', data={'csrf': t.csrf(page.text), 'code': t.next_code()})
    assert done.status_code == 303 and done.headers['location'] == '/services'


def test_the_services_are_listed_with_dannifys_marked():
    fake = FakeRender()
    t = Owner(render=fake, RENDER_API_KEY=KEY)
    t.sign_in()
    html = t.client.get('/services').text
    for name in ('dannify-control', 'dannify-relay', 'dannify-live', 'Danstore'):
        assert f'<b>{name}</b>' in html
    assert html.index('dannify-control') < html.index('Danstore'), 'Dannify’s first'
    assert html.count('>Dannify</span>') == 3 and '>Not Dannify</span>' in html
    assert 'Web service · frankfurt · free' in html and 'Build failed' in html and 'Control v3' in html and 'more' not in html.split('Control v3')[1][:20]
    assert '>This site</span>' in html
    assert 'href="/services/srv-control0001/suspend"' not in html, 'this site cannot suspend itself'
    assert 'href="/services/srv-relay00001/suspend"' in html and 'href="/services/srv-store00001/resume"' in html
    assert 'href="/services/srv-store00001/redeploy"' not in html, 'a suspended one is resumed first'
    assert fake.keys == {KEY} and KEY not in html
    calls = len(fake.calls)
    t.client.get('/services')
    assert len(fake.calls) == calls, 'kept for half a minute'
    t.client.get('/services?fresh=1')
    assert len(fake.calls) > calls


def test_an_action_needs_a_fresh_code_and_is_written_to_the_activity(caplog):
    caplog.set_level(logging.INFO, logger='control')
    fake = FakeRender()
    t = Owner(render=fake, RENDER_API_KEY=KEY, state=True)
    t.sign_in()
    review = t.client.get('/services/srv-relay00001/suspend').text
    assert 'Suspend: dannify-relay' in review and 'Every app’s line and every listening room go through this one' in review
    assert 'name="code"' in review
    wrong = act(t, 'srv-relay00001', 'suspend', code='000000')
    assert wrong.status_code == 401 and not fake.acted(), 'nothing done without the right code'
    none = act(t, 'srv-relay00001', 'suspend')
    assert none.status_code == 401 and not fake.acted()
    done = act(t, 'srv-relay00001', 'suspend', code=t.next_code())
    assert done.status_code == 303 and done.headers['location'] == '/services?fresh=1'
    assert fake.acted() == [('POST', f'{render.API}/services/srv-relay00001/suspend')]
    assert fake.services[1]['suspended'] == 'suspended'
    assert any('Render: suspended: dannify-relay (srv-relay00001)' in a['w'] for a in t.site.account.audit)
    assert 'Suspended: dannify-relay' in t.client.get('/services').text
    redeploy = act(t, 'srv-live000001', 'redeploy', code=t.next_code())
    assert redeploy.status_code == 303
    assert fake.calls[-1] == ('POST', f'{render.API}/services/srv-live000001/deploys', {'clearCache': 'do_not_clear'})
    resume = act(t, 'srv-store00001', 'resume', code=t.next_code())
    assert resume.status_code == 303 and fake.services[3]['suspended'] == 'not_suspended'
    assert KEY not in caplog.text and 'rnd_' not in caplog.text, 'the key is never logged'


def test_never_a_service_the_owner_did_not_pick_or_one_not_in_the_workspace():
    fake = FakeRender()
    t = Owner(render=fake, RENDER_API_KEY=KEY)
    t.sign_in()
    for path in ('/services/srv-nothere0001/suspend', '/services/srv-relay00001/delete', '/services/SRV-relay00001/suspend',
                 '/services/srv-control0001/suspend', '/services/srv-relay00001/resume'):
        assert t.client.get(path).headers.get('location') == '/services', path
    assert t.client.get('/services/..%2Fowners/suspend').status_code == 404
    page = t.client.get('/services')
    for sid, action in (('srv-nothere0001', 'suspend'), ('srv-relay00001', 'delete'), ('srv-control0001', 'suspend')):
        done = t.client.post(f'/services/{sid}/{action}', data={'csrf': t.csrf(page.text), 'code': t.next_code()})
        assert done.status_code == 303 and done.headers['location'] == '/services', (sid, action)
    assert not fake.acted(), 'nothing done'
    # No CSRF token: refused before anything.
    assert t.client.post('/services/srv-relay00001/suspend', data={'code': t.next_code()}).status_code == 403
    # Taken out of the workspace between the review and the code: nothing done.
    act_page = t.client.get('/services/srv-relay00001/suspend')
    fake.services = [s for s in fake.services if s['id'] != 'srv-relay00001']
    done = t.client.post('/services/srv-relay00001/suspend', data={'csrf': t.csrf(act_page.text), 'code': t.next_code()})
    assert done.status_code == 303 and not fake.acted()


def test_render_refusing_the_key_is_said_plainly():
    fake = FakeRender()
    fake.status = 401
    t = Owner(render=fake, RENDER_API_KEY=KEY)
    t.sign_in()
    page = t.client.get('/services')
    assert page.status_code == 502 and 'Render refused the API key' in page.text and KEY not in page.text


def test_the_key_is_checked_and_kept_secret():
    settings = config.from_env(environment(RENDER_API_KEY=KEY))
    assert settings.render_key == KEY and KEY not in repr(settings)
    assert 'RENDER_API_KEY' in config.OPTIONAL_SECRETS, 'taken out of the environment at start'
    with pytest.raises(config.ConfigError) as caught:
        config.from_env(environment(RENDER_API_KEY='rnd_bad key\nX-Evil: 1'))
    assert 'RENDER_API_KEY' in str(caught.value) and 'Evil' not in str(caught.value)
    assert repr(render.Render(KEY)) == 'Render(key hidden)'
    with pytest.raises(render.RenderError):
        render.call('GET', 'https://example.com/v1/services', KEY)


def test_this_site_is_known_by_the_id_render_gives_it():
    fake = FakeRender()
    fake.services[1]['name'] = 'renamed-relay'
    t = Owner(render=fake, RENDER_API_KEY=KEY, RENDER_SERVICE_ID='srv-relay00001')
    assert t.settings.render_service_id == 'srv-relay00001'
    t.sign_in()
    html = t.client.get('/services').text
    relay = html.split('<b>renamed-relay</b>')[1].split('</li>')[0]
    assert '>This site</span>' in relay and 'href="/services/srv-relay00001/suspend"' not in html
    assert t.client.get('/services/srv-relay00001/suspend').headers['location'] == '/services'
    page = t.client.get('/services')
    done = t.client.post('/services/srv-relay00001/suspend', data={'csrf': t.csrf(page.text), 'code': t.next_code()})
    assert done.status_code == 303 and not fake.acted()
    # The name stays a fallback; a malformed id is not used, and does not stop the site.
    assert 'href="/services/srv-control0001/suspend"' not in html
    assert config.from_env(environment(RENDER_SERVICE_ID='not an id\n')).render_service_id == ''


def test_a_redirect_from_the_api_is_not_followed_with_the_key(monkeypatch):
    import http.server
    import threading

    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen.append((self.path, self.headers.get('Authorization')))
            if self.path.startswith('/v1/'):
                self.send_response(302)
                self.send_header('Location', f'http://127.0.0.1:{self.server.server_port}/elsewhere')
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'[]')

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(render, 'API', f'http://127.0.0.1:{server.server_port}/v1')
        status, _ = render.call('GET', f'{render.API}/services', KEY)
        assert status == 302, 'a redirect is an answer, not followed'
        assert seen == [('/v1/services', f'Bearer {KEY}')], 'nothing was sent anywhere else'
        with pytest.raises(render.RenderError):
            render.Render(KEY).services_now()
    finally:
        server.shutdown()
