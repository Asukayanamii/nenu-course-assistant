"""Flask 路由 — API 代理 + 持久化"""
import time
from flask import send_from_directory, current_app, Blueprint, render_template, request, jsonify

from .client import CourseClient, BASE_URL
from .conflicts import preview
from . import storage
from . import session_manager, tasks
from .pagination import pages, POOLS

api = Blueprint('api', __name__)


@api.route('/license')
def license_text():
    return send_from_directory(current_app.config['LICENSE_DIR'], 'LICENSE',
                               mimetype='text/plain')


def _make_client():
    """获取共享会话客户端（Cookie 与自动续期状态全局一致）"""
    return session_manager.get_client()


# ==================== 页面 ====================

@api.route('/')
def index():
    return render_template('index.html')


# ==================== Cookie ====================

def _diagnose_failure(cookie_dict, result):
    """验证失败时给出可执行的排查提示"""
    msg = result.get('message') or '验证失败'
    if any(name in cookie_dict for name in storage.AUTH_SIDE_MARKERS):
        return (f'{msg}（这批 Cookie 来自统一身份认证，不含选课系统的会话：'
                f'请先在 bkjx.nenu.edu.cn 登录，再打开选课页面 xsxk.html?xklxdm=08 '
                f'复制该页面的 Cookie，或使用内置浏览器登录）')
    return (f'{msg}（Cookie 可能已过期：请打开选课页面 xsxk.html?xklxdm=08 '
            f'重新复制，或使用内置浏览器登录）')


@api.route('/api/cookies/set', methods=['POST'])
def set_cookies():
    data = request.json or {}
    raw = data.get('cookies', '').strip()
    if not raw:
        return jsonify({'code': -1, 'message': 'Cookie 不能为空'})

    # 解析 cookie 字符串 → dict
    cookie_dict = {}
    for item in raw.split(';'):
        item = item.strip()
        if '=' in item:
            k, v = item.split('=', 1)
            k, v = k.strip(), v.strip()
            if k:
                cookie_dict[k] = v

    if not cookie_dict:
        return jsonify({'code': -1, 'message': '未解析到有效的 Cookie'})

    # 获取选课类型代码
    xklxdm = data.get('xklxdm', '') or storage.get_xklxdm() or '08'

    client = CourseClient(cookies_dict=cookie_dict, xklxdm=xklxdm)
    result = client.load_config()

    if result.get('code', -1) >= 0:
        storage.save_cookie_jar(client.export_cookie_jar())
        storage.save_config(result.get('data', {}))
        storage.save_xklxdm(xklxdm)
        session_manager.adopt(client, mode=session_manager.MODE_MANUAL)
        tgt = client.has_ticket()
        msg = ('验证通过（已开启自动续期）' if tgt
               else '验证通过（纯粘贴模式：将尽力保活，失效后需重新粘贴）')
        return jsonify({'code': 0, 'message': msg, 'data': result['data'], 'tgt_present': tgt,
                        'session_id': client.session_id})
    else:
        return jsonify({'code': -1, 'message': _diagnose_failure(cookie_dict, result)})


@api.route('/api/cookies/check')
def check_login():
    client = _make_client()
    if not client:
        return jsonify({'code': -1, 'logged_in': False, 'message': '未登录',
                        'session': session_manager.status()})
    ok = client.check_login()
    cfg = storage.get_config()
    if ok:
        session_manager.note_success(client)
        session_manager.persist()
    else:
        session_manager.note_failure(client)
    return jsonify({'code': 0 if ok else -1, 'logged_in': ok, 'config': cfg,
                    'session': session_manager.status()})


@api.route('/api/cookies/clear', methods=['POST'])
def clear_cookies():
    storage.save_cookie_jar([])
    storage.save_config({})
    session_manager.invalidate()
    return jsonify({'code': 0, 'message': '已清除'})


# ==================== 会话自动续期 ====================

@api.route('/api/session/status')
def session_status():
    return jsonify({'code': 0, **session_manager.status()})


@api.route('/api/session/renew', methods=['POST'])
def session_renew():
    ok = session_manager.renew()
    st = session_manager.status()
    return jsonify({'code': 0 if ok else -1,
                    'message': '续期成功' if ok else (st.get('last_error') or '续期失败'),
                    **st})


