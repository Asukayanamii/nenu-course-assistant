"""Run with python tests/browser_smoke.py. All browser requests are intercepted."""
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1] / 'app'
original = dict(kcmc='原课', kcrwdm='old', jxbdm='old-class', _xklxdm='02')
target = dict(kcmc='目标课', kcrwdm='new', xklxdm='08', kcptdm='p', pkrs=3, jxbrs=2)


def smoke():
    writes, dialogs, errors = [], [], []
    saved = [dict(target, kcmc='备选课', kcrwdm='other'), target]

    def route_local(route):
        path = urlparse(route.request.url).path
        if path == '/':
            return route.fulfill(path=ROOT / 'templates/index.html', content_type='text/html; charset=utf-8')
        if path.startswith('/static/'):
            return route.fulfill(path=ROOT / 'static' / Path(path).name, content_type='application/javascript')
        data = dict(code=0, session_id='s')
        if path == '/api/grab_list':
            if route.request.method == 'POST':
                saved[:] = route.request.post_data_json['items']
            data['data'] = saved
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
        page.evaluate('''() => {
            window.messages = [];
            window.Notification = class {
                static async requestPermission() { return 'granted'; }
                constructor(title, options) { messages.push(options.body); }
            };
        }''')
        page.click('#notify-toggle')
        assert page.locator('#notify-toggle').get_attribute('aria-pressed') == 'true'
        assert page.get_by_role('button', name='上移').first.is_disabled()
        with page.expect_response('**/api/grab_list'):
            page.get_by_role('button', name='上移').last.click()
        assert [r['kcrwdm'] for r in saved] == ['new', 'other']
        with page.expect_response('**/api/grab_list'):
            page.get_by_role('button', name='移除').last.click()
        with page.expect_response('**/api/grab_list'):
            page.get_by_label('候选组').fill('  选修  ')
            page.get_by_label('候选组').blur()
        assert saved[0]['group'] == '选修'
        page.evaluate('''() => {
            const t = new Date(Date.now()+120000);
            document.querySelector('#start-at').value =
                new Date(t - t.getTimezoneOffset()*60000).toISOString().slice(0,19);
        }''')
        page.click('#btn-grab-start')
        page.locator('#grab-state', has_text='等待启动').wait_for()
        page.click('#btn-grab-stop')
        page.locator('#grab-state', has_text='任务已停止').wait_for()
        assert not writes
        page.click('#clear-start')
        page.locator('#page-grab .toggle').click()
        page.get_by_role('button', name='指定原课').click()
        page.select_option('#grab-tbody select', '0')
        page.click('#btn-grab-start')
        page.locator('#progress-list').get_by_text('改选失败，已补回原课').wait_for()
        assert writes == ['add:new','cancel:old','add:new','add:old'], writes
        assert len(dialogs) == 1, dialogs
        with page.expect_download() as exported:
            page.click('#export-log')
        assert '已补回原教学班' in exported.value.path().read_text(encoding='utf-8-sig')
        page.evaluate("for(let i=0; i<505; i++) addLog('info', String(i))")
        assert page.locator('#status-log > div').count() == 500
        assert page.get_by_role('button', name='下移').last.is_disabled()
        assert page.evaluate("messages.some(m => m.includes('任务结束'))")
        assert not errors, errors
        print('PASS: one approval, verified restore flow, no external requests')
        browser.close()


if __name__ == '__main__':
    smoke()
