import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from flask import Flask

from app import storage, web, session_manager, tasks, browser_session
from app.client import CourseClient
from app.diagnostics import describe


class Offline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'storage.json'
        for p in [patch.multiple(storage, DATA_DIR=tmp.name, DATA_FILE=str(self.path),
                                 TEMPLATE_FILE=str(self.path.with_suffix('.template'))),
                  patch.object(requests.Session, 'request', side_effect=AssertionError('offline'))]:
            p.start()
            self.addCleanup(p.stop)

class LocalTests(Offline):
    def test_concurrent(self):
        with ThreadPoolExecutor(6) as workers:
            futures = [workers.submit(fun, val) for _ in range(6) for fun, val in [
                (lambda items: storage.save_grab_list(items, expected_revision=0), ['test']), (storage.save_cookie_jar, [{'name':'a','value':'b'}]),
                (storage.save_settings, {'a':1}), (storage.save_settings, {'b':2})]]
            for f in futures:
                f.result()
        self.assertEqual(storage.get_grab_list(), ['test'])
        self.assertEqual(storage.get_cookies(), {'a':'b'})
        self.assertEqual(storage.get_settings(), {'a':1, 'b':2})

    def test_only_one_writer_per_revision(self):
        with ThreadPoolExecutor(6) as workers:
            results = list(workers.map(
                lambda n: storage.save_grab_list([n], expected_revision=0), range(6)))
        self.assertEqual(results.count(1), 1)
        self.assertEqual(storage.grab_list_snapshot(), ([results.index(1)], 1))

    def test_corruption(self):
        self.path.write_text('{')
        self.assertEqual(storage.get_grab_list(), [])
        self.assertEqual(next(self.path.parent.glob('*.corrupt')).read_text(), '{')

    def test_write_error(self):
        storage.save_grab_list(['old'], expected_revision=0)
        with self.assertRaises(TypeError):
            storage.save_grab_list([object()], expected_revision=1)
        self.assertEqual(storage.get_grab_list(), ['old'])
        self.assertFalse(list(self.path.parent.glob('*.tmp')))

    def test_html_expired(self):
        c = CourseClient()
        resp = Mock(status_code=200, headers={'Content-Type':'text/html'}, url='authserver')
        resp.json.side_effect = ValueError
        c.session.request = Mock(return_value=resp)
        c.renew_session = Mock(return_value=True)
        self.assertEqual(c.query_yxkc()['code'], -401)
        self.assertEqual(c.session.request.call_count, 2)
        self.assertEqual(c.add_course('test')['code'], -401)
        self.assertEqual(c.session.request.call_count, 3)

    def test_technical_diagnostics_keep_http_and_business_codes_separate(self):
        c = CourseClient()
        for status, data, expected in [
            (403, {'code':-18, 'message':'访问未经授权'}, ['HTTP 403','code=-18','访问未经授权','本地错误码 -401']),
            (429, {'message':'请求过多'}, ['HTTP 429','请求过多','本地错误码 -429']),
            (200, {'code':-401,'message':'会话已到期'}, ['HTTP 200','code=-401','会话已到期']),
        ]:
            resp = Mock(status_code=status, headers={})
            resp.json.return_value = data
            c.session.request = Mock(return_value=resp)
            result = c.add_course('test')
            for fragment in expected:
                self.assertIn(fragment, describe(result))
            self.assertEqual(set(result), {'code','message'})

    def test_html_and_timeout_no_raw_response_in_diagnostics(self):
        c = CourseClient()
        resp = Mock(status_code=200, headers={'Content-Type':'text/html'},
                    url='https://authserver/?ticket=secret', text='secret')
        resp.json.side_effect = ValueError()
        c.session.request = Mock(side_effect=[resp, requests.Timeout('secret')])
        html, timeout = describe(c.add_course('test')), describe(c.add_course('test'))
        self.assertIn('返回登录页', html)
        self.assertIn('请求超时', timeout)
        self.assertNotIn('secret', html + timeout)

    def test_write_timeouts_and_no_replay(self):
        client = CourseClient()
        for action, seconds in [
            (lambda: client.add_course('test'), 60),
            (lambda: client.add_course('test', hlct=1), 60),
            (lambda: client.cancel_course('test'), 60),
            (client.query_yxkc, 15),
            (client.load_config, 15),
        ]:
            client.session.request = Mock(side_effect=requests.Timeout())
            self.assertEqual(action()['code'], -503)
            client.session.request.assert_called_once()
            self.assertEqual(client.session.request.call_args.kwargs['timeout'], seconds)

    def test_rate_and_timeout(self):
        c = CourseClient()
        c.session.request = Mock(side_effect=[Mock(status_code=429), requests.Timeout()])
        self.assertEqual(c.cancel_course('test')['code'], -429)
        self.assertEqual(c.add_course('test')['code'], -503)


