"""Edge → real local Flask routes → mocked university client. No user files or network."""
import logging
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import session_manager, storage, tasks
from main import create_app

original = dict(xqjc='星期二05,06节', kcmc='原课', kcrwdm='old', jxbdm='old-class', _xklxdm='02')
target = dict(xqjc='星期三01,02节；星期四03,04节；星期五07,08节；星期二05,06节', kcmc='目标课', kcrwdm='new', xklxdm='08', kcptdm='p', pkrs=3, jxbrs=2)


def smoke():
    writes, dialogs, errors = [], [], []
    saved = [dict(target, kcmc='备选课', kcrwdm='other')]

    entered, release = threading.Event(), threading.Event()
    client = Mock(session_id='s')
    # 首次打开时登录还未恢复，随后由后台状态同步发现登录成功。
    checks = iter([False])
    client.check_login.side_effect = lambda: next(checks, True)
    client.load_combo.return_value = []
    client.get_xfqb.return_value = {}
    client.query_yxkc.side_effect = lambda **kw: dict(rows=[original] if (
        kw['xklxdm'] == '02' and 'cancel:old' not in writes) else [])
    client.query_hzkc.return_value = dict(rows=[dict(kcbh='001', kcptdm='p', kcmc="Teacher's 课程")])
    client.query_kxkc.return_value = dict(rows=[target])

    def add(key, *args, **kw):
        writes.append(('confirm:' if kw.get('hlct') == 1 else 'add:') + key)
        if len(writes) == 1:
            entered.set()
            assert release.wait(20)
        if len(writes) <= 2:
            return dict(code=-2, message='与 您的《原课》上课时间有冲突')
        return dict(code=-1 if len(writes) == 4 else 0, message='已满')

    client.add_course.side_effect = add
    client.cancel_course.side_effect = lambda key,*a,**kw: (writes.append('cancel:'+key),dict(code=0))[1]
    logging.getLogger('werkzeug').setLevel(logging.ERROR)
    with tempfile.TemporaryDirectory() as tmp, patch.multiple(
        storage, DATA_DIR=tmp, DATA_FILE=str(Path(tmp)/'storage.json'),
        TEMPLATE_FILE=str(Path(tmp)/'template.json')
    ), patch.multiple(session_manager, get_client=lambda:client, persist=lambda:None,
                      status=lambda:dict(session_id='s', logged_in=True, has_cookies=True),
                      start_heartbeat=lambda:None), patch('main._resume_browser'), patch(
        'requests.Session.request', side_effect=AssertionError('external request')
    ):
        storage.save_grab_list(saved, expected_revision=0)
        with make_server('127.0.0.1', 0, create_app(), threaded=True) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                interact(f'http://127.0.0.1:{server.server_port}/', writes, dialogs, errors, entered, release)
            finally:
                release.set()
                server.shutdown()
                if tasks.manager.current:
                    tasks.manager.current.stop()
                    tasks.manager.current.worker.join(2)


