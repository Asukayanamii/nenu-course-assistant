from flask import Blueprint, jsonify, request

from .. import session_manager, storage, tasks
from ..conflicts import preview
from ..pagination import POOLS, pages
from ..course_list import clean_items, valid_items

api = Blueprint('plans', __name__)


# ==================== 抢课列表持久化 ====================

@api.route('/api/grab_list', methods=['GET'])
def get_grab_list():
    items, revision = storage.grab_list_snapshot()
    response = jsonify(code=0, data=clean_items(items), revision=revision)
    response.headers['Cache-Control'] = 'no-store'
    return response


@api.route('/api/grab_list', methods=['POST'])
@tasks.when_idle
def save_grab_list():
    data = request.json or {}
    items = data.get('items') if isinstance(data, dict) else None
    if not valid_items(items):
        return jsonify(code=-1, message='教学班编号缺失，未保存'), 400
    cleaned = clean_items(items)
    revision = storage.save_grab_list(cleaned, expected_revision=data.get('revision'))
    if revision is None:
        return jsonify(code=-409, message='列表版本已变化，请刷新页面后重新编辑'), 409
    return jsonify(code=0, revision=revision, message=f'已保存 {len(cleaned)} 门课程')


@api.post('/api/task/preview')
def task_preview():
    data = request.get_json(silent=True)
    items = data.get('items') if isinstance(data, dict) else None
    if not items or not valid_items(items):
        return jsonify(code=-1, message='教学班编号缺失')
    client = session_manager.get_client()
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
        if not isinstance(payload, dict) or not valid_items(payload.get('items')):
            raise ValueError('任务格式错误')
        payload['items'] = clean_items(payload['items'])
        return jsonify(tasks.manager.start(payload, session_manager.get_client()))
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