class Routes(Offline):
    def setUp(self):
        super().setUp()
        app = Flask(__name__)
        app.config.update(TESTING=True, LICENSE_DIR=str(Path(__file__).resolve().parents[1]))
        app.register_blueprint(web.api)
        self.http = app.test_client()
        self.client = Mock(session_id='session')
        p = patch.object(session_manager, 'get_client', return_value=self.client)
        p.start()
        self.addCleanup(p.stop)

    def test_license(self):
        with self.http.get('/license') as r:
            self.assertIn('禁止商业利用', r.get_data(as_text=True))

    def test_query_errors(self):
        self.client.query_hzkc.return_value = self.client.query_yxkc.return_value = {'code':-401}
        self.assertEqual(self.http.post('/api/courses/query', json={'pools':['02']}).json['code'], -401)
        self.assertEqual(self.http.get('/api/courses/selected').json['code'], -401)
        self.client.query_yxkc.assert_called_once()

    def test_failed_login(self):
        self.client.check_login.return_value = False
        with patch.object(session_manager, 'status', return_value={}):
            self.assertFalse(self.http.get('/api/cookies/check').json['logged_in'])

    def test_repeated_page(self):
        self.client.query_kxkc.return_value = {'rows':[{'kcrwdm':i} for i in range(50)]}
        r = self.http.post('/api/courses/query_detail', json={'xklxdm':'02'}).json
        self.assertTrue(r['partial'])
        self.assertEqual(r['total'], 50)
        self.assertEqual(self.client.query_kxkc.call_count, 2)

    def test_single_confirmation(self):
        self.client.add_course.return_value = {'code':0}
        self.http.post('/api/courses/add', json={'kcrwdm':'new','confirm':True,'xklxdm':'02'})
        self.client.add_course.assert_called_once_with('new','',-1,hlct=1,xklxdm='02')

    def test_groups_saved_without_authorizations(self):
        self.http.post('/api/grab_list', json={'revision':0, 'items':[
            {'kcrwdm':'a', 'group':'  同组 ', 'session_id':'unused', 'autoReplace':True},
            {'kcrwdm':'b'}]})
        items = self.http.get('/api/grab_list').json['data']
        self.assertEqual([c['group'] for c in items], ['同组', ''])
        self.assertNotIn('session_id', items[0])
        self.assertNotIn('autoReplace', items[0])

    def test_manual_cancel_requires_original_session(self):
        self.client.cancel_course.return_value = dict(code=0)
        data = dict(kcrwdm='old', xklxdm='08')
        self.assertEqual(self.http.post('/api/courses/cancel', json=data).json['code'], -409)
        self.client.cancel_course.assert_not_called()
        self.assertEqual(self.http.post('/api/courses/cancel', json=dict(data, session_id='session')).json['code'], 0)
        self.client.cancel_course.assert_called_once()

    def test_invalid_save_keeps_list(self):
        self.http.post('/api/grab_list', json={'revision':0, 'items':[{'kcrwdm':'old'}]})
        for data in [{}, {'items':[None]}, {'items':None}]:
            self.assertEqual(self.http.post('/api/grab_list', json=data).status_code, 400)
        self.assertEqual(self.http.get('/api/grab_list').json['data'][0]['kcrwdm'], 'old')

    def test_incomplete_page_is_not_success(self):
        for result in [dict(rows=[], total='2'), dict(rows=[], partial=True),
                       dict(rows=[], code=True), dict(rows=[], code=429)]:
            self.client.query_yxkc.return_value = result
            self.assertLess(self.http.get('/api/courses/selected').json['code'], 0)

    def test_changed_session(self):
        for action in ['cancel','add']:
            r = self.http.post('/api/courses/'+action, json={'kcrwdm':'id','session_id':'another'})
            self.assertEqual(r.json['code'], -409)
        self.client.cancel_course.assert_not_called()
        self.client.add_course.assert_not_called()

    def test_stale_list_cannot_overwrite_another_page(self):
        url = '/api/grab_list'
        other = self.http.application.test_client()
        first = self.http.get(url).json
        second = other.get(url).json
        result = self.http.post(url, json=dict(revision=first['revision'], items=[dict(kcrwdm='A')]))
        self.assertEqual(result.status_code, 200)
        self.assertGreater(result.json['revision'], first['revision'])
        for fields in [dict(revision=second['revision']), {}, dict(revision=True)]:
            response = other.post(url, json=dict(items=[], **fields))
            self.assertEqual(response.status_code, 409)
        self.assertEqual(other.get(url).json['data'][0]['kcrwdm'], 'A')

    def test_legacy_list_and_invalid_course(self):
        storage.save(dict(grab_list=[dict(kcrwdm='A')]))
        url = '/api/grab_list'
        self.assertEqual(self.http.get(url).json['revision'], 0)
        self.assertEqual(self.http.post(url, json=dict(revision=0, items=[{}])).status_code, 400)
        self.assertEqual(storage.get_grab_list(), [dict(kcrwdm='A')])


