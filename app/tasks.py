"""单进程任务执行器。只在内存中保存一次授权，启动程序时不重放任务。"""
import logging
import re
import threading
import time
import uuid
from collections import deque
from copy import deepcopy
from dataclasses import dataclass
from functools import wraps

from . import session_manager, storage
from .pagination import pages, POOLS
from .conflicts import preview
from .course_list import clean_items
from .diagnostics import ClientFailure, brief, describe

ACTIVE = {'waiting', 'running', 'paused', 'stopping'}
RATE_LIMIT = re.compile(r'限流|过于?频繁|请求过多|访问频率过高|too many requests', re.I)
CONFLICT = re.compile(r'与\s*您的《([^》]+)》上课时间有冲突')


@dataclass(frozen=True)
class Retry:
    reason: str
    summary: str = ''


@dataclass(frozen=True)
class Skipped:
    status: str
    detail: str
    summary: str


class Busy(Exception):
    pass


class Halt(Exception):
    """只使用可以安全显示给用户的消息。"""


class QueryOffline(Exception):
    """放弃本次读取的快照，恢复后重新核对。"""


def reconnect_reads(fn):
    """仅包裹只读流程，禁止自动重放退选或改选。"""
    @wraps(fn)
    def read(self, *args, **kwargs):
        failures = 0
        while True:
            self.checkpoint()
            try:
                result = fn(self, *args, **kwargs)
            except QueryOffline as exc:
                failures += 1
                delay = (1, 2, 4, 5)[min(failures - 1, 3)]
                if failures <= 4 or failures % 12 == 0:
                    self.log(f'查询失败 · {exc} · 第 {failures} 次，{delay} 秒后重试',
                             'warn', f'网络异常，{delay} 秒后自动重连')
                self.wait(delay)
                continue
            if failures:
                self.log('网络已恢复，已重新核对，继续任务')
            return result
    return read


def label(course):
    return ' · '.join(str(course[k]) for k in ('kcmc', 'jxbmc', 'teaxms', 'kcrwdm')
                      if course.get(k))


def checked(result):
    code = result.get('code') if isinstance(result, dict) else None
    if type(code) is not int or code in (-502, -503, -409):
        raise Halt('结果不明，请核对官方系统')
    if code in (-429, 429) or (code < 0 and RATE_LIMIT.search(str(result.get('message') or result.get('msg') or ''))):
        raise Halt('服务限流，请停止操作')
    return code