# ==================== 内置浏览器 ====================

@api.route('/api/browser/status')
def browser_status():
    return jsonify({'code': 0, **session_manager.status()})


@api.route('/api/browser/open', methods=['POST'])
def browser_open():
    """打开可见的登录窗口（首次需在此登录，之后由浏览器自动维持登录态）"""
    ok, msg = session_manager.open_browser_login()
    return jsonify({'code': 0 if ok else -1,
                    'message': msg or ('已打开登录窗口，请完成登录' if ok else '打开失败'),
                    **session_manager.status()})


@api.route('/api/browser/close', methods=['POST'])
def browser_close():
    session_manager.close_browser()
    return jsonify({'code': 0, 'message': '已关闭内置浏览器', **session_manager.status()})


@api.route('/api/browser/refresh', methods=['POST'])
def browser_refresh():
    """让浏览器重新走一遍免密登录，换出新会话"""
    ok, msg = session_manager.browser_refresh()
    return jsonify({'code': 0 if ok else -1, 'message': msg, **session_manager.status()})


@api.route('/api/browser/settings', methods=['POST'])
def browser_settings():
    """登录成功后是否自动关闭浏览器窗口（省资源）"""
    data = request.json or {}
    if 'auto_close_browser' in data:
        storage.save_settings({'auto_close_browser': bool(data['auto_close_browser'])})
    return jsonify({'code': 0, **session_manager.status()})


# ==================== 配置与下拉 ====================

@api.route('/api/combo/<guid>')
def get_combo(guid):
    client = _make_client()
    if not client:
        return jsonify({'code': -1, 'message': '未登录'})
    return jsonify({'code': 0, 'data': client.load_combo(guid)})


@api.route('/api/wallet')
def get_wallet():
    client = _make_client()
    if not client:
        return jsonify({'code': -1, 'message': '未登录'})
    return jsonify(client.get_xfqb())


@api.route('/api/config')
def get_config():
    client = _make_client()
    if not client:
        return jsonify({'code': -1, 'message': '未登录'})
    result = client.load_config()
    if result.get('code', -1) >= 0:
        storage.save_config(result['data'])
    return jsonify(result)


# ==================== 课程查询 ====================

def _pages(client, *args):
    result = pages(client, *args)
    if result['code'] == -401:
        session_manager.note_failure(client)
    return jsonify(result)


@api.route('/api/courses/query', methods=['POST'])
def query_courses():
    client = _make_client()
    if not client:
        return jsonify({'code': -401, 'message': '未登录', 'rows': []})

    data = request.json or {}
    pools = data.get('pools', [])
    if not pools:
        pools = [storage.get_xklxdm()]

    params = {}
    for key in ['xqdm', 'kkyxdm', 'nd', 'zydm', 'kcdldm', 'xq', 'jc', 'kcxx', 'kcfl', 'hasme']:
        val = data.get(key)
        if val or val == 0:
            params[key] = val

    return _pages(client, pools, lambda **kw: client.query_hzkc(params=params, **kw),
                  60, 'kcbh')


@api.route('/api/courses/query_detail', methods=['POST'])
@api.route('/api/courses/available', methods=['POST'])
def get_available():
    client = _make_client()
    if not client:
        return jsonify({'code': -401, 'message': '未登录', 'rows': []})

    data = request.json or {}
    kcptdm = data.get('kcptdm', '')
    xklxdm = data.get('xklxdm') or storage.get_xklxdm()
    extra = {}
    for key in ['xqdm', 'hasme']:
        val = data.get(key)
        if val is not None:
            extra[key] = val

    return _pages(client, [xklxdm],
                  lambda **kw: client.query_kxkc(kcptdm=kcptdm, extra_params=extra, **kw), 50)


@api.route('/api/courses/selected')
def get_selected():
    client = _make_client()
    if not client:
        return jsonify({'code': -401, 'message': '未登录', 'rows': []})

    return _pages(client, POOLS, client.query_yxkc, 50, 'kcrwdm')


# ==================== 选课 / 退选 ====================

