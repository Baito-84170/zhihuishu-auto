#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智慧树答题 · 本地网页控制台
================================================================================
浏览器里开一个 http://127.0.0.1:PORT/ 的控制台，界面用 HTML/CSS 画，
好看得多的同时**不引入任何新依赖**（http.server 是标准库）。

启动：
    python zhs_web.py                  # 起服务并自动打开浏览器
    python zhs_web.py --no-browser     # 只起服务
    python zhs_web.py --port 8765

和 zhs_gui.py（tkinter 版）共用同一套核心：zhs_standalone.run_loop()。
两者选一个用就行，不冲突。
================================================================================
"""

import argparse
import json
import os
import sys
import threading
import traceback
import webbrowser
from functools import wraps
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import zhs_standalone as core


HERE = os.path.dirname(os.path.abspath(__file__))
# 打包成 exe 后 webui.html 在解压目录里，不是 exe 旁边
HTML_PATH = os.path.join(core.resource_dir(), 'webui.html')

MAX_LINES = 2000          # 内存里最多留多少行日志


def serialized_control(fn):
    """让检查空闲、读取配置、启动任务成为一个完整操作。"""
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        with self._control_lock:
            return fn(self, *args, **kwargs)
    return wrapped


# ══════════════════════════════════════════════════════════════════
#  日志着色（和 tk 版同一套规则，前端按 class 上色）
# ══════════════════════════════════════════════════════════════════
def tag_for(line):
    s = line.lstrip()
    if s.startswith(('✅', '✔')):
        return 'ok'
    if s.startswith(('⚠', '⏹')):
        return 'warn'
    if s.startswith(('✗', '❌')):
        return 'err'
    if s.startswith('───'):
        return 'round'
    if s.startswith('──'):
        return 'dim'
    if s.startswith(('→', '↻', '将点')) or '→' in s[:10]:
        return 'arrow'
    return 'norm'


# ══════════════════════════════════════════════════════════════════
class Console:
    """一份运行状态 + 一个后台线程。HTTP 线程只读写内存，不碰 UIA。"""

    def __init__(self, cfg_path):
        self.cfg_path = core.resolve_side_file(cfg_path)
        self.cfg = core.load_config(self.cfg_path)
        self.stop_event = threading.Event()
        self.quit_event = threading.Event()
        self.worker = None
        self._lock = threading.Lock()
        self._control_lock = threading.RLock()
        self.topmost = True
        self._lines = []          # [(seq, text, tag)]
        self.seq = 0
        self.status = '就绪'
        self.hint = '先「扫描」确认识别，再「干跑」，最后才「开始」'
        self.dot = ''
        self.win = ''
        self.quota = None        # 额度码剩余次数，界面用
        self.log('就绪。可以开工了 —— 先点「扫描」，它只读页面、不动鼠标。')

        # 后台查一次余额，别卡住启动
        def _q():
            if not core.needs_ai_setup(self.cfg):
                self.refresh_quota()
        threading.Thread(target=_q, daemon=True).start()

    # ── 状态 ────────────────────────────────────────────────────
    @property
    def busy(self):
        return bool(self.worker and self.worker.is_alive())

    def log(self, line):
        line = str(line)
        try:
            with self._lock:
                self.seq += 1
                self._lines.append((self.seq, line, tag_for(line)))
                if len(self._lines) > MAX_LINES:
                    del self._lines[:len(self._lines) - MAX_LINES]
        except Exception:
            pass
        if sys.stdout is not None:
            try:
                print(line, flush=True)
            except Exception:
                pass

    def _bank_count(self):
        try:
            p = core.resolve_side_file(self.cfg.get('bank_path'), 'bank.json')
            with open(p, encoding='utf-8') as f:
                data = json.load(f)
            return len(data) if isinstance(data, dict) else 0
        except Exception:
            return 0

    def _mastery_done_count(self):
        """上次跑了多少个知识点（mastery_state.json 里的 done 条数）。"""
        try:
            st = core.load_mastery_state(self.cfg)
            return len(st.get('done') or [])
        except Exception:
            return 0

    def snapshot(self, since=0):
        with self._lock:
            lines = [list(t) for t in self._lines if t[0] > since]
            cursor = self.seq
        return {
            'status': self.status,
            'hint': self.hint,
            'dot': self.dot,
            'busy': self.busy,
            'win': self.win,
            'ai': bool(self.cfg.get('ai', {}).get('enabled')),
            'bank': self._bank_count(),
            'verify': bool(self.cfg.get('verify_before_click', True)),
            'submit': self.cfg.get('mode') == 'chapters' or bool(self.cfg.get('auto_submit')),
            'mode': (self.cfg.get('mode') or 'exam'),
            'mastery': {
                'auto_submit': bool((self.cfg.get('mastery') or {}).get('auto_submit', True)),
                'limit': int((self.cfg.get('mastery') or {}).get('limit_per_run') or 0),
                'skip_done': bool((self.cfg.get('mastery') or {}).get('skip_done', True)),
                'target_pct': int((self.cfg.get('mastery') or {}).get('target_pct', 100)),
                'done': self._mastery_done_count(),
            },
            'samples': int((self.cfg.get('ai') or {}).get('samples') or 1),
            'auto_shutdown': bool(self.cfg.get('auto_shutdown')),
            'quota': (self._quota_view()
                      if (self.cfg.get('ai') or {}).get('mode') == 'author' else None),
            'setup': {
                'needed': core.needs_ai_setup(self.cfg),
                'mode': (self.cfg.get('ai') or {}).get('mode') or '',
                'base_url': (self.cfg.get('ai') or {}).get('base_url') or '',
                'model': (self.cfg.get('ai') or {}).get('model') or '',
                'relay': (self.cfg.get('ai') or {}).get('relay_url') or '',
                'relay_code': (self.cfg.get('ai') or {}).get('relay_code') or '',
                'has_key': bool((self.cfg.get('ai') or {}).get('api_key')),
            },
            'lines': lines,
            'cursor': cursor,
        }

    def _quota_view(self):
        """
        界面上的额度显示。

        优先用响应头里带回的实时值（core.QUOTA_LIVE）—— 每答一题就会更新，
        不用额外再发查询请求；拿不到才退回上次查到的快照。
        """
        base = self.quota or {}
        live = core.quota_live()
        left = live.get('left')
        if left is None:
            left = base.get('left')
        total = base.get('total')
        if total is None:
            total = live.get('total')
        # 作者码：left=-1 / master=True → 界面显示 ∞
        master = bool(live.get('master') or base.get('master')
                      or (left is not None and left < 0))
        return {'left': left, 'total': total, 'used': base.get('used'),
                'master': master}

    def clear(self):
        with self._lock:
            self._lines.clear()

    # ── 首次启动向导：把选择写回 config.json ────────────────────
    @serialized_control
    def save_ai_setup(self, payload):
        if self.busy:
            return False, '任务运行中，请先终止再修改 AI 设置'
        if not isinstance(payload, dict) or any(
                not isinstance(payload[k], str) for k in
                ('mode', 'api_key', 'base_url', 'model', 'relay_url', 'relay_code')
                if k in payload):
            return False, 'AI 设置字段必须是字符串'
        mode = (payload.get('mode') or '').strip()
        if mode not in ('self', 'author', 'reset'):
            return False, 'mode 只能是 self / author / reset'

        try:
            with open(self.cfg_path, encoding='utf-8') as f:
                raw = json.load(f)
        except FileNotFoundError:
            raw = {}
        except Exception as e:
            return False, f'读不了 config.json: {e}'

        if mode == 'reset':
            # 清掉配置，让 needs_ai_setup 变回 True，向导会自己弹出来
            ai = raw.setdefault('ai', {})
            ai['mode'] = ''
            ai['api_key'] = ''
            ai['relay_code'] = ''
            ai['enabled'] = False
            try:
                core.save_config(self.cfg_path, raw)
            except Exception as e:
                return False, f'写不了 config.json: {e}'
            self.cfg = core.load_config(self.cfg_path)
            self.quota = None
            core.QUOTA_LIVE.update(left=None, total=None, master=False)
            self.log('↺ AI 设置已清除，等下会重新弹出向导')
            return True, 'reset'

        ai = raw.setdefault('ai', {})
        ai['enabled'] = True

        if mode == 'self':
            key = (payload.get('api_key') or '').strip()
            if not key:
                return False, '没填 API key'
            ai['mode'] = 'self'
            ai['api_key'] = key
            ai['base_url'] = (payload.get('base_url') or
                              ai.get('base_url') or
                              'https://api.deepseek.com/chat/completions').strip()
            ai['model'] = (payload.get('model') or ai.get('model') or 'deepseek-chat').strip()
        else:
            relay = (payload.get('relay_url') or '').strip()
            code = (payload.get('relay_code') or '').strip().upper()
            if not relay:
                return False, '没填中转地址'
            if not code:
                return False, '没填额度码'
            ai['mode'] = 'author'
            ai['relay_url'] = relay
            ai['relay_code'] = code
            ai['api_key'] = ''          # 作者模式客户端不留任何 key

        try:
            core.save_config(self.cfg_path, raw)
        except Exception as e:
            return False, f'写不了 config.json: {e}'

        self.cfg = core.load_config(self.cfg_path)
        self.quota = None
        core.QUOTA_LIVE.update(left=None, total=None, master=False)
        if mode == 'author':
            threading.Thread(target=self.refresh_quota, daemon=True).start()
        if mode == 'self':
            self.log('✅ AI 来源已设置：你自己的 key')
        else:
            q = self.quota or {}
            left = q.get('left')
            self.log('✅ AI 来源已设置：额度码 ' + ai['relay_code'] +
                     (f'（剩余 {left} 次）' if left is not None else '（余额待确认）'))
        return True, 'saved'

    def refresh_quota(self):
        """查一次剩余额度，界面用它显示"还能问几次"。只读，不扣次数。"""
        cfg = self.cfg
        try:
            quota = core.fetch_quota(cfg)
        except Exception:
            quota = None
        with self._control_lock:
            # 慢请求返回时，用户可能已经换了码；旧余额不能覆盖新设置。
            if self.cfg is cfg:
                self.quota = quota
                core.QUOTA_LIVE.update(left=(quota or {}).get('left'),
                                       total=(quota or {}).get('total'),
                                       master=bool((quota or {}).get('master')))
        return quota

    # ── 模式切换：exam / mastery，写回 config.json ────────────────
    @serialized_control
    def save_mode(self, payload):
        if self.busy:
            return False, '任务运行中，请先终止再修改模式'
        if not isinstance(payload, dict) or not isinstance(payload.get('mode'), str):
            return False, 'mode 必须是字符串'
        mode = (payload.get('mode') or '').strip().lower()
        if mode in ('kp', '掌握度'):
            mode = 'mastery'
        if mode not in ('exam', 'mastery', 'chapters', 'scroll'):
            return False, 'mode 只能是 exam / scroll / mastery / chapters'

        try:
            with open(self.cfg_path, encoding='utf-8') as f:
                raw = json.load(f)
        except FileNotFoundError:
            raw = {}
        except Exception as e:
            return False, f'读不了 config.json: {e}'

        raw['mode'] = mode

        for key in ('auto_submit', 'skip_done', 'auto_shutdown'):
            if key in payload and not isinstance(payload[key], bool):
                return False, f'{key} 必须是布尔值'
        for key, low, high in (('limit', 0, None), ('target_pct', 50, 100),
                               ('samples', 1, 9)):
            if key in payload:
                value = payload[key]
                if (type(value) is not int or value < low or
                        (high is not None and value > high)):
                    return False, f'{key} 超出范围或不是整数'

        # 顺带把掌握度那几个开关一起存下来
        m = raw.setdefault('mastery', {})
        for k_in, k_cfg, cast in (
            ('auto_submit', 'auto_submit', bool),
            ('skip_done', 'skip_done', bool),
            ('limit', 'limit_per_run', int),
            ('target_pct', 'target_pct', int),
        ):
            if k_in in payload:
                try:
                    m[k_cfg] = cast(payload[k_in])
                except Exception:
                    pass

        # 自洽采样次数：同一题问几次取多数票。开高了更准，token 也跟着翻倍
        if 'samples' in payload:
            try:
                raw.setdefault('ai', {})['samples'] = max(1, min(9, int(payload['samples'])))
            except Exception:
                pass

        # 完成后自动关机（顶层开关，掌握度/章节共用）
        if 'auto_shutdown' in payload:
            raw['auto_shutdown'] = bool(payload['auto_shutdown'])
            self.log('⏻ 完成后自动关机：' + ('开' if raw['auto_shutdown'] else '关'))

        try:
            core.save_config(self.cfg_path, raw)
        except Exception as e:
            return False, f'写不了 config.json: {e}'

        self.cfg = core.load_config(self.cfg_path)
        names = {'exam': '常规考试', 'mastery': '知识点掌握度', 'chapters': '章节作业全自动'}
        self.log('✅ 模式已切换：' + names[mode])
        return True, mode

    # ── 动作 ────────────────────────────────────────────────────
    @serialized_control
    def act(self, action):
        if not isinstance(action, str):
            return False, 'action 必须是字符串'
        if action == 'clear':
            self.clear()
            return True, 'cleared'
        if action == 'stop':
            if self.busy:
                self.stop_event.set()
                self.log('⏹ 收到停止请求，正在收手…')
                self.status, self.dot = '停止中…', 'warn'
                return True, 'stopping'
            return False, '没有正在跑的任务'

        jobs = {
            'scan': (self._job_scan, '扫描中…'),
            'dry': (self._job_dry, '干跑中…'),
            'run': (self._job_run, '运行中…'),
        }
        if action not in jobs:
            return False, 'unknown action'
        if self.busy:
            return False, 'busy'

        fn, status = jobs[action]
        self.stop_event.clear()
        try:
            self.cfg = core.load_config(self.cfg_path)
        except Exception as e:
            self.log(f'✗ 配置读不了: {type(e).__name__}: {e}')
            self.status, self.dot = '配置错误', 'err'
            return False, 'config'

        self.status, self.dot, self.hint = status, 'busy', ''
        self.worker = threading.Thread(target=self._run, args=(fn,), daemon=True)
        self.worker.start()
        return True, status

    def _run(self, fn):
        # UIA 走 COM，新线程要自己初始化，否则 "尚未调用 CoInitialize"
        com_inited = False
        try:
            import comtypes
            comtypes.CoInitialize()
            com_inited = True
        except Exception:
            pass

        ok = True
        restore_top = None
        # result 必须先初始化：fn() 抛异常时它永远不会被赋值，
        # 而 finally 里要用它判断"做完了没有"——不初始化就是
        # UnboundLocalError，把原本的错误盖掉。
        result = None
        try:
            if (getattr(fn, '__name__', '') == '_job_run' and self.cfg.get('mode') == 'chapters'
                    and self.topmost and Handler.top_setter is not None):
                try:
                    restore_top = Handler.top_setter
                    restore_top(False)
                    self.log('运行期间暂时取消助手置顶，避免遮挡题目；结束后恢复')
                except Exception:
                    restore_top = None
            self._refresh_window()
            # 急停改由我们自己判：光标在左上角**停留** 0.6 秒才算。
            # pyautogui 自带 FAILSAFE 已被关掉（换分辨率/高 DPI 的机器上
            # SetCursorPos 被夹到 (0,0) 会误触发）。
            core.start_corner_guard(self.stop_event, self.log)
            result = fn()
            if isinstance(result, dict) and result.get('error'):
                ok = False
                self.hint = result['error']
        except Exception as e:
            ok = False
            name = type(e).__name__
            if isinstance(e, core.pyautogui.FailSafeException):
                self.log('⏹ 触发鼠标紧急停止保护（主屏幕四个角之一），已停止')
                self.log(f'  原始错误: {name}: {e}')
            else:
                self.log(f'✗ 出错: {name}: {e}')
                for ln in traceback.format_exc().splitlines()[-6:]:
                    self.log('  ' + ln[:118])
        finally:
            if restore_top is not None and self.topmost:
                try:
                    restore_top(True)
                except Exception:
                    pass
            if com_inited:
                try:
                    import comtypes
                    comtypes.CoUninitialize()
                except Exception:
                    pass
            self.status = '就绪' if ok else '出错'
            self.dot = 'ok' if ok else 'err'
            if ok:
                self.hint = '先「扫描」确认识别，再「干跑」，最后才「开始」'
            # 跑完刷一次余额 —— 界面上的"还剩几次"要跟着动
            try:
                if (self.cfg.get('ai') or {}).get('mode') == 'author':
                    self.refresh_quota()
                    q = self.quota or {}
                    if q.get('left') is not None:
                        self.log(f'💰 额度剩余 {q["left"]} / {q.get("total")} 次')
            except Exception:
                pass

            # ── 完成后自动关机 ──
            # 硬条件：ok（没抛异常）+ 任务自己报告 complete。
            # 用户点了「终止」、碰到验证码、额度用完、到次数上限都不会走到这里。
            self._maybe_shutdown(result if isinstance(result, dict) else None, ok)

    def _maybe_shutdown(self, stats, ok):
        """
        任务真正做完后自动关机。

        安全边界（任何一条不满足就绝不关）：
          · 配置里 auto_shutdown 开着
          · 本次任务没抛异常
          · 任务自己报告 complete=True（被停/出错/验证码/额度用完都不算）
          · 不是干跑
        下达命令后还有 60 秒可以 `shutdown /a` 反悔，界面里会说清楚。
        """
        if not self.cfg.get('auto_shutdown'):
            return False
        if not ok:
            self.log('ℹ 自动关机已跳过：本次任务出错')
            return False
        if self.cfg.get('dry_run'):
            self.log('ℹ 自动关机已跳过：干跑不关机')
            return False
        if (self.cfg.get('mode') or 'exam') == 'exam':
            self.log('ℹ 自动关机已跳过：常规考试模式判断不了"真的考完了"，'
                     '只有掌握度 / 章节模式会关机')
            return False
        yes, why = core.shutdown_blocker(stats or {})
        if not yes:
            self.log(f'ℹ 自动关机已跳过：{why}')
            return False
        delay = int(self.cfg.get('auto_shutdown_delay', 60) or 0)
        return core.schedule_shutdown(self.log, delay=delay)

    def _refresh_window(self):
        try:
            rd = core.ScreenReader(self.cfg['browser_keyword'])
            if rd.connect_window():
                self.win = (rd.win.Name or '').replace('\u200b', '')[:110]
            else:
                self.win = ''
        except Exception:
            self.win = ''

    # ── 三个任务 ────────────────────────────────────────────────
    def _job_scan(self):
        if self.cfg.get('mode') == 'chapters':
            from zhs_chapters import run_chapters
            cfg = dict(self.cfg, dry_run=True)
            return run_chapters(cfg, should_stop=self.stop_event.is_set, log=self.log)
        if self.cfg.get('mode') == 'scroll':
            # 长页面模式只读当前视图，不滚动 —— 让用户先确认识别对不对
            self.log('── 扫描当前页面（长页面模式，只读不滚）──')
            n = core.probe_mode(self.cfg, log=self.log)
            self.log(f'── 扫描结束：{n} 道题 ──')
            if n == 0:
                self.log('没识别到题。确认题目页是【当前激活的标签页】，不是后台标签。')
            return
        self.log('── 扫描当前页面 ──')
        n = core.probe_mode(self.cfg, log=self.log)
        self.log(f'── 扫描结束：{n} 道题 ──')
        if n == 0:
            self.log('没识别到题。确认题目页是【当前激活的标签页】，不是后台标签。')

    def _job_dry(self):
        cfg = dict(self.cfg)
        cfg['dry_run'] = True
        if cfg.get('mode') == 'chapters':
            from zhs_chapters import run_chapters
            return run_chapters(cfg, should_stop=self.stop_event.is_set, log=self.log)
        if cfg.get('mode') == 'scroll':
            self.log('── 干跑：长页面滚动模式，不滚动、不点击 ──')
            return core.run_scroll_loop(cfg, config_submit=False,
                                        should_stop=self.stop_event.is_set,
                                        log=self.log)
        if (cfg.get('mode') or 'exam') == 'mastery':
            self.log('── 干跑：会滚动和悬浮读取掌握度，不答题、不提交 ──')
            core.run_mastery_loop(cfg, should_stop=self.stop_event.is_set, log=self.log)
            return
        self.log('── 干跑：只识别+算答案，不动鼠标（只看当前一屏）──')
        core.run_loop(cfg, once=True, should_stop=self.stop_event.is_set, log=self.log)

    def _job_run(self):
        cfg = dict(self.cfg)
        cfg['dry_run'] = False
        if cfg.get('mode') == 'chapters':
            from zhs_chapters import run_chapters
            self.log('── 章节作业全自动：答题 → 保存 → 提交 → 下一章 ──')
            return run_chapters(cfg, should_stop=self.stop_event.is_set, log=self.log)
        if cfg.get('mode') == 'scroll':
            self.log('── 实点开始：长页面滚动模式（逐题滚动作答）──')
            return core.run_scroll_loop(cfg, should_stop=self.stop_event.is_set,
                                        log=self.log)
        if (cfg.get('mode') or 'exam') == 'mastery':
            self.log('── 实点开始：知识点掌握度模式 ──')
            core.run_mastery_loop(cfg, should_stop=self.stop_event.is_set, log=self.log)
            return
        self.log('── 实点开始 ──')
        core.run_loop(cfg, should_stop=self.stop_event.is_set, log=self.log)


# ══════════════════════════════════════════════════════════════════
class Handler(BaseHTTPRequestHandler):
    console = None
    # 桌面版会挂一个 setter 上来，让页面上的「置顶」开关能控制真实窗体
    top_setter = None
    server_version = 'ZHSConsole/1.0'
    protocol_version = 'HTTP/1.1'

    # ── 输出 ──
    def _send(self, code, body, ctype, extra=None):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if code >= 400:
            # 拒绝请求时正文可能尚未消费，不能留给下一个 HTTP 请求解析。
            self.close_connection = True
            self.send_header('Connection', 'close')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False), 'application/json; charset=utf-8')

    def _html(self):
        try:
            with open(HTML_PATH, encoding='utf-8') as f:
                self._send(200, f.read(), 'text/html; charset=utf-8')
        except FileNotFoundError:
            self._send(500, f'缺少 {HTML_PATH}', 'text/plain; charset=utf-8')

    # ── 路由 ──
    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ('/', '/index.html'):
            return self._html()
        if u.path == '/api/state':
            raw = (parse_qs(u.query).get('since') or ['0'])[0]
            try:
                since = int(raw)
            except ValueError:
                since = 0
            return self._json(self.console.snapshot(since))
        if u.path == '/favicon.ico':
            self.send_response(204)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        self._send(404, 'not found', 'text/plain; charset=utf-8')

    def do_POST(self):
        u = urlparse(self.path)
        if u.path not in ('/api/action', '/api/top', '/api/setup', '/api/mode'):
            return self._send(404, 'not found', 'text/plain; charset=utf-8')

        # 防 CSRF：任何网页都能往 127.0.0.1 发 POST，而带自定义头的跨源请求
        # 会先走 CORS 预检 —— 这里既不回 CORS 头也不处理 OPTIONS，就被浏览器挡掉了。
        if self.headers.get('X-ZHS') != '1':
            return self._send(403, 'missing X-ZHS header', 'text/plain; charset=utf-8')

        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > 4096:
            return self._send(413 if n > 4096 else 400, 'bad length', 'text/plain; charset=utf-8')

        try:
            payload = json.loads(self.rfile.read(n) or b'{}')
        except Exception:
            return self._send(400, 'bad json', 'text/plain; charset=utf-8')
        if not isinstance(payload, dict):
            return self._json({'ok': False, 'msg': '请求正文必须是 JSON 对象'}, 400)

        if u.path == '/api/top':
            if not isinstance(payload.get('on'), bool):
                return self._json({'ok': False, 'msg': 'on 必须是布尔值'}, 400)
            if Handler.top_setter is None:
                return self._json({'ok': False, 'msg': '当前不是桌面版'}, 409)
            try:
                Handler.top_setter(bool(payload.get('on')))
                self.console.topmost = bool(payload['on'])
                return self._json({'ok': True})
            except Exception as e:
                return self._json({'ok': False, 'msg': f'{type(e).__name__}: {e}'}, 500)

        if u.path == '/api/setup':
            ok, msg = self.console.save_ai_setup(payload)
            return self._json({'ok': ok, 'msg': msg}, 200 if ok else 400)

        if u.path == '/api/mode':
            ok, msg = self.console.save_mode(payload)
            return self._json({'ok': ok, 'msg': msg}, 200 if ok else 400)

        action = payload.get('action')
        ok, msg = self.console.act(action)
        return self._json({'ok': ok, 'msg': msg}, 200 if ok else 409)

    def log_message(self, *args):
        pass    # 别把每个轮询都打到控制台


# ══════════════════════════════════════════════════════════════════
class QuietServer(ThreadingHTTPServer):
    """
    WebView2 / 浏览器每次轮询完都会直接掐连接，socketserver 就把
    ConnectionResetError 的整段堆栈打到 stderr。纯噪音，这里吞掉。
    """
    daemon_threads = True

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError,
                            BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def serve(start_port, host='127.0.0.1', tries=20):
    last = None
    for port in range(start_port, start_port + tries):
        try:
            httpd = QuietServer((host, port), Handler)
            return httpd, httpd.server_port
        except OSError as e:
            last = e
            continue
    raise SystemExit(f'端口 {start_port}~{start_port + tries - 1} 都占用了: {last}')


def main():
    ap = argparse.ArgumentParser(description='智慧树答题 · 网页控制台')
    # 不能写死 HERE/config.json —— 用户配置现在可能在
    # %LOCALAPPDATA%\ZHS-Assistant\，由 core 去解析
    ap.add_argument('--config', default='config.json', help='配置文件')
    ap.add_argument('--port', type=int, default=8765, help='起始端口（占用则自动往后找）')
    ap.add_argument('--no-browser', action='store_true', help='不自动打开浏览器')
    args = ap.parse_args()

    if not os.path.exists(HTML_PATH):
        raise SystemExit(f'找不到界面文件: {HTML_PATH}')

    console = Console(args.config)
    Handler.console = console

    httpd, port = serve(args.port)
    url = f'http://127.0.0.1:{port}/'
    print(f'控制台已启动: {url}')
    print('按 Ctrl+C 退出')

    if not args.no_browser:
        threading.Thread(target=lambda: webbrowser.open(url), daemon=True).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print('\n退出')
    finally:
        console.stop_event.set()
        httpd.server_close()


if __name__ == '__main__':
    main()