class Recovery(Offline):
    def setUp(self):
        super().setUp()
        self.old = CourseClient()
        for mock in (patch.object(session_manager, '_client', self.old),
                     patch.dict(session_manager._state, logged_in=False, last_error='expired')):
            mock.start()
            self.addCleanup(mock.stop)

    def test_expiry_uses_clean_window(self):
        with patch.object(session_manager.browser_session, 'open_login') as login, patch.object(
            session_manager.browser_session, '_login_handler', None
        ):
            session_manager.open_browser_login()
            login.assert_called_once_with(fresh=True)

    def test_old_heartbeat_cannot_expire_new_login(self):
        def late_failure():
            session_manager._on_browser_login([dict(name='session', value='new', domain='local')])
            return dict(code=-401)

        with patch.object(self.old, 'load_config', side_effect=late_failure):
            session_manager.ping()
        self.assertTrue(session_manager._state['logged_in'])
        self.assertIsNot(session_manager.get_client(), self.old)
        self.assertEqual(storage.get_cookies(), {'session':'new'})

    def test_heartbeat_does_not_redirect_interactive_login(self):
        with patch.object(self.old, 'load_config', return_value=dict(code=-401)), patch.object(
            session_manager.browser_session, 'status', return_value=dict(running=True, headless=False)
        ), patch.object(session_manager.browser_session, 'refresh') as refresh:
            self.assertFalse(session_manager.ping())
            refresh.assert_not_called()


class ClearLogin(Offline):
    def setUp(self):
        super().setUp()
        self.client = CourseClient()
        for mock in (patch.object(session_manager, '_client', self.client),
                     patch.dict(session_manager._state, logged_in=True, mode='browser'),
                     patch.dict(browser_session._state, message='old'),
                     patch.object(tasks, 'manager', tasks.TaskManager())):
            mock.start()
            self.addCleanup(mock.stop)
        self.profile = self.path.parent / 'browser-profile'
        self.profile.mkdir()
        (self.profile / 'Cookies').write_text('dummy')
        storage.save(dict(cookies={'old':'dummy'}, cookie_jar=[dict(name='old', value='dummy')],
                          config={'old':True}, grab_list=[dict(kcrwdm='a')], grab_revision=7,
                          settings=dict(session_mode='browser', temporary_login=True,
                                        auto_close_browser=False)))
        app = Flask(__name__)
        app.register_blueprint(web.api)
        self.http = app.test_client()

    def clear(self):
        return self.http.post('/api/cookies/clear', json={'confirm':True})

    def test_clear_preserves_list_and_settings_and_blocks_stale_writes(self):
        for _ in range(2):
            self.assertEqual(self.clear().json['code'], 0)
        session_manager._on_renewed(self.client)
        session_manager.save_current_config(self.client, {'old': True})
        session_manager.note_success(self.client)
        self.assertIsNone(session_manager.get_client())
        self.assertFalse(session_manager._state['logged_in'])
        self.assertEqual(browser_session.status()['message'], '')
        self.assertFalse(self.profile.exists())
        self.assertEqual(storage.get_settings(), dict(auto_close_browser=False))
        self.assertEqual(storage.grab_list_snapshot(), ([dict(kcrwdm='a')], 7))
        self.assertFalse(storage.get_cookie_jar() or storage.get_cookies() or storage.get_config())
        self.assertFalse(session_manager.start_browser(headless=True)[0])

    def test_requires_confirm_and_idle(self):
        for data in [{}, dict(confirm=1), dict(confirm=False)]:
            self.assertEqual(self.http.post('/api/cookies/clear', json=data).status_code, 400)
        tasks.manager.current = Mock()
        tasks.manager.current.active.return_value = True
        self.assertEqual(self.clear().status_code, 409)
        self.assertTrue(self.profile.exists() and storage.get_cookie_jar())

    def test_close_timeout_and_busy_profile_are_retryable(self):
        with patch.object(browser_session, 'close', return_value=False):
            self.assertEqual(self.clear().status_code, 409)
            self.assertTrue(storage.get_cookie_jar())
        with patch.object(browser_session.shutil, 'rmtree', side_effect=PermissionError):
            self.assertEqual(self.clear().status_code, 409)
            self.assertFalse(storage.get_cookie_jar())
        self.assertEqual(self.clear().status_code, 200)
        self.assertFalse(self.profile.exists())