def interact(url, writes, dialogs, errors, entered, release):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge', headless=True)
        context = browser.new_context()
        page = context.new_page()
        page.set_default_timeout(5000)
        page.context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('dialog', lambda d: (dialogs.append(d.message), d.accept()))
        previews = []
        page.on('request', lambda r: previews.append(r.url) if r.url.endswith('/api/task/preview') else None)
        with page.expect_response('**/api/cookies/check'):
            page.goto(url)
        page.click('#nav-grab')
        hint = page.locator('#page-grab .toggle-hint')
        assert '不执行自动替换' in hint.inner_text() and '-2' not in hint.inner_text()
        assert hint.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
        assert '不保证能恢复名额' in page.locator('#page-grab').inner_text()
        page.locator('.conflict-preview', has_text='等待登录').wait_for()
        assert not previews
        assert page.locator('#grab-tbody input[type=checkbox]').is_disabled()
        with page.expect_response('**/api/task/preview'):
            page.evaluate('refreshSessionStatus()')
        page.locator('.conflict-preview', has_text='原课 · old').wait_for()
        assert page.locator('#grab-tbody input[type=checkbox]').is_enabled()
        page.evaluate('refreshSessionStatus()')
        assert len(previews) == 1
        assert not writes
        page.evaluate('''() => {
            window.messages = [];
            window.Notification = class {
                static async requestPermission() { return 'granted'; }
                constructor(title, options) { messages.push(options.body); }
            };
        }''')
        page.click('#nav-search')
        page.evaluate('doSearch()')
        page.get_by_text("Teacher's 课程", exact=True).click()
        with page.expect_response('**/api/grab_list'):
            page.click('[data-add-index="0"]')
        page.click('#nav-grab')
        page.locator('#grab-tbody tr').last.locator('.conflict-preview', has_text='原课 · old').wait_for()
        assert storage.get_grab_list()[-1]['xqjc'] == target['xqjc']
        assert not writes
        assert page.input_value('#f-req-delay') == '200'
        assert page.input_value('#f-cycle-delay') == '300'
        page.fill('#f-req-delay', '2000')
        page.fill('#f-cycle-delay', '5000')
        page.click('#reset-delays')
        assert page.input_value('#f-req-delay') == '200'
        assert page.input_value('#f-cycle-delay') == '300'
        page.fill('#f-req-delay', '150')
        page.fill('#f-cycle-delay', '450')
        page.locator('#f-skip-conflict + .slider').click()
        page.click('#notify-toggle')
        assert page.locator('#notify-toggle').get_attribute('aria-pressed') == 'true'
        assert page.get_by_role('button', name='上移').first.is_disabled()
        with page.expect_response('**/api/grab_list'):
            page.get_by_role('button', name='上移').last.click()
        assert [r['kcrwdm'] for r in storage.get_grab_list()] == ['new', 'other']
        with page.expect_response('**/api/grab_list'):
            page.get_by_role('button', name='移除').last.click()
        with page.expect_response('**/api/grab_list'):
            page.get_by_label('候选组').fill('  选修  ')
            page.get_by_label('候选组').blur()
        assert storage.get_grab_list()[0]['group'] == '选修'
        page.evaluate('''() => {
            const t = new Date(Date.now()+120000);
            document.querySelector('#start-at').value =
                new Date(t - t.getTimezoneOffset()*60000).toISOString().slice(0,19);
        }''')
        with page.expect_response('**/api/task/start') as started:
            page.click('#btn-grab-start')
        state = started.value.json()
        assert (state['delay'], state['cycle'], state['skip']) == (150, 450, False)
        page.locator('#grab-state', has_text='等待启动').wait_for()
        assert page.locator('#reset-delays').is_disabled()
        page.reload()
        page.locator('#background-state', has_text='等待启动').wait_for()
        page.click('#background-task .btn-outline')
        page.locator('#grab-state', has_text='等待启动').wait_for()
        assert page.locator('#btn-grab-start').is_disabled()
        page.click('#background-stop')
        page.locator('#grab-state', has_text='任务已停止').wait_for()
        assert not writes
        page.click('#clear-start')
        assert page.input_value('#f-req-delay') == '150'
        assert page.input_value('#f-cycle-delay') == '450'
        assert not page.is_checked('#f-skip-conflict')
        page.locator('.conflict-preview', has_text='原课 · old').wait_for()
        page.click('#grab-tbody .slider')
        page.locator('.conflict-preview', has_text='本次允许退选').wait_for()
        page.click('#f-skip-conflict + .slider')
        page.locator('.conflict-preview', has_text='已启用跳过冲突').wait_for()
        page.click('#f-skip-conflict + .slider')
        assert not writes
        page.click('#review-plan')
        dialog = page.get_by_role('dialog')
        dialog.wait_for()
        assert dialog.locator('code').all_text_contents() == ['old', 'new']
        assert '原课' in dialog.inner_text() and '目标课' in dialog.inner_text()
        assert page.locator('#review .btn-outline').evaluate('e => e === document.activeElement')
        page.set_viewport_size({'width': 375, 'height': 620})
        assert dialog.evaluate('e => e.scrollWidth <= e.clientWidth')
        page.keyboard.press('Escape')
        dialog.wait_for(state='hidden')
        assert not writes and page.is_checked('#grab-tbody input[type=checkbox]')
        page.set_viewport_size({'width': 1280, 'height': 800})
        page.click('#nav-selected')
        page.click('#selected-tbody button')
        assert dialog.locator('code').all_text_contents() == ['old']
        page.click('#review .btn-outline')
        assert not writes
        page.click('#nav-grab')
        with page.expect_response('**/api/task/start'):
            page.click('#btn-grab-start')
        assert not dialog.is_visible()
        assert entered.wait(5), errors
        page.close()
        release.set()
        tasks.manager.current.worker.join(3)
        assert tasks.manager.current.state == 'done'
        page = context.new_page()
        page.set_default_timeout(6000)
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(url)
        page.click('#nav-grab')
        page.locator('#progress-list').get_by_text('改选失败，已补回原课').wait_for()
        assert writes == ['add:new','confirm:new','cancel:old','add:new','add:old'], writes
        assert not dialogs, dialogs
        log = page.locator('#status-log')
        assert '抢课启动，目标 1 门' in log.inner_text()
        assert 'code=-2' not in log.inner_text()
        heading = log.locator('summary', has_text=f"第 1 次尝试 [{target['kcmc']}] (冲突中)")
        assert '与 您的《原课》上课时间有冲突' in heading.inner_text()
        assert heading.locator('.info').count() == 1
        heading.click()
        assert 'code=-2 · 冲突课程《原课》' in log.inner_text()
        heading.click()
        assert 'code=-2' not in log.inner_text()
        with page.expect_download() as exported:
            page.click('#export-log')
        text = exported.value.path().read_text(encoding='utf-8-sig')
        assert '已补回原教学班' in text
        assert 'code=-2 · 冲突课程《原课》' in text
        assert '与 您的《原课》上课时间有冲突' in text
        assert 'code=-1 · 服务端提示「已满」' in text
        page.evaluate("for(let i=0; i<505; i++) addLog('info', String(i))")
        assert page.locator('#status-log > div').count() == 500
        assert page.get_by_role('button', name='下移').last.is_disabled()
        other = context.new_page()
        other.set_default_timeout(5000)
        other.goto(url)
        other.wait_for_function('listRevision !== null')
        assert page.evaluate('apiSaveGrabList(grabCourses)')
        assert not other.evaluate('apiSaveGrabList([])')
        other.click('#nav-grab')
        other.locator('#list-warning', has_text='列表版本已变化').wait_for()
        assert storage.get_grab_list()
        other.close()
        page.click('#nav-login')
        page.fill('#cookie-inp', 'dummy')
        saved = storage.grab_list_snapshot()
        page.once('dialog', lambda d: d.dismiss())
        page.click('#btn-clear-login')
        assert page.input_value('#cookie-inp') == 'dummy'
        page.once('dialog', lambda d: d.accept())
        with page.expect_response('**/api/cookies/clear') as cleared:
            page.click('#btn-clear-login')
        assert cleared.value.json()['code'] == 0
        page.wait_for_function("document.getElementById('cookie-inp').value === ''")
        assert storage.grab_list_snapshot() == saved
        assert not errors, errors
        print('PASS: Flask + Edge, scheduled reload, stop, close page, restore, reopen, export')
        browser.close()


if __name__ == '__main__':
    smoke()
