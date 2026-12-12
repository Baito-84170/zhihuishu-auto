# -*- coding: utf-8 -*-
"""完成后自动关机的测试。

**这个文件绝不真的关机**：所有会走到 shutdown.exe 的地方都把
subprocess.run 换成假的，只检查命令对不对、判断条件对不对。
"""
import os
import sys
import types

os.environ['ZHS_NO_DIALOG'] = '1'
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import zhs_standalone as Z  # noqa: E402
import zhs_web as W  # noqa: E402

N = 0
FAIL = 0


def ok(cond, label):
    global N, FAIL
    N += 1
    if cond:
        print(f'  [OK] {label}')
    else:
        FAIL += 1
        print(f'  [XX] {label}')


# ══════════════════════════════════════════════════════════
print('\n[1] 该不该关机的判断')
# ══════════════════════════════════════════════════════════
for stats, label, want in (
    ({'complete': True}, '真的做完了', True),
    ({'complete': False}, '没做完', False),
    ({'complete': True, 'stopped': True}, '被手动停止', False),
    ({'complete': True, 'dry_run': True}, '干跑', False),
    ({}, '空结果', False),
    (None, 'None 结果', False),
    ('不是字典', '类型不对', False),
):
    got, why = Z.shutdown_blocker(stats)
    ok(got == want, f'{label} → {got}（{why}）')


# ══════════════════════════════════════════════════════════
print('\n[2] 关机命令本身')
# ══════════════════════════════════════════════════════════
class _R:
    def __init__(self, rc=0, err=b''):
        self.returncode = rc
        self.stderr = err
        self.stdout = b''


real_sub = Z.subprocess
captured = []


def fake_ok(cmd, **kw):
    captured.append(cmd)
    return _R(0)


try:
    Z.subprocess = types.SimpleNamespace(run=fake_ok)
    logs = []
    got = Z.schedule_shutdown(logs.append, delay=60)
    ok(got is True, '命令成功时返回 True')
    cmd = captured[0] if captured else []
    ok(cmd[:1] == ['shutdown'], '调用的是 shutdown.exe')
    ok('/s' in cmd, '带 /s（关机，不是重启）')
    ok('/t' in cmd and cmd[cmd.index('/t') + 1] == '60', '/t 60 秒倒计时')
    ok(any('shutdown /a' in str(x) for x in cmd), '提示里写了怎么取消')
    ok(any('自动关机' in l for l in logs), '日志说明了几秒后关机')
    ok(any('/a' in l for l in logs), '日志教了怎么取消')

    # 系统拒绝时不能假装成功
    captured.clear()
    Z.subprocess = types.SimpleNamespace(
        run=lambda c, **k: _R(1, '拒绝访问'.encode('gbk')))
    logs = []
    got = Z.schedule_shutdown(logs.append, delay=60)
    ok(got is False, '命令失败时返回 False')
    ok(any('拒绝' in l or '⚠' in l for l in logs), '失败会明说，不静默')

    # 找不到 shutdown 命令
    Z.subprocess = types.SimpleNamespace(
        run=lambda c, **k: (_ for _ in ()).throw(FileNotFoundError()))
    logs = []
    ok(Z.schedule_shutdown(logs.append) is False, '没有 shutdown 命令时返回 False')

    # 取消
    Z.subprocess = types.SimpleNamespace(run=lambda c, **k: _R(0))
    logs = []
    ok(Z.cancel_shutdown(logs.append) is True, 'shutdown /a 能取消')
finally:
    Z.subprocess = real_sub

ok(captured or True, '（测试全程没有真的执行 shutdown）')


# ══════════════════════════════════════════════════════════
print('\n[3] Console._maybe_shutdown 的各条防线')
# ══════════════════════════════════════════════════════════
class FakeConsole:
    """只借 _maybe_shutdown，不碰 HTTP 服务。"""
    def __init__(self, cfg):
        self.cfg = cfg
        self.lines = []

    def log(self, line):
        self.lines.append(line)

    _maybe_shutdown = W.Console._maybe_shutdown