@api.route('/api/courses/add', methods=['POST'])
@tasks.when_idle
def add_course():
    data = request.json or {}
    xklxdm = data.get('xklxdm') or storage.get_xklxdm()
    client = _make_client()
    if not client:
        return jsonify({'code': -401, 'message': '未登录'})

    kcrwdm = data.get('kcrwdm', '')
    kcmc = data.get('kcmc', '')
    qz = data.get('qz', -1)

    if not kcrwdm:
        return jsonify({'code': -1, 'message': '缺少课程任务码'})

    if data.get('session_id') and data['session_id'] != client.session_id:
        return jsonify(code=-409, message='登录会话已更换，原任务授权已失效')
    result = client.add_course(kcrwdm, kcmc, qz, hlct=int(data.get('confirm') is True),
                               xklxdm=xklxdm)
    if result.get('code') == -401:
        session_manager.note_failure(client)
    return jsonify(result)


@api.route('/api/courses/cancel', methods=['POST'])
@tasks.when_idle
def cancel_course():
    data = request.json or {}
    xklxdm = data.get('xklxdm') or storage.get_xklxdm()
    client = _make_client()
    if not client:
        return jsonify({'code': -401, 'message': '未登录'})

    if not data.get('kcrwdm'):
        return jsonify(code=-1, message='缺少课程任务码')
    if not data.get('session_id') or data['session_id'] != client.session_id:
        return jsonify(code=-409, message='登录会话已更换，原任务授权已失效')
    result = client.cancel_course(
        data.get('kcrwdm', ''),
        data.get('jxbdm', ''),
        data.get('kcmc', ''),
        xklxdm=xklxdm,
    )
    if result.get('code') == -401:
        session_manager.note_failure(client)
    return jsonify(result)


# ==================== 抢课列表持久化 ====================

@api.route('/api/grab_list', methods=['GET'])
def get_grab_list():
    return jsonify({'code': 0, 'data': tasks.clean_items(storage.get_grab_list())})


@api.route('/api/grab_list', methods=['POST'])
@tasks.when_idle
def save_grab_list():
    data = request.json or {}
    items = data.get('items') if isinstance(data, dict) else None
    if not isinstance(items, list) or not all(isinstance(c, dict) for c in items):
        return jsonify(code=-1, message='课程列表格式错误，未保存'), 400
    cleaned = tasks.clean_items(items)
    storage.save_grab_list(cleaned)
    return jsonify({'code': 0, 'message': f'已保存 {len(cleaned)} 门课程'})


@api.post('/api/task/preview')
def task_preview():
    data = request.get_json(silent=True)
    items = data.get('items') if isinstance(data, dict) else None
    if not isinstance(items, list) or not items or not all(
            isinstance(c, dict) and isinstance(c.get('kcrwdm'), str) and c['kcrwdm'] for c in items):
        return jsonify(code=-1, message='教学班编号缺失')
    client = _make_client()
    if not client:
        return jsonify(code=-401, message='请先登录')
    result = pages(client, POOLS, client.query_yxkc, 50, 'kcrwdm')
    if result['code'] != 0:
        if result['code'] == -401:
            session_manager.note_failure(client)
        return jsonify(code=result['code'], message='已选课程查询不完整')
    return jsonify(code=0, session_id=result['session_id'],
                   previews={c['kcrwdm']: preview(c, result['rows']) for c in items})


@api.get('/api/task')
def task_status():
    response = jsonify(tasks.manager.snapshot(request.args.get('since')))
    response.headers['Cache-Control'] = 'no-store'
    return response


@api.post('/api/task/start')
def task_start():
    try:
        payload = request.json
        if not isinstance(payload, dict) or not isinstance(payload.get('items'), list) or not all(
                isinstance(item, dict) for item in payload['items']):
            raise ValueError('任务格式错误')
        payload['items'] = tasks.clean_items(payload['items'])
        return jsonify(tasks.manager.start(payload, _make_client()))
    except ValueError as exc:
        return jsonify(code=-1, message=str(exc)), 400
    except tasks.Busy as exc:
        return jsonify(code=-409, message=str(exc)), 409


@api.post('/api/task/stop')
def task_stop():
    try:
        return jsonify(tasks.manager.stop((request.json or {}).get('id')))
    except tasks.Busy as exc:
        return jsonify(code=-409, message=str(exc)), 409
