"""离线回归测试：只使用临时配置、模拟 UI 和本机 HTTP，不调用付费服务。"""
import copy
import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import zhs_desktop as desktop
import zhs_standalone as core
import zhs_web as web


class ConfigFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=core.app_dir())
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'config.json')

    def write(self, data):
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump(data, f)


class ConfigTests(ConfigFixture):
    def test_partial_mastery_keeps_defaults(self):
        self.write({'mastery': {'target_pct': 90}})
        cfg = core.load_config(self.path)
        self.assertEqual(cfg['mastery']['target_pct'], 90)
        self.assertEqual(cfg['mastery']['wait_open'], 2.2)
        self.assertEqual(cfg['mastery']['priority'], 'order')

    def test_bad_config_sections_have_clear_errors(self):
        for raw in ([], {'ai': None}, {'mastery': 'bad'}):
            with self.subTest(raw=raw):
                self.write(raw)
                with self.assertRaises(ValueError):
                    core.load_config(self.path)

    def test_failed_atomic_save_preserves_original(self):
        self.write({'mode': 'exam'})
        with patch.object(core.os, 'replace', side_effect=OSError('locked')):
            with self.assertRaises(OSError):
                core.save_config(self.path, {'mode': 'mastery'})
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(json.load(f), {'mode': 'exam'})
        self.assertEqual(os.listdir(self.tmp.name), ['config.json'])

    def test_successful_atomic_save(self):
        core.save_config(self.path, {'mode': 'mastery', 'note': '中文'})
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['note'], '中文')


