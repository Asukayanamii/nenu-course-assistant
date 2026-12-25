from flask import Blueprint, jsonify, request

from .. import session_manager, storage, tasks
from ..pagination import POOLS, pages

api = Blueprint('courses', __name__)


# ==================== 配置与下拉 ====================

@api.route('/api/combo/<guid>')
def get_combo(guid):
    client = session_manager.get_client()
    if not client:
        return jsonify({'code': -1, 'message': '未登录'})
    return jsonify({'code': 0, 'data': client.load_combo(guid)})


@api.route('/api/wallet')
def get_wallet():
    client = session_manager.get_client()
    if not client:
        return jsonify({'code': -1, 'message': '未登录'})
    return jsonify(client.get_xfqb())


@api.route('/api/config')
def get_config():
    client = session_manager.get_client()
    if not client:
        return jsonify({'code': -1, 'message': '未登录'})
    result = client.load_config()
    if result.get('code', -1) >= 0:
        session_manager.save_current_config(client, result.get('data') or {})
    return jsonify(result)


# ==================== 课程查询 ====================

def _pages(client, *args):
    result = pages(client, *args)
    if result['code'] == -401:
        session_manager.note_failure(client)
    return jsonify(result)


@api.route('/api/courses/query', methods=['POST'])
def query_courses():
    client = session_manager.get_client()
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
    client = session_manager.get_client()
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
    client = session_manager.get_client()
    if not client:
        return jsonify({'code': -401, 'message': '未登录', 'rows': []})

    return _pages(client, POOLS, client.query_yxkc, 50, 'kcrwdm')


# ==================== 选课 / 退选 ====================

@api.route('/api/courses/add', methods=['POST'])
@tasks.when_idle
def add_course():
    data = request.json or {}
    xklxdm = data.get('xklxdm') or storage.get_xklxdm()
    client = session_manager.get_client()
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
    client = session_manager.get_client()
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