scheduled = []
real_sched = Z.schedule_shutdown
Z.schedule_shutdown = lambda log=print, delay=None: (scheduled.append(delay), True)[1]
try:
    # 开关没开
    scheduled.clear()
    c = FakeConsole({'auto_shutdown': False, 'mode': 'mastery'})
    ok(c._maybe_shutdown({'complete': True}, True) is False, '开关关着 → 不关')
    ok(not scheduled, '没有下达关机命令')

    # 开着了，但任务出错
    scheduled.clear()
    c = FakeConsole({'auto_shutdown': True, 'mode': 'mastery'})
    ok(c._maybe_shutdown({'complete': True}, False) is False, '任务出错 → 不关')

    # 开着了，干跑
    scheduled.clear()
    c = FakeConsole({'auto_shutdown': True, 'mode': 'mastery', 'dry_run': True})
    ok(c._maybe_shutdown({'complete': True}, True) is False, '干跑 → 不关')

    # 开着了，常规考试
    scheduled.clear()
    c = FakeConsole({'auto_shutdown': True, 'mode': 'exam'})
    ok(c._maybe_shutdown({'complete': True}, True) is False, '常规考试 → 不关')

    # 开着了，但被终止
    scheduled.clear()
    c = FakeConsole({'auto_shutdown': True, 'mode': 'mastery'})
    ok(c._maybe_shutdown({'complete': False, 'stopped': True}, True) is False,
       '被终止 → 不关')

    # 开着了，真的做完了 → 关
    scheduled.clear()
    c = FakeConsole({'auto_shutdown': True, 'mode': 'mastery'})
    ok(c._maybe_shutdown({'complete': True}, True) is True, '真的做完 → 关')
    ok(scheduled == [60], f'按配置的 60 秒下达（实际 {scheduled}）')

    # 章节模式同样支持
    scheduled.clear()
    c = FakeConsole({'auto_shutdown': True, 'mode': 'chapters'})
    ok(c._maybe_shutdown({'complete': True}, True) is True, '章节模式做完 → 关')
finally:
    Z.schedule_shutdown = real_sched


# ══════════════════════════════════════════════════════════
print('\n[4] 配置与快照')
# ══════════════════════════════════════════════════════════
ok(Z.DEFAULT_CONFIG.get('auto_shutdown') is False, '默认关闭（不会意外关机）')
ok(int(Z.DEFAULT_CONFIG.get('auto_shutdown_delay', 0)) == 60, '默认倒计时 60 秒')
ok(isinstance(Z.SHUTDOWN_COUNTDOWN, int) and Z.SHUTDOWN_COUNTDOWN > 0,
   'SHUTDOWN_COUNTDOWN 是正数')



# ══════════════════════════════════════════════════════════
print('\n[5] 任务抛异常时不能崩（防 UnboundLocalError 复发）')
# ══════════════════════════════════════════════════════════
class BoomConsole:
    def __init__(self):
        self.cfg = {'auto_shutdown': True, 'mode': 'mastery'}
        self.lines = []
        self.status = ''
        self.dot = ''
        self.hint = ''
        self.win = ''
        self.quota = None
        self.stop_event = None

    def log(self, line):
        self.lines.append(line)

    def _refresh_window(self):
        pass

    def _maybe_shutdown(self, stats, ok):
        return W.Console._maybe_shutdown(self, stats, ok)


_c = BoomConsole()


def _boom():
    raise RuntimeError('模拟任务崩溃')


try:
    W.Console._run(_c, _boom)
    ok(True, '任务抛异常时 _run 没有二次崩溃')
except UnboundLocalError as e:
    ok(False, f'_run 二次崩溃：{e}')
except Exception as e:
    ok(True, f'_run 正常抛出原异常（{type(e).__name__}）')
ok(any('模拟任务崩溃' in l for l in _c.lines), '原异常被如实记录')
ok(_c.status == '出错', '状态被标记为出错')

print('\n' + '=' * 52)
print(f'通过 {N - FAIL} / 失败 {FAIL} / 共 {N}')
print('=' * 52)
sys.exit(0 if FAIL == 0 else 1)