class ConsoleTests(ConfigFixture):
    def setUp(self):
        super().setUp()
        self.write({})
        self.console = web.Console(self.path)

    def test_general_mouse_error_is_not_reported_as_failsafe(self):
        logs = []
        self.console.log = logs.append
        def fail():
            raise core.pyautogui.PyAutoGUIException('unable to import pytweening')
        with patch.object(self.console, '_refresh_window'):
            self.console._run(fail)
        self.assertTrue(any('unable to import pytweening' in line for line in logs))
        self.assertFalse(any('触发鼠标紧急停止' in line for line in logs))

    def test_real_failsafe_is_reported_as_emergency_stop(self):
        logs = []
        self.console.log = logs.append
        def fail():
            raise core.pyautogui.FailSafeException('mouse at a corner')
        with patch.object(self.console, '_refresh_window'):
            self.console._run(fail)
        self.assertTrue(any('主屏幕四个角之一' in line for line in logs))
        self.assertTrue(any('FailSafeException' in line for line in logs))

    def test_bank_counter_matches_solver_dictionary(self):
        path = os.path.join(self.tmp.name, 'bank.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'question one': 'A', 'question two': 'B'}, f)
        self.console.cfg['bank_path'] = path
        self.assertEqual(self.console.snapshot()['bank'], 2)

    def test_chapter_mode_can_be_saved_and_shows_auto_submit(self):
        self.assertTrue(self.console.save_mode({'mode': 'chapters'})[0])
        state = self.console.snapshot()
        self.assertEqual(state['mode'], 'chapters')
        self.assertTrue(state['submit'])

    def test_chapter_scan_uses_read_only_chapter_flow(self):
        self.console.cfg['mode'] = 'chapters'
        with patch('zhs_chapters.run_chapters', return_value={'chapters': 0}) as run:
            self.console._job_scan()
        self.assertTrue(run.call_args.args[0]['dry_run'])

    def test_flow_error_is_reflected_in_console_status(self):
        with patch.object(self.console, '_refresh_window'):
            self.console._run(lambda: {'error': '提交未确认'})
        self.assertEqual(self.console.status, '出错')
        self.assertEqual(self.console.hint, '提交未确认')

    def test_chapter_run_temporarily_lowers_assistant_and_restores_topmost(self):
        self.console.cfg['mode'] = 'chapters'
        with patch.object(web.Handler, 'top_setter', Mock()) as setter, \
                patch.object(self.console, '_refresh_window'), \
                patch('zhs_chapters.run_chapters', return_value={}):
            self.console._run(self.console._job_run)
        self.assertEqual([call.args[0] for call in setter.call_args_list], [False, True])

    def test_existing_non_topmost_choice_is_preserved_during_run(self):
        self.console.cfg['mode'] = 'chapters'
        self.console.topmost = False
        with patch.object(web.Handler, 'top_setter', Mock()) as setter, \
                patch.object(self.console, '_refresh_window'), \
                patch('zhs_chapters.run_chapters', return_value={}):
            self.console._run(self.console._job_run)
        setter.assert_not_called()

    def test_topmost_is_restored_even_when_chapter_flow_fails(self):
        self.console.cfg['mode'] = 'chapters'
        with patch.object(web.Handler, 'top_setter', Mock()) as setter, \
                patch.object(self.console, '_refresh_window'), \
                patch('zhs_chapters.run_chapters', side_effect=RuntimeError('test failure')):
            self.console._run(self.console._job_run)
        self.assertEqual([call.args[0] for call in setter.call_args_list], [False, True])
        self.assertEqual(self.console.status, '出错')

    def test_mode_rejects_invalid_values_without_writing(self):
        for field, value in (('mode', []), ('limit', -1), ('target_pct', 101),
                             ('samples', 0), ('auto_submit', 'false'),
                             ('skip_done', 1), ('samples', True)):
            with self.subTest(field=field):
                payload = {'mode': 'mastery', field: value}
                self.assertFalse(self.console.save_mode(payload)[0])
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(json.load(f), {})

    def test_setup_rejects_non_text_fields(self):
        self.assertFalse(self.console.save_ai_setup({'mode': []})[0])
        self.assertFalse(self.console.save_ai_setup({'mode': 'self', 'api_key': 12})[0])

    def test_settings_blocked_while_worker_active(self):
        self.console.worker = SimpleNamespace(is_alive=lambda: True)
        self.assertFalse(self.console.save_mode({'mode': 'mastery'})[0])
        self.assertFalse(self.console.save_ai_setup({'mode': 'reset'})[0])

    def test_simultaneous_start_creates_only_one_worker(self):
        gate, entered = threading.Event(), threading.Event()
        def fake_run(fn):
            entered.set()
            gate.wait(4)
        results = []
        with patch.object(self.console, '_run', side_effect=fake_run):
            callers = [threading.Thread(target=lambda: results.append(
                self.console.act('scan')[0])) for _ in range(8)]
            try:
                for caller in callers:
                    caller.start()
                for caller in callers:
                    caller.join(3)
                self.assertTrue(entered.wait(1))
                self.assertEqual(sum(results), 1)
            finally:
                gate.set()
                if self.console.worker:
                    self.console.worker.join(3)

    def test_stop_does_not_set_quit(self):
        self.console.worker = SimpleNamespace(is_alive=lambda: True)
        self.assertTrue(self.console.act('stop')[0])
        self.assertTrue(self.console.stop_event.is_set())
        self.assertFalse(self.console.quit_event.is_set())

    def test_reset_removes_old_live_balance(self):
        core.QUOTA_LIVE.update(left=19, total=300)
        self.assertTrue(self.console.save_ai_setup({'mode': 'reset'})[0])
        live = core.quota_live()
        self.assertIsNone(live['left'])
        self.assertIsNone(live['total'])
        self.assertFalse(live['master'])

    def test_quota_reply_from_previous_account_ignored(self):
        entered, gate = threading.Event(), threading.Event()
        def fetch(cfg):
            entered.set()
            gate.wait(4)
            return {'left': 19}
        with patch.object(core, 'fetch_quota', side_effect=fetch):
            worker = threading.Thread(target=self.console.refresh_quota)
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                self.console.cfg = copy.deepcopy(self.console.cfg)
                self.console.quota = {'left': 100}
            finally:
                gate.set()
                worker.join(3)
        self.assertEqual(self.console.quota, {'left': 100})


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(dir=core.app_dir())
        cls.previous_console = web.Handler.console
        cls.previous_top = web.Handler.top_setter
        cls.console = web.Console(os.path.join(cls.tmp.name, 'config.json'))
        web.Handler.console = cls.console
        web.Handler.top_setter = None
        cls.server, cls.port = web.serve(0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(3)
        web.Handler.console = cls.previous_console
        web.Handler.top_setter = cls.previous_top
        cls.tmp.cleanup()

    def request(self, path, data, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        try:
            conn.request('POST', path, json.dumps(data),
                         headers=headers or {'X-ZHS': '1', 'Content-Type': 'application/json'})
            response = conn.getresponse()
            return response.status, response.read(), response.getheader('Connection')
        finally:
            conn.close()

    def test_non_object_json_returns_400(self):
        for payload in ([], None, True, 1, 'text'):
            with self.subTest(payload=payload):
                self.assertEqual(self.request('/api/action', payload)[0], 400)

    def test_invalid_action_returns_error(self):
        for action in ([], {}, 1, None):
            with self.subTest(action=action):
                self.assertEqual(self.request('/api/action', {'action': action})[0], 409)

    def test_invalid_setup_returns_400(self):
        self.assertEqual(self.request('/api/setup', {'mode': []})[0], 400)

    def test_invalid_mode_returns_400(self):
        self.assertEqual(self.request('/api/mode', {'mode': []})[0], 400)

    def test_rejected_request_closes_connection(self):
        status, _, connection = self.request('/api/action', {'action': 'stop'},
                                             {'Content-Type': 'application/json'})
        self.assertEqual(status, 403)
        self.assertEqual(connection, 'close')

    def test_state_and_page_smoke(self):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        try:
            conn.request('GET', '/')
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIn(b'<html', response.read())
            conn.request('GET', '/api/state?since=invalid')
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIn('cursor', json.loads(response.read()))
        finally:
            conn.close()


class QuotaAndDryRunTests(unittest.TestCase):
    def test_regular_exam_stops_on_captcha(self):
        cfg = copy.deepcopy(core.DEFAULT_CONFIG)
        reader = Mock()
        reader.connect.return_value = True
        solver = SimpleNamespace(bank={}, stats={'bank': 0, 'ai': 0, 'miss': 0})
        with patch.object(core, 'ScreenReader', return_value=reader), \
                patch.object(core, 'Solver', return_value=solver), \
                patch.object(core, 'Clicker'), \
                patch.object(core, 'looks_like_exam', return_value=True), \
                patch.object(core, 'has_captcha', return_value=True), \
                patch.object(core, 'answer_page') as answer:
            result = core.run_loop(cfg, log=lambda _: None)
        self.assertTrue(result['stopped'])
        answer.assert_not_called()

    def test_submission_respects_stop_before_click(self):
        with patch.object(core, 'click_item') as click:
            self.assertFalse(core.submit_quiz(Mock(), Mock(), log=lambda _: None,
                                              should_stop=lambda: True))
        click.assert_not_called()

    def test_submission_reports_confirmation_click_failure(self):
        submit = {'text': '提交', 'cx': 100, 'cy': 100}
        confirm = {'text': '确定', 'cx': 200, 'cy': 200, 'w': 60, 'y': 180}
        reader = Mock()
        reader.read.side_effect = [[submit], [confirm]]
        with patch.object(core, 'has_captcha', return_value=False), \
                patch.object(core, 'find_submit_button', return_value=submit), \
                patch.object(core, 'sleep_interruptible', return_value=True), \
                patch.object(core, 'click_item', side_effect=[True, False]):
            self.assertFalse(core.submit_quiz(reader, Mock(), log=lambda _: None))

    def test_own_key_never_calls_quota_endpoint(self):
        cfg = copy.deepcopy(core.DEFAULT_CONFIG)
        cfg['ai'].update(mode='self', api_key='fake-test-key')
        with patch.object(core.urllib.request, 'urlopen') as request:
            self.assertIsNone(core.fetch_quota(cfg))
        request.assert_not_called()

    def test_unknown_quota_does_not_crash_preflight(self):
        cfg = copy.deepcopy(core.DEFAULT_CONFIG)
        cfg['ai']['mode'] = 'author'
        with patch.object(core, 'fetch_quota', return_value={'total': 300}):
            self.assertTrue(core.preflight_quota(cfg, log=lambda _: None))

    def test_dry_run_does_not_exit_quiz(self):
        cfg = copy.deepcopy(core.DEFAULT_CONFIG)
        cfg.update(mode='mastery', dry_run=True)
        reader = Mock()
        reader.connect.return_value = True
        with patch.object(core, 'ScreenReader', return_value=reader), \
                patch.object(core, 'Solver'), patch.object(core, 'Clicker'), \
                patch.object(core, 'looks_like_mastery', return_value=False), \
                patch.object(core, 'looks_like_mastery_exam', return_value=True), \
                patch.object(core, 'exit_mastery_exam', return_value=False) as exit_quiz:
            core.run_mastery_loop(cfg, log=lambda _: None)
        exit_quiz.assert_not_called()


class MouseMotionTests(unittest.TestCase):
    def test_smooth_motion_works_without_optional_pytweening(self):
        # 使用真实 pyautogui 路径计算，拦截所有鼠标硬件调用。
        clicker = core.Clicker({'smooth_move': True})
        with patch.object(core.pyautogui.platformModule, '_position', return_value=(100, 100)), \
                patch.object(core.pyautogui.platformModule, '_moveTo') as move, \
                patch.object(core.pyautogui, 'click') as click, \
                patch.object(core.pyautogui, 'easeOutQuad', side_effect=AssertionError('optional dependency used')), \
                patch.object(core.random, 'uniform', return_value=0.2), \
                patch.object(core.time, 'sleep'):
            clicker.click(500, 300)
            move.assert_called_with(500, 300)
            click.assert_called_once()
            clicker.hover(600, 400)
            move.assert_called_with(600, 400)
        # pyautogui 自带的瞬时 FAILSAFE 已关闭：换分辨率/高 DPI 的机器上
        # SetCursorPos 被夹到 (0,0) 会误触发急停，改由 start_corner_guard 判定。
        self.assertFalse(core.pyautogui.FAILSAFE)

    def test_corner_guard_sets_stop_on_dwell(self):
        """真正按住左上角不动，应该把 stop 置位。"""
        stop = threading.Event()
        with patch.object(core, 'cursor_pos', return_value=(0, 0)), \
                patch.object(core.time, 'sleep'), \
                patch.object(core, 'CORNER_HOLD', 0.0):
            core.start_corner_guard(stop, log=lambda _: None)
            for _ in range(200):
                if stop.is_set():
                    break
                time.sleep(0.01)
        self.assertTrue(stop.is_set(), '光标停在左上角应触发停止')

    def test_corner_guard_ignores_elsewhere(self):
        """光标不在角上，绝不应该停。"""
        stop = threading.Event()
        with patch.object(core, 'cursor_pos', return_value=(800, 600)), \
                patch.object(core, 'CORNER_HOLD', 0.0):
            core.start_corner_guard(stop, log=lambda _: None)
            time.sleep(0.4)
        self.assertFalse(stop.is_set(), '光标不在左上角不应触发停止')

    def test_safe_target_rejects_non_browser(self):
        """_safe_target 是"小窗乱飞"的根因防线：非浏览器进程一律拒。"""
        self.assertFalse(core._safe_target(0))
        self.assertFalse(core._safe_target(-1))
        self.assertFalse(core._safe_target(999999))
        self.assertNotIn('pythonw.exe', core.BROWSER_PROCS)
        self.assertIn('msedge.exe', core.BROWSER_PROCS)

    def test_maximize_refuses_stale_handle(self):
        """句柄失效时必须直接放弃，不能拿它去 ShowWindow。"""
        sr = core.ScreenReader()
        sr.win = SimpleNamespace(NativeWindowHandle=999999)
        self.assertFalse(sr.maximize())
        self.assertFalse(sr.bring_to_front(tries=1))
        sr.win = None
        self.assertFalse(sr.maximize())
        self.assertFalse(sr.bring_to_front(tries=1))


class DesktopTests(unittest.TestCase):
    def test_minimize_is_observed_without_restore_or_topmost(self):
        quit_event = Mock()
        quit_event.wait.side_effect = [False, False, False, True]
        console = SimpleNamespace(quit_event=quit_event, stop_event=threading.Event())
        console.stop_event.set()  # 任务曾停止不应该关闭窗口观察线程
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(desktop, 'find_own_window', return_value=123), \
                patch.object(desktop, '_is_minimized', return_value=True), \
                patch.object(desktop, 'foreground_info', return_value='test'), \
                patch.object(desktop, 'rlog') as log, \
                patch.object(desktop, 'set_topmost') as top, \
                patch.object(desktop.ctypes.windll.user32, 'ShowWindow') as restore:
            worker = desktop.start_minimize_guard(console)
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(log.call_count, 1)
            top.assert_not_called()
            restore.assert_not_called()

    def test_compatibility_window_survives_task_stop_and_has_top_control(self):
        console = SimpleNamespace(quit_event=threading.Event(), stop_event=threading.Event())
        console.stop_event.set()
        setter = web.Handler.top_setter
        self.addCleanup(setattr, web.Handler, 'top_setter', setter)
        handles = Mock(side_effect=[123] + [0] * 8)
        server = Mock()
        with patch.object(desktop, 'window_geometry', return_value=(0, 0, 790, 630)), \
                patch.object(desktop, '_launch_app_window', return_value=SimpleNamespace(pid=1)), \
                patch.object(desktop, '_wait_app_window', return_value=True), \
                patch.object(desktop, '_window_handle', handles), \
                patch.object(desktop, '_notify'), patch.object(desktop, 'rlog'), \
                patch.object(desktop, 'set_always_on_top') as top, \
                patch.object(desktop.time, 'sleep'):
            self.assertTrue(desktop._run_app_window(8765, server, console, 'test'))
            self.assertEqual(handles.call_count, 9)
            self.assertTrue(callable(web.Handler.top_setter))
            web.Handler.top_setter(False)
            top.assert_called_with(desktop.PAGE_TITLE, False)
        server.shutdown.assert_called_once()
        server.server_close.assert_called_once()

    def test_browser_handoff_releases_mutex_before_relaunch(self):
        order = []
        server = Mock()
        with patch.object(desktop, '_safe_shutdown', side_effect=lambda _: order.append('shutdown')), \
                patch.object(desktop, 'release_single_instance', side_effect=lambda: order.append('unlock')), \
                patch.object(desktop, '_relaunch_console', side_effect=lambda *a: order.append('launch') or True) as launch, \
                patch.object(desktop, '_notify'):
            self.assertTrue(desktop._fallback_to_console(8765, server, 'test', 'custom.json'))
        self.assertEqual(order, ['shutdown', 'unlock', 'launch'])
        launch.assert_called_once_with(8765, 'custom.json')

    def test_browser_relaunch_preserves_custom_config(self):
        with patch('subprocess.Popen') as launch:
            self.assertTrue(desktop._relaunch_console(8765, 'custom.json'))
        argv = launch.call_args.args[0]
        self.assertIn('--browser', argv)
        self.assertEqual(argv[argv.index('--config') + 1], os.path.abspath('custom.json'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
