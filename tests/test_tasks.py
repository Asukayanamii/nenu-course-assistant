import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

from flask import Flask

from app import tasks, web

OLD = dict(xqjc='星期二05,06节', kcmc='原课', kcrwdm='old', jxbdm='class', _xklxdm='02', session_id='s')
NEW = dict(xqjc='星期二05,06节', kcmc='目标', kcrwdm='new', xklxdm='08', kcptdm='p', jxbrs=1, pkrs=2)
CONFLICT = dict(code=-1, message='与 您的《原课》上课时间有冲突')
OK = dict(code=0)
OFFLINE = tasks.ClientFailure(-503, '网络异常', cause='请求超时')


class Tasks(unittest.TestCase):
    def setUp(self):
        self.client = Mock(session_id='s')
        self.client.cancel_course.return_value = OK
        self.client.add_course.return_value = OK
        self.client.query_kxkc.return_value = dict(rows=[NEW])
        self.client.query_yxkc.return_value = dict(rows=[])
        self.items = [NEW]
        self.manager = tasks.TaskManager()
        for p in [patch.object(tasks.storage, 'get_grab_list', side_effect=lambda: self.items),
                  patch.object(tasks.session_manager, 'get_client', return_value=self.client),
                  patch.object(tasks, 'manager', self.manager)]:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.cleanup_worker)
        self.app = Flask(__name__)
        self.app.register_blueprint(web.api)

    def cleanup_worker(self):
        if self.manager.current:
            self.manager.current.stop()
            self.manager.current.worker.join(2)
            self.assertFalse(self.manager.current.worker.is_alive())

    def task(self, **options):
        data = dict(items=tasks.clean_items(self.items), pairs={'new':OLD}, skip=False)
        data.update(options)
        return tasks.Task(data, self.client)

    def run_now(self, **options):
        t = self.task(**options)
        t.wait = lambda seconds: t.checkpoint()
        t.run()
        return t.snapshot()

    def replacement(self, later=None):
        self.client.add_course.side_effect = [CONFLICT, dict(code=-1), OK]
        selected = iter([[OLD], later or []])
        self.client.query_yxkc.side_effect = lambda xklxdm, **kw: dict(
            rows=next(selected) if xklxdm == '02' else [])

    def test_long_outage_rechecks_before_resuming(self):
        task = self.task()
        task.wait = Mock()
        self.client.add_course.side_effect = [OFFLINE, OK]
        self.client.query_yxkc.side_effect = [OFFLINE] * 15 + [dict(rows=[])] * 4
        task.run()
        self.assertEqual((task.success, task.round), (1, 2))
        self.assertEqual([call.args[0] for call in task.wait.call_args_list],
                         [1, 2, 4] + [5] * 12 + [task.delay, task.cycle])
        self.assertTrue(any('网络已恢复' in log['text'] for log in task.logs))

    def test_lost_confirmation_found_in_schedule(self):
        self.client.add_course.side_effect = [dict(code=-2), OFFLINE]
        self.client.query_yxkc.return_value = dict(rows=[NEW])
        self.assertEqual(self.run_now()['success'], 1)
        self.assertEqual(self.client.add_course.call_count, 2)

    def test_recheck_original_after_capacity_outage(self):
        self.client.add_course.return_value = CONFLICT
        self.client.query_yxkc.side_effect = [dict(rows=[OLD])] * 4 + [dict(rows=[NEW])] * 4
        self.client.query_kxkc.return_value = OFFLINE
        self.assertEqual(self.run_now()['success'], 1)
        self.client.cancel_course.assert_not_called()
        self.client.add_course.assert_called_once()

    def test_reconnect_can_stop(self):
        task = self.task()
        self.client.add_course.return_value = OFFLINE
        self.client.query_yxkc.return_value = OFFLINE
        task.wait = lambda seconds: task.stop()
        task.run()
        self.assertEqual(task.state, 'stopped')
        self.client.query_yxkc.assert_called_once()

    def test_lost_drop_is_never_repeated(self):
        self.replacement()
        self.client.cancel_course.return_value = OFFLINE
        self.assertEqual(self.run_now()['state'], 'failed')
        self.client.cancel_course.assert_called_once()
        self.client.add_course.assert_called_once()
        self.assertEqual(self.client.query_yxkc.call_count, 8)

    def test_reconnect_before_restore(self):
        self.replacement()
        self.client.query_yxkc.side_effect = ([dict(rows=[OLD])] * 4 + [OFFLINE] * 6
                                             + [dict(rows=[])] * 4)
        self.assertEqual(self.run_now()['state'], 'done')
        self.client.cancel_course.assert_called_once()
        self.assertEqual([call.args[0] for call in self.client.add_course.call_args_list],
                         ['new', 'new', 'old'])

    def test_confirm_success_before_skip_or_replace(self):
        for skip in (True, False):
            self.client.add_course.reset_mock()
            self.client.add_course.side_effect = [dict(CONFLICT, code=-2), OK]
            status = self.run_now(skip=skip)
            self.assertEqual((status['success'], status['round']), (1, 1))
            first, second = self.client.add_course.call_args_list
            self.assertEqual(first.args, second.args)
            self.assertEqual(second.kwargs, dict(xklxdm='08', hlct=1))
            self.client.cancel_course.assert_not_called()

    def test_second_reply_supersedes_first_conflict(self):
        self.client.add_course.side_effect = [dict(CONFLICT, code=-2), dict(code=-1, message='已满'), OK]
        self.assertEqual(self.run_now()['round'], 2)
        self.client.query_yxkc.assert_not_called()
        self.client.cancel_course.assert_not_called()

    def test_confirmation_after_cancellation(self):
        self.replacement()
        self.client.add_course.side_effect = [CONFLICT, dict(code=-2), OK]
        self.assertEqual(self.run_now()['success'], 1)
        self.client.cancel_course.assert_called_once()
        self.assertEqual([c.args[0] for c in self.client.add_course.call_args_list], ['new'] * 3)
        self.assertEqual(self.client.add_course.call_args.kwargs['hlct'], 1)

    def test_no_confirmation_on_restore(self):
        self.replacement()
        self.client.add_course.side_effect = [CONFLICT, dict(code=-1), dict(code=-2), OK]
        self.assertEqual(self.run_now()['state'], 'failed')
        self.assertEqual(self.client.add_course.call_count, 3)

    def test_stop_prevents_confirmation(self):
        task = self.task()
        self.client.add_course.side_effect = lambda *a, **kw: (task.stop(), dict(code=-2))[1]
        task.run()
        self.assertEqual(task.state, 'stopped')
        self.client.add_course.assert_called_once()

    def test_uncertain_confirmation_after_drop_never_restores(self):
        self.replacement()
        self.client.add_course.side_effect = [CONFLICT, dict(code=-2), dict(code=-503)]
        self.assertEqual(self.run_now()['state'], 'failed')
        self.assertEqual([c.args[0] for c in self.client.add_course.call_args_list], ['new'] * 3)

    def test_rate_limit_precedes_confirmation(self):
        self.client.add_course.return_value = dict(code=-2, msg='请求过于频繁')
        self.assertEqual(self.run_now()['state'], 'failed')
        self.client.add_course.assert_called_once()

    def test_requested_without_authorization_never_drops(self):
        self.client.add_course.side_effect = [CONFLICT, OK]
        status = self.run_now(requested=['new'], pairs={})
        self.assertEqual(status['excluded'], ['new'])
        self.assertTrue(any('只选不退' in row['text'] for row in status['logs']))
        self.assertEqual(status['success'], 1)
        self.client.cancel_course.assert_not_called()

    def test_restore_once(self):
        self.replacement()
        status = self.run_now()
        self.assertIn('已补回', status['progress']['new'])
        self.client.cancel_course.assert_called_once_with('old', 'class', '原课', xklxdm='02')
        self.assertEqual([c.args[0] for c in self.client.add_course.call_args_list], ['new','new','old'])
        self.assertEqual(self.client.add_course.call_args.kwargs['xklxdm'], '02')

    def test_no_restore_if_either_selected(self):
        for selected in [NEW, OLD]:
            self.client.add_course.reset_mock()
            self.replacement([selected])
            self.run_now()
            self.assertEqual(self.client.add_course.call_count, 2)

    def test_no_repeat_when_restore_fails(self):
        self.replacement()
        self.client.add_course.side_effect = [CONFLICT, dict(code=-1), dict(code=-1)]
        self.assertEqual(self.run_now()['state'], 'failed')
        self.assertEqual(self.client.add_course.call_count, 3)

    def test_ambiguous_original(self):
        self.client.add_course.side_effect = [CONFLICT, OK]
        self.client.query_yxkc.return_value = dict(rows=[OLD, dict(OLD, kcrwdm='other')])
        self.assertEqual(self.run_now()['round'], 2)
        self.client.cancel_course.assert_not_called()

    def test_preview_batch_read_only(self):
        self.client.query_yxkc.return_value = dict(rows=[OLD])
        response = self.app.test_client().post('/api/task/preview', json={
            'items': [NEW, dict(NEW, kcrwdm='other', xqjc='星期三01,02节')]})
        result = response.get_json()
        self.assertEqual(result['previews']['new']['matches'][0]['kcrwdm'], 'old')
        self.assertEqual(result['previews']['other']['status'], 'none')
        self.assertEqual(self.client.query_yxkc.call_count, len(tasks.POOLS))
        self.client.cancel_course.assert_not_called()
        self.client.add_course.assert_not_called()

    def test_no_cancel_if_id_pool_class_or_time_changes(self):
        for changes in [dict(kcrwdm='other'), dict(jxbdm='other'),
                        dict(xqjc='星期三05,06节'), dict(xqjc=''), dict(pool='06')]:
            with self.subTest(changes=changes):
                pool = changes.pop('pool', '02')
                self.client.query_yxkc.side_effect = lambda xklxdm, **kw: dict(
                    rows=[dict(OLD, **changes)] if xklxdm == pool else [])
                self.client.add_course.side_effect = [CONFLICT, OK]
                self.assertEqual(self.run_now()['round'], 2)
                self.client.cancel_course.assert_not_called()

    def test_no_cancel_if_target_time_changes(self):
        self.client.query_yxkc.return_value = dict(rows=[OLD])
        self.client.query_kxkc.return_value = dict(rows=[dict(NEW, xqjc='星期一01,02节')])
        self.client.add_course.side_effect = [CONFLICT, OK]
        self.assertEqual(self.run_now()['round'], 2)
        self.client.cancel_course.assert_not_called()

    def test_skip_wins(self):
        self.client.add_course.return_value = CONFLICT
        self.run_now(skip=True)
        self.client.add_course.assert_called_once()
        self.client.query_yxkc.assert_not_called()

    def test_cancel_failure(self):
        self.replacement()
        self.client.cancel_course.return_value = dict(code=-1)
        self.run_now()
        self.client.add_course.assert_called_once()

    def test_stop_before_cancel(self):
        self.replacement()
        t = self.task()
        self.client.query_kxkc.side_effect = lambda **kw: (t.stop(), dict(rows=[NEW]))[1]
        t.run()
        self.client.cancel_course.assert_not_called()
        self.assertEqual(t.state, 'stopped')

    def test_stop_during_cancel(self):
        self.replacement()
        t = self.task()
        self.client.cancel_course.side_effect = lambda *a, **kw: (t.stop(), OK)[1]
        t.run()
        self.client.add_course.assert_called_once()
        self.assertTrue(any('未确认恢复' in entry['text'] for entry in t.logs))

    def test_unknown_result_never_replayed(self):
        for code in [-401, -429, -502, -503, -409, None]:
            self.client.add_course.reset_mock()
            self.replacement()
            self.client.add_course.side_effect = [CONFLICT, dict(code=code)]
            self.assertEqual(self.run_now()['state'], 'failed')
            self.assertEqual(self.client.add_course.call_count, 2)

    def test_compact_log_keeps_attempt_numbers_and_full_class_details(self):
        self.items = [dict(NEW, kcmc='体育4', kcrwdm=key, jxbmc='健康体能班',
                           teaxms='模拟教师') for key in ['class-a', 'class-b']]
        message = '《体育4》 与 您的《人工智能导论》上课时间有冲突'
        conflict = dict(code=-1, message=message)
        self.client.add_course.side_effect = [conflict, conflict, OK, OK]
        logs = self.run_now(pairs={})['logs']
        self.assertEqual(logs[0]['summary'], '抢课启动，目标 2 门')
        self.assertEqual(len(logs), 6)
        for entry, key in zip(logs[1:3], ['class-a','class-b']):
            self.assertEqual(entry['summary'], '第 1 次尝试 [体育4] (冲突中): ' + message)
            self.assertEqual(entry['level'], 'info')
            self.assertIn(key, entry['text'])
            self.assertIn('模拟教师', entry['text'])
            self.assertIn('code=-1', entry['text'])
        self.assertEqual(logs[3]['summary'], '选课成功: 体育4')
        self.assertEqual(logs[-1]['text'], '全部完成！成功 2门')

    def test_compact_retry_and_stop(self):
        t = self.task(pairs={})
        self.client.add_course.side_effect = [dict(code=-1, message='请确认'), CONFLICT]
        t.wait = lambda seconds: t.stop() if t.round == 2 else None
        t.run()
        logs = t.snapshot()['logs']
        self.assertEqual(logs[1]['summary'], '第 1 次尝试 [目标]: 请确认')
        self.assertIn('第 2 次尝试 [目标] (冲突中)', logs[2]['summary'])
        self.assertEqual(logs[-2]['summary'], '正在停止...')
        self.assertEqual(logs[-1]['text'], '已停止，成功 0/1门')

    def test_skip_has_one_red_row_and_long_message_is_bounded(self):
        message = '与 您的《原课》上课时间有冲突' + '长' * 150
        self.client.add_course.return_value = dict(code=-1, message=message)
        logs = self.run_now(skip=True)['logs']
        self.assertEqual(len(logs), 3)
        self.assertEqual(logs[1]['level'], 'fail')
        self.assertTrue(logs[1]['summary'].startswith('跳过 [目标]: '))
        self.assertTrue(logs[1]['summary'].endswith('…'))
        self.assertIn(message, logs[1]['text'])
        self.assertIn('因时间冲突跳过 1门', logs[-1]['text'])

    def test_diagnostics_distinguish_code_from_time_conflict(self):
        self.client.add_course.side_effect = [dict(code=-2,message='需要本人确认'), dict(CONFLICT, code=-2), OK]
        status = self.run_now(pairs={})
        logs = [row['text'] for row in status['logs'] if 'code=-2' in row['text']]
        self.assertEqual(len(logs), 2)
        self.assertIn('需要本人确认', logs[0])
        self.assertNotIn('时间冲突', logs[0])
        self.assertIn('冲突课程《原课》', logs[1])
        self.assertIn(CONFLICT['message'], logs[1])
        self.assertEqual(status['round'], 2)
        self.client.cancel_course.assert_not_called()

    def test_missing_message_does_not_invent_conflict(self):
        self.client.add_course.return_value = dict(code=-2)
        status = self.run_now(skip=True)
        self.assertTrue(any('code=-2 · 服务端未提供提示' in r['text'] for r in status['logs']))
        self.assertNotIn('冲突', status['progress']['new'])
        self.assertEqual(self.client.add_course.call_count, 2)

    def test_credential_does_not_enter_task_snapshot(self):
        self.client.add_course.side_effect = [
            dict(code=-2, message='与 您的《原课》上课时间有冲突 Cookie: my-secret'),
            dict(code=-1, msg='请检查 https://example.invalid/?ticket=my-secret'),
            dict(code=-1, message='第一行\r\n第二行', data={'token':'my-secret'}), OK]
        status = self.run_now(pairs={})
        self.assertNotIn('my-secret', str(status))
        self.assertTrue(any('第一行 第二行' in r['text'] for r in status['logs']))

    def test_diagnostics_cover_cancel_and_recovery(self):
        self.replacement()
        self.client.cancel_course.return_value = dict(code=-17,message='未到退选时间')
        logs = self.run_now()['logs']
        self.assertTrue(any('退课 ·' in r['text'] and 'code=-17' in r['text']
                            and '未到退选时间' in r['text'] for r in logs))
        self.replacement()
        self.client.cancel_course.return_value = OK
        self.client.add_course.side_effect = [CONFLICT, dict(code=-3,msg='已满'), dict(code=-8,message='无余量')]
        logs = self.run_now()['logs']
        self.assertTrue(any('改选 ·' in r['text'] and 'code=-3' in r['text']
                            and '已满' in r['text'] for r in logs))
        self.assertTrue(any('补选 ·' in r['text'] and 'code=-8' in r['text'] for r in logs))

    def test_group_eliminates_pending_retries(self):
        self.items = [dict(NEW, kcrwdm=k, group='gg' if k!='d' else '') for k in 'abcd']
        self.client.add_course.side_effect = [dict(code=-1, message='已满'), OK, OK]
        status = self.run_now(pairs={})
        self.assertEqual(status['success'], 2)
        self.assertEqual(status['progress']['a'], '同组已选')
        self.assertEqual([c.args[0] for c in self.client.add_course.call_args_list], ['a','b','d'])

    def test_existing_group(self):
        self.items = [dict(NEW, group='g')]
        self.client.query_yxkc.return_value = dict(rows=[NEW])
        self.run_now()
        self.client.add_course.assert_not_called()

    def test_nonnegative_query_code_is_not_logged_as_failure(self):
        self.items = [dict(NEW, group='g')]
        self.client.query_yxkc.return_value = dict(code=1, rows=[])
        status = self.run_now()
        self.assertEqual(status['success'], 1)
        self.assertFalse(any('查询失败' in row['text'] for row in status['logs']))

    def test_incomplete_preflight(self):
        self.items = [dict(NEW, group='g')]
        self.client.query_yxkc.return_value = dict(code=-429)
        self.assertEqual(self.run_now()['state'], 'failed')
        self.client.add_course.assert_not_called()

    def test_legacy_delay_defaults_and_zero(self):
        for options, expected in [({}, (200, 300)), ({'delay':0,'cycle':0}, (0, 300)),
                                  ({'delay':150,'cycle':450}, (150, 450))]:
            state = self.task(**options).snapshot()
            self.assertEqual((state['delay'], state['cycle']), expected)
        for bad in [dict(delay=-1), dict(cycle=-1), dict(delay=True), dict(cycle=1.1)]:
            with self.assertRaises(ValueError):
                self.task(**bad)

    def test_retry_past_ten_rounds_and_wait_after_last_course(self):
        self.client.add_course.side_effect = [dict(code=-1, message='暂不可选')]*11 + [OK]
        t = self.task(delay=150, cycle=450)
        waits = []
        t.wait = waits.append
        t.run()
        self.assertEqual((t.round, t.success, t.state), (12, 1, 'done'))
        self.assertEqual(waits, [0.15, 0.45]*11)

    def test_conflict_without_pair_stays_in_order(self):
        self.items = [dict(NEW,kcrwdm='a'),dict(NEW,kcrwdm='b')]
        self.client.add_course.side_effect = [CONFLICT, OK, OK]
        t = self.task(pairs={}, skip=False, delay=125, cycle=700)
        waits = []
        t.wait = waits.append
        t.run()
        self.assertEqual([c.args[0] for c in self.client.add_course.call_args_list], ['a','b','a'])
        self.assertEqual(waits, [0.125, 0.125, 0.7])
        self.assertEqual(t.success, 2)
        self.client.query_yxkc.assert_not_called()
        self.client.cancel_course.assert_not_called()

    def test_only_cycle_delay_when_course_delay_zero(self):
        self.client.add_course.side_effect = [dict(code=-1, message='上课时间有冲突'), OK]
        t = self.task(pairs={}, delay=0, cycle=1500)
        waits = []
        t.wait = waits.append
        t.run()
        self.assertEqual(waits, [1.5])
        self.assertEqual(t.success, 1)

    def test_stop_during_retry_wait(self):
        self.client.add_course.return_value = dict(code=-1,message='已满')
        t = self.task(delay=0, cycle=30000)
        waiting = threading.Event()
        wait = t.wait
        def observe(seconds):
            waiting.set()
            wait(seconds)
        t.wait = observe
        t.worker.start()
        try:
            self.assertTrue(waiting.wait(1))
        finally:
            t.stop()
            t.worker.join(1)
        self.assertEqual(t.state, 'stopped')
        self.client.add_course.assert_called_once()

    def test_rate_limit_and_uncertain_results_stop(self):
        for reply in [dict(code=-429),dict(code=-1, message='操作过于频繁'),
                      dict(code=-503),dict(code=-502),dict(code=-409),{}]:
            self.client.add_course.reset_mock()
            self.client.add_course.side_effect = [reply, OK]
            self.assertEqual(self.run_now()['state'], 'failed')
            self.client.add_course.assert_called_once()

    def test_renew_only_pending(self):
        self.items = [dict(NEW, kcrwdm=k) for k in 'abc']
        self.client.add_course.side_effect = [OK, dict(code=-401), OK, OK]
        with patch.object(tasks.session_manager, 'renew', return_value=True):
            self.run_now(pairs={})
        self.assertEqual([c.args[0] for c in self.client.add_course.call_args_list], ['a','b','b','c'])

    def test_recovery_counter_resets_after_normal_response(self):
        self.client.add_course.side_effect = [dict(code=-401), dict(code=-1)] * 3 + [OK]
        with patch.object(tasks.session_manager, 'renew', return_value=True) as renew:
            self.assertEqual(self.run_now(pairs={})['success'], 1)
            self.assertEqual(renew.call_count, 3)

    def test_consecutive_auth_failures_still_stop(self):
        self.client.add_course.return_value = dict(code=-401)
        with patch.object(tasks.session_manager, 'renew', return_value=True):
            self.assertEqual(self.run_now(pairs={})['state'], 'failed')
        self.assertEqual(self.client.add_course.call_count, 3)

    def test_stale_start_after_restart(self):
        with self.assertRaises(tasks.Busy):
            self.manager.start(dict(items=tasks.clean_items(self.items), previous='expired'), self.client)
        self.client.add_course.assert_not_called()

    def test_partial_after_drop_never_assumes_both_absent(self):
        self.replacement()
        self.client.query_yxkc.side_effect = [dict(rows=[OLD])] + [dict(rows=[])] * 3 + [
            dict(rows=[], total=1)]
        self.assertEqual(self.run_now()['state'], 'failed')
        self.assertEqual(self.client.add_course.call_count, 2)

    def test_overlap_after_drop_blocks_restore(self):
        self.replacement()
        batch = [dict(kcrwdm=str(n)) for n in range(50)]
        self.client.query_yxkc.side_effect = [dict(rows=[OLD])] + [dict(rows=[])] * 3 + [
            dict(rows=batch, total=51), dict(rows=batch[-1:], total=51)] + [dict(rows=[])] * 3
        self.assertEqual(self.run_now()['state'], 'failed')
        self.assertEqual(self.client.cancel_course.call_count, 1)
        self.assertEqual(self.client.add_course.call_count, 2)

    def test_alternate_message_key(self):
        self.client.add_course.return_value = dict(code=-1, msg=CONFLICT['message'])
        self.assertEqual(self.run_now(skip=True)['progress']['new'], '已跳过冲突')
        self.client.add_course.return_value = dict(code=-1, msg='请求过于频繁')
        self.assertEqual(self.run_now()['state'], 'failed')

    def test_changed_session(self):
        t = self.task()
        tasks.session_manager.get_client.return_value = Mock()
        t.run()
        self.assertEqual(t.state, 'failed')
        self.client.add_course.assert_not_called()

    def test_schedule_expired(self):
        t = self.task(startAt=int(time.time()*1000)+1000)
        with patch.object(tasks.time, 'time', return_value=time.time()+90):
            t.run()
        self.assertEqual(t.state, 'failed')
        self.client.add_course.assert_not_called()

    def test_schedule_runs_once(self):
        t = self.task(startAt=int(time.time()*1000)+1000)
        with patch.object(tasks.time, 'time', return_value=time.time()+2):
            t.run()
        self.client.add_course.assert_called_once()

    def test_two_tabs_and_stale_stop(self):
        payload = dict(items=self.items, startAt=int(time.time()*1000)+60000)
        def launch(_):
            return self.app.test_client().post('/api/task/start', json=payload).status_code
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(launch, range(2))), [200,409])
        tab = self.app.test_client()
        state = tab.get('/api/task').json
        self.assertEqual(state['state'], 'waiting')
        self.assertTrue(tab.get('/api/task?since='+state['version']).json['unchanged'])
        for path in ['task/stop','courses/add','courses/cancel','grab_list']:
            self.assertEqual(tab.post('/api/'+path, json={'id':'old'}).status_code,409)
        self.assertEqual(tab.post('/api/task/stop', json={'id':state['id']}).status_code,200)
        self.manager.current.worker.join(1)
        self.assertEqual(tab.get('/api/task').json['state'], 'stopped')
        self.client.add_course.assert_not_called()

    def test_status_and_stop_not_blocked_by_write(self):
        entered, release = threading.Event(), threading.Event()
        def slow(*a, **kw):
            entered.set()
            release.wait(3)
            return OK
        self.items = [NEW,dict(NEW,kcrwdm='b')]
        self.client.add_course.side_effect = slow
        self.manager.start({'items':tasks.clean_items(self.items)}, self.client)
        try:
            self.assertTrue(entered.wait(1))
            status = self.manager.snapshot()
            self.assertEqual(self.manager.stop(status['id'])['state'], 'stopping')
        finally:
            release.set()
        self.manager.current.worker.join(1)
        self.client.add_course.assert_called_once()
        self.assertEqual(self.manager.snapshot()['state'], 'stopped')

    def test_stale_list_and_invalid_authorization(self):
        for params in [dict(items=[]),dict(pairs={'new':dict(OLD,session_id='wrong')}),
                       dict(pairs={'new':dict(OLD,kcrwdm='new')}),dict(startAt=-1)]:
            with self.assertRaises(ValueError):
                self.task(**params)

    def test_completed_task_rejects_duplicate_start_from_stale_tab(self):
        payload = dict(items=tasks.clean_items(self.items))
        first = self.manager.start(payload, self.client)
        self.manager.current.worker.join(1)
        with self.assertRaises(tasks.Busy):
            self.manager.start(payload, self.client)
        self.client.add_course.assert_called_once()
        second = self.manager.start(dict(payload, previous=first['id']), self.client)
        self.assertNotEqual(first['id'], second['id'])

    def test_log_limit_and_no_replay(self):
        t = self.task()
        for i in range(501):
            t.log(str(i))
        self.assertEqual(len(t.snapshot()['logs']), 500)
        self.assertNotIn('pairs', t.snapshot())
        self.assertEqual(tasks.TaskManager().snapshot()['state'], 'idle')