class Task:
    def __init__(self, payload, client):
        if not isinstance(payload, dict) or not client:
            raise ValueError('请先登录')
        self.client = client
        self.courses = clean_items(storage.get_grab_list())
        if not self.courses or self.courses != payload.get('items'):
            raise ValueError('列表尚未保存或其他页面已修改，请刷新后重新核对')
        ids = [c.get('kcrwdm') for c in self.courses]
        if not all(isinstance(k, str) and k for k in ids) or len(set(ids)) != len(ids):
            raise ValueError('教学班编号缺失或重复')
        self.pairs = {} if payload.get('skip', True) is not False else deepcopy(payload.get('pairs', {}))
        if not isinstance(self.pairs, dict):
            raise ValueError('配对格式错误')
        used = set(ids)
        for key, old in self.pairs.items():
            if (key not in ids or not isinstance(old, dict) or
                    old.get('session_id') != client.session_id or
                    not isinstance(old.get('kcrwdm'), str) or not old['kcrwdm'] or
                    old['kcrwdm'] in used or old.get('_xklxdm') not in POOLS):
                raise ValueError('配对重复、会话变化或授权无效，请重新核对')
            used.add(old['kcrwdm'])
        requested = payload.get('requested', [])
        if not isinstance(requested, list) or any(key not in ids for key in requested):
            raise ValueError('替换目标无效')
        self.excluded = set(requested).difference(self.pairs)
        self.skip = payload.get('skip', True) is not False
        self.start_at = payload.get('startAt', 0)
        now = time.time() * 1000
        if type(self.start_at) is not int or (self.start_at and not now < self.start_at <= now + 86400000):
            raise ValueError('请设置未来 24 小时内的时间')
        self.delay = self._delay(payload.get('delay', 200), 10000)
        # v2.2.0 的轮次间隔为 parseInt(value) || 300，选课间隔则允许 0。
        self.cycle = self._delay(payload.get('cycle', 300), 30000) or 0.3
        self.id = uuid.uuid4().hex
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.logs = deque(maxlen=500)
        self.progress = {k: '待处理' for k in ids}
        self.state = 'waiting' if self.start_at else 'running'
        self.revision = 0
        self.success = 0
        self.round = 0
        self.auth_failures = 0
        self.worker = threading.Thread(target=self.run, daemon=True, name='course-task')

    @staticmethod
    def _delay(ms, high):
        if type(ms) is not int or not 0 <= ms <= high:
            raise ValueError(f'间隔须为 0 至 {high} 之间的整数毫秒')
        return ms / 1000

    def active(self):
        with self.lock:
            return self.state in ACTIVE

    def snapshot(self, since=None):
        with self.lock:
            version = f'{self.id}:{self.revision}'
            if since == version:
                return dict(code=0, unchanged=True)
            return dict(code=0, id=self.id, version=version, state=self.state,
                        active=self.state in ACTIVE, startAt=self.start_at,
                        excluded=sorted(self.excluded),
                        replacements={key: {k: old.get(k) for k in ('kcmc', 'kcrwdm', 'jxbmc', 'teaxms')}
                                      for key, old in self.pairs.items()},
                        items=deepcopy(self.courses), progress=self.progress.copy(),
                        logs=list(self.logs), success=self.success, round=self.round,
                        skip=self.skip, delay=round(self.delay*1000), cycle=round(self.cycle*1000))

    def log(self, text, level='info', summary=None):
        with self.lock:
            self.revision += 1
            self.logs.append(dict(n=self.revision, time=time.strftime('%H:%M:%S'),
                                  text=text, level=level, summary=summary))

    def mark(self, c, message):
        with self.lock:
            self.progress[c['kcrwdm']] = message
            self.revision += 1

    def stop(self):
        with self.lock:
            if self.state in ACTIVE and not self.cancel.is_set():
                self.cancel.set()
                self.state = 'stopping'
                self.log('正在停止。已提交的请求无法撤回，请核对结果', summary='正在停止...')

    def checkpoint(self):
        if self.cancel.is_set():
            raise Halt('已停止，不再提交新操作')
        if session_manager.get_client() is not self.client:
            raise Halt('登录会话变化，请重新确认任务')

    def wait(self, seconds):
        self.cancel.wait(max(0, seconds))
        self.checkpoint()

    def query(self, pools, fn):
        def fetch(**params):
            response = fn(**params)
            code = response.get('code', 0) if isinstance(response, dict) else None
            if isinstance(response, ClientFailure) and code == -503:
                raise QueryOffline(describe(response))
            if not isinstance(code, int) or code < 0:
                self.log('查询失败 · ' + describe(response), 'warn', '查询失败，点击查看详情')
            return response

        result = pages(self.client, pools, fetch, 50, 'kcrwdm', self.checkpoint)
        self.checkpoint()
        if checked(result) != 0 or result.get('partial'):
            raise Halt('查询不完整，任务停止，请检查登录和已选课程')
        return result['rows']

    @reconnect_reads
    def selected(self):
        return self.query(POOLS, self.client.query_yxkc)

    def write_result(self, result, c, action, *, can_confirm=False):
        if isinstance(result, ClientFailure) and result.get('code') == -503:
            self.log(f'{action} · {label(c)} · {describe(result)}，正在核对已选列表', 'warn')
            ids = {row['kcrwdm'] for row in self.selected()}
            if action != '退课' and c['kcrwdm'] in ids:
                self.log(f'已核对选入 · {label(c)}', 'ok')
                return 0
            if action == '选课':
                self.log('已选列表未找到目标班，按正常间隔进入下一轮', 'warn')
                return -503
        try:
            code = checked(result)
        except Halt:
            self.log(f'{action} · {label(c)} · {describe(result)}', 'fail',
                     f"{action}异常 [{c['kcmc']}]，请核对结果")
            raise
        if can_confirm and code == -2:
            return code
        if code < 0 and (action != '选课' or code == -401):
            self.log(f'{action} · {label(c)} · {describe(result)}', 'warn',
                     f"{action}失败 [{c['kcmc']}]: {brief(result)}")
        return code

    def add(self, c, action='选课'):
        pool = c.get('_xklxdm') or c.get('xklxdm') or None
        self.checkpoint()
        result = self.client.add_course(c['kcrwdm'], c['kcmc'], xklxdm=pool)
        # v2.2.0 的确认只适用于选入目标班，补回原班始终只请求一次。
        can_confirm = action in ('选课', '改选')
        code = self.write_result(result, c, action, can_confirm=can_confirm)
        if can_confirm and code == -2:
            self.log(f'{action} · {label(c)} · {describe(result)}', 'info',
                     f"二次确认 [{c['kcmc']}]")
            self.checkpoint()
            result = self.client.add_course(c['kcrwdm'], c['kcmc'], hlct=1, xklxdm=pool)
            code = self.write_result(result, c, action)
        return code, result

    @reconnect_reads
    def replacement_check(self, c, old):
        selected = self.query(POOLS, self.client.query_yxkc)
        if any(r.get('kcrwdm') == c['kcrwdm'] for r in selected):
            return '已选上'
        matches = [r for r in selected if r.get('kcrwdm') == old['kcrwdm']]
        if len(matches) != 1 or any(matches[0].get(k) != old.get(k)
                                    for k in ('kcmc', '_xklxdm', 'jxbdm')):
            return Retry('原课不唯一或已变化，未退课')
        current = matches[0]
        rows = self.query([c.get('xklxdm') or self.client.xklxdm],
                          lambda **kw: self.client.query_kxkc(kcptdm=c['kcptdm'], **kw))
        targets = [r for r in rows if r.get('kcrwdm') == c['kcrwdm']]
        if len(targets) != 1 or targets[0].get('kcmc') != c.get('kcmc'):
            return Retry('目标教学班已变化，未退课')
        check = preview({**targets[0], 'kcptdm': c['kcptdm']}, selected)
        if check['status'] != 'matched' or check['matches'][0]['kcrwdm'] != old['kcrwdm']:
            return Retry('课表冲突无法唯一对应已确认编号，未退课')
        count, capacity = (str(targets[0].get(k)) for k in ('jxbrs', 'pkrs'))
        if not count.isdecimal() or not capacity.isdecimal() or int(count) >= int(capacity):
            return Retry('目标课暂无余量')
        return current

    def replace(self, c, message):
        old = self.pairs.get(c['kcrwdm'])
        if not old or CONFLICT.findall(message) != [old.get('kcmc')] or not c.get('kcptdm'):
            return Retry('未能匹配授权原课，未退课')
        current = self.replacement_check(c, old)
        if not isinstance(current, dict):
            return current
        self.log('尝试退选 ' + label(current), 'warn', f"尝试退选 [{current['kcmc']}]")
        self.checkpoint()
        result = self.client.cancel_course(current['kcrwdm'], current.get('jxbdm', ''),
                                           current['kcmc'], xklxdm=current['_xklxdm'])
        if self.write_result(result, current, '退课') < 0:
            return '退课失败，未改选'
        self.mark(c, '原课已退，请核对结果')
        self.log('已退选 ' + label(current) + '，尝试改选 ' + label(c), 'warn',
                 f"已退选 [{current['kcmc']}]，尝试改选 [{c['kcmc']}]")
        try:
            code, _ = self.add(c, '改选')
            if code >= 0:
                return '已选上'
            if code == -401:
                raise Halt('改选时登录失效')
            self.checkpoint()
            self.log('改选失败，核对已选列表后尝试补回原课', 'warn')
            ids = {r.get('kcrwdm') for r in self.selected()}
            if c['kcrwdm'] in ids:
                return '已选上'
            if current['kcrwdm'] in ids:
                return '原课仍在'
            if self.add(current, '补选')[0] < 0:
                raise Halt('补选失败')
            self.log('已补回原教学班 ' + label(current), 'ok', f"已补回原课 [{current['kcmc']}]")
            return '改选失败，已补回原课'
        except Exception:
            self.log('退课后未确认恢复，请立即核对 ' + label(current), 'fail',
                     f"退课后未确认恢复，请立即核对 [{current['kcmc']}]")
            raise

    def enroll(self, c):
        while True:
            code, result = self.add(c)
            if code != -401:
                self.auth_failures = 0
                if code == -503:
                    return Retry('网络异常后核对未选上')
                if code >= 0:
                    return '已选上'
                self.checkpoint()
                break
            self.checkpoint()
            self.auth_failures += 1
            if self.auth_failures > 2:
                raise Halt('重复登录失败，任务停止')
            session_manager.note_failure(self.client)
            with self.lock:
                self.checkpoint()
                self.state = 'paused'
                self.log('认证未通过，等待当前会话恢复', 'warn')
            if not session_manager.renew():
                while True:
                    self.wait(2)
                    if session_manager.status()['logged_in']:
                        break
            self.wait(self.delay)
            with self.lock:
                self.checkpoint()
                self.state = 'running'
                self.log('原会话恢复，继续未完成任务')
        msg = str(result.get('message') or result.get('msg') or '')
        detail = describe(result)
        time_conflict = '上课时间有冲突' in msg
        attempt = f"第 {self.round} 次尝试 [{c['kcmc']}]"
        if time_conflict:
            attempt += ' (冲突中)'
        summary = f'{attempt}: {brief(result)}'
        if code == -2 or time_conflict:
            if self.skip:
                status = '已跳过冲突' if time_conflict else '按跳过设置处理（-2）'
                return Skipped(status, detail, f"跳过 [{c['kcmc']}]: {brief(result)}")
            if time_conflict and c['kcrwdm'] in self.pairs:
                self.log(f'选课 · {label(c)} · {detail}', 'info', summary)
                return self.replace(c, msg)
            if time_conflict:
                detail += ' · 未授权替换，不退课'
        return Retry(detail, summary)

    def execute(self):
        self.checkpoint()
        if self.start_at:
            self.log('等待启动 · ' + time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.start_at/1000)))
            while (delta := self.start_at/1000 - time.time()) > 0:
                self.wait(min(30, delta))
            if delta < -60:
                raise Halt('错过启动时间，未提交')
        queue = list(self.courses)
        groups = set()
        if any(c.get('group') for c in queue):
            ids = {r.get('kcrwdm') for r in self.selected()}
            groups = {c['group'] for c in queue if c.get('group') and c['kcrwdm'] in ids}
        if self.start_at and time.time() - self.start_at/1000 > 60:
            raise Halt('错过启动时间，未提交')
        with self.lock:
            self.checkpoint()
            self.state = 'running'
            policy = '跳过冲突' if self.skip else '冲突重试，仅替换已确认的教学班'
            self.log(f'后台任务启动，共 {len(queue)} 个教学班 · 选课间隔 {round(self.delay*1000)} ms'
                     f' · 轮次间隔 {round(self.cycle*1000)} ms · {policy}',
                     summary=f'抢课启动，目标 {len(queue)} 门')
            for c in queue:
                if c['kcrwdm'] in self.excluded:
                    reason = '已开启跳过冲突' if self.skip else '未能核对唯一且已授权的原班'
                    self.log(f'{label(c)} · {reason}，本次只选不退', 'warn')
        number = 0
        while queue:
            number += 1
            retry = []
            submitted = False
            for c in queue:
                self.checkpoint()
                if c.get('group') in groups:
                    self.mark(c, '同组已选')
                    continue
                if submitted and self.delay:
                    self.wait(self.delay)
                submitted = True
                with self.lock:
                    self.round = number
                    self.mark(c, f'第 {number} 轮')
                result = self.enroll(c)
                if isinstance(result, Retry):
                    retry.append(c)
                    self.mark(c, '等待下一轮')
                    summary = result.summary or f"第 {number} 次尝试 [{c['kcmc']}]: {result.reason}"
                    self.log(f'{label(c)} · {result.reason}，等待下一轮', 'info', summary)
                    continue
                if isinstance(result, Skipped):
                    self.mark(c, result.status)
                    self.log(f'{label(c)} · {result.detail} · {result.status}', 'fail', result.summary)
                    continue
                self.mark(c, result)
                if result == '已选上':
                    with self.lock:
                        self.success += 1
                        self.log('选课成功 · ' + label(c), 'ok', '选课成功: ' + c['kcmc'])
                    if c.get('group'):
                        groups.add(c['group'])
                else:
                    self.log(label(c) + ' · ' + result, 'warn', f"[{c['kcmc']}] {result}")
            queue = []
            for c in retry:
                if c.get('group') in groups:
                    self.mark(c, '同组已选')
                else:
                    queue.append(c)
            if queue:
                # 旧版在最后一门提交后也等待选课间隔，再等待轮次间隔。
                if self.delay:
                    self.wait(self.delay)
                self.wait(self.cycle)
        return '任务结束'

    def run(self):
        state, reason = 'failed', '任务异常，请核对官方系统'
        try:
            reason = self.execute()
            state = 'done'
        except Halt as exc:
            reason = str(exc)
        except Exception:
            logging.exception('后台任务异常')
        finally:
            with self.lock:
                self.pairs.clear()
                self.client = None
                if self.cancel.is_set():
                    state, reason = 'stopped', '任务已停止'
                self.state = state
                for key, text in self.progress.items():
                    if text.startswith('第 ') or text in ('待处理', '等待下一轮'):
                        self.progress[key] = '未完成，请核对'
                if state == 'stopped':
                    self.log(f'已停止，成功 {self.success}/{len(self.courses)}门')
                elif state == 'done':
                    skipped = sum(v == '已跳过冲突' for v in self.progress.values())
                    text = f'全部完成！成功 {self.success}门'
                    if skipped:
                        text += f'，因时间冲突跳过 {skipped}门'
                    self.log(text, 'ok')
                else:
                    self.log(f'{reason}，成功 {self.success} 门', 'fail')


class TaskManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.current = None
        self.manual = False

    def snapshot(self, since=None):
        with self.lock:
            if self.current:
                return self.current.snapshot(since)
            return dict(code=0, state='idle', active=False, id=None)

    def ensure_idle(self):
        if self.manual or (self.current and self.current.active()):
            raise Busy('已有操作进行中，请先停止或等待结束')

    def start(self, payload, client):
        with self.lock:
            self.ensure_idle()
            if payload.get('previous') != (self.current.id if self.current else None):
                raise Busy('其他页面已启动过任务，请核对最新结果')
            task = Task(payload, client)
            task.worker.start()
            self.current = task
            return task.snapshot()

    def stop(self, task_id):
        with self.lock:
            if not self.current or self.current.id != task_id:
                raise Busy('任务已变化，请刷新状态')
            self.current.stop()
            return self.current.snapshot()


manager = TaskManager()


def when_idle(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        with manager.lock:
            try:
                manager.ensure_idle()
            except Busy as exc:
                return {'code': -409, 'message': str(exc)}, 409
            manager.manual = True
        try:
            return fn(*args, **kwargs)
        finally:
            with manager.lock:
                manager.manual = False
    return wrapper
