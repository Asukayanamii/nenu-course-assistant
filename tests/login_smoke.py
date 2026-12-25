"""真实 Edge + 模拟站点和业务 API，验证旧会话失效后的完整恢复。"""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from flask import Flask
from playwright.sync_api import BrowserType

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import browser_session, session_manager, storage, web
from app.client import CourseClient


def smoke():
    launch = BrowserType.launch_persistent_context
    profiles = []

    def offline(self, **kwargs):
        profiles.append(kwargs['user_data_dir'])
        kwargs.update(headless=True, service_workers='block', offline=True)
        ctx = launch(self, **kwargs)

        def route(request):
            if 'xsxk.html' in request.request.url:
                request.fulfill(content_type='text/html', body='<script>document.cookie="demo=login; path=/"</script>')
            else:
                request.fulfill(content_type='text/html', body='offline login')

        ctx.route('**/*', route)
        return ctx

    def post(client, path, *args, **kwargs):
        value = client.session.cookies.get('demo')
        if value == 'login':
            client.session.cookies.set('demo', 'rotated', domain='bkjx.nenu.edu.cn', path='/')
        if value in ('login', 'rotated'):
            return dict(code=0, data={}, rows=[])
        return dict(code=-401)

    with tempfile.TemporaryDirectory() as root, patch.multiple(
        storage, DATA_DIR=root, DATA_FILE=str(Path(root)/'storage.json'), TEMPLATE_FILE=''
    ), patch.object(BrowserType, 'launch_persistent_context', offline), patch.object(
        CourseClient, '_api_post', post
    ), patch('requests.Session.request', side_effect=AssertionError('external request')):
        storage.save_cookie_jar([dict(name='demo', value='expired', domain='bkjx.nenu.edu.cn')])
        app = Flask(__name__)
        app.register_blueprint(web.api)
        http = app.test_client()
        old = session_manager.get_client()
        try:
            assert not http.get('/api/cookies/check').json['logged_in']
            assert http.post('/api/browser/open').json['code'] == 0
            assert http.post('/api/browser/refresh').json['code'] < 0
            assert http.post('/api/browser/open?fresh=1').json['code'] == 0
            assert len(profiles) == 2 and profiles[0] != profiles[1]
            result = http.post('/api/browser/refresh?course=1').json
            assert result['logged_in'] and result['code'] == 0
            assert result['session_id'] != old.session_id
            assert storage.get_cookies()['demo'] == 'rotated'
            session_manager.note_failure(old)
            assert http.get('/api/cookies/check').json['logged_in']
            assert http.get('/api/courses/selected').json['code'] == 0
            assert http.post('/api/browser/close').json['code'] == 0
            session_manager.invalidate()
            assert http.get('/api/cookies/check').json['logged_in']
            assert http.post('/api/cookies/clear', json=dict(confirm=True)).json['code'] == 0
            assert not http.get('/api/cookies/check').json['logged_in']
            assert http.post('/api/browser/open').json['code'] == 0
            assert Path(profiles[-1]) == Path(root)/'browser-profile'
            assert http.post('/api/browser/refresh?course=1').json['logged_in']
            assert http.post('/api/cookies/clear', json=dict(confirm=True)).json['code'] == 0
            assert not http.get('/api/session/status').json['has_cookies']
            assert not browser_session.status()['running']
        finally:
            browser_session.close()
        assert all(not Path(directory).exists() for directory in profiles)
        print('PASS: expired, failed refresh, clean Edge, course page, rotated session, query, reload, clear, login, clear running Edge')


if __name__ == '__main__':
    smoke()
