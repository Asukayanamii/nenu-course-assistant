"""Run with python tests/browser_smoke.py. All browser requests are intercepted."""
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1] / 'app'
original = dict(kcmc='原课', kcrwdm='old', jxbdm='old-class', _xklxdm='02')
target = dict(kcmc='目标课', kcrwdm='new', xklxdm='08', kcptdm='p', pkrs=3, jxbrs=2)


def smoke():
    writes, dialogs, errors = [], [], []

    def route_local(route):
        path = urlparse(route.request.url).path
        if path == '/':
            return route.fulfill(path=ROOT / 'templates/index.html', content_type='text/html; charset=utf-8')
        if path.startswith('/static/'):
            return route.fulfill(path=ROOT / 'static' / Path(path).name, content_type='application/javascript')
        data = dict(code=0, session_id='s')
        if path == '/api/grab_list':
            data['data'] = [target]
        elif path == '/api/courses/selected':
            data['rows'] = [] if 'cancel:old' in writes else [original]
        elif path == '/api/courses/query_detail':
            data['rows'] = [target]
        elif path in ('/api/courses/add', '/api/courses/cancel'):
            body = route.request.post_data_json
            assert body['session_id'] == 's'
            writes.append(path.split('/')[-1] + ':' + body['kcrwdm'])
            if len(writes) == 1:
                data.update(code=-2, message='与 您的《原课》上课时间有冲突')
            elif len(writes) == 3:
                data.update(code=-1, message='已满')
        return route.fulfill(json=data)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.route('**/*', route_local)
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('dialog', lambda d: (dialogs.append(d.message), d.accept()))
        page.goto('http://offline.invalid/')
        page.click('#nav-grab')
        page.locator('#page-grab .toggle').click()
        page.get_by_role('button', name='指定原课').click()
        page.select_option('#grab-tbody select', '0')
        page.click('#btn-grab-start')
        page.locator('#progress-list').get_by_text('改选失败，已补回原课').wait_for()
        assert writes == ['add:new','cancel:old','add:new','add:old'], writes
        assert len(dialogs) == 1, dialogs
        assert not errors, errors
        print('PASS: one approval, verified restore flow, no external requests')
        browser.close()


if __name__ == '__main__':
    smoke()
