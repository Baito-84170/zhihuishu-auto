# -*- coding: utf-8 -*-
"""桌面壳的纯逻辑测试：不弹窗、不开窗、不碰桌面。

覆盖这次的两个改动：
  · 窗口摆位必须被夹进工作区（高 DPI / 副屏上算到屏幕外，就是"窗口只露一条边"）
  · 单实例互斥体（重复双击叠出多个都置顶的窗口，就会互相顶成"飞来飞去"）
"""
import os
import subprocess
import sys

os.environ['ZHS_NO_DIALOG'] = '1'
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import zhs_desktop as d  # noqa: E402

N = 0


def ok(cond, label):
    global N
    assert cond, '✗ ' + label
    N += 1
    print(f'  [OK] {label}')


# ------------------------------------------------------------ 窗口摆位夹紧
real_wa = d._work_area
cases = [
    # (工作区, 期望：整窗在内)
    ((0, 0, 1920, 1040), '标准 1080p'),
    ((0, 0, 1366, 728), '小笔记本'),
    ((0, 0, 3840, 2100), '4K 缩放'),
    ((1920, 0, 1920, 1040), '副屏（起点不在 0）'),
    ((0, 0, 700, 500), '极小工作区（比窗口还小）'),
    ((-1920, 0, 1920, 1040), '左侧副屏（负坐标）'),
]
try:
    for wa, label in cases:
        d._work_area = lambda _wa=wa: _wa
        x, y, w, h = d.window_geometry()
        left, top, width, height = wa
        inside = (x >= left and y >= top
                  and x + w <= left + width and y + h <= top + height)
        ok(inside, f'{label}: ({x},{y}) {w}x{h} 完整落在 {wa} 内')
        ok(w >= 560 and h >= 430, f'{label}: 不小于最小尺寸')
finally:
    d._work_area = real_wa

# 默认工作区下窗口应该靠右
d._work_area = lambda: (0, 0, 1920, 1040)
x, y, w, h = d.window_geometry()
ok(x + w > 1920 / 2, f'默认靠右侧摆放 x={x}')
ok(1920 - (x + w) == 40, f'右边留 40px 边距，实际 {1920 - (x + w)}')
d._work_area = real_wa

# ------------------------------------------------------------ 单实例互斥体
_hold = d.acquire_single_instance()
if not _hold:
    # 已经有真程序在跑（或上次测试的进程没退干净），互斥体被占着。
    # 这不是产品 bug —— 说清楚原因，跳过相关断言，别报红误导。
    print('  [SKIP] 单实例断言跳过：已经有智慧树助手在运行')
    print('         先关掉它（或结束残留的 pythonw.exe）再跑本测试')
else:
    ok(True, '第一次获取单实例：成功')
    again = d.acquire_single_instance()
    ok(again is False, '同一进程再获取：判定为已在运行')

    # 换一个进程去抢，必须也判定"已在运行"
    code = ('import sys;sys.path.insert(0,%r);import zhs_desktop as d;'
            'print(d.acquire_single_instance())' % HERE)
    p = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    ok(p.stdout.strip() == 'False',
       f'另一个进程获取：判定为已在运行（输出 {p.stdout.strip()!r}）')

# ------------------------------------------------------------ 窗口枚举
ok(isinstance(d._enum_windows('绝不存在的标题前缀-xyz'), list),
   '_enum_windows 正常返回列表')
ok(d._enum_windows('绝不存在的标题前缀-xyz') == [],
   '匹配不到的标题返回空列表')

# ------------------------------------------------------------ 旧实例清理
real_enum = d._enum_windows
d._enum_windows = lambda *a, **k: []
try:
    ok(d.close_stale_windows(wait=0.1) == 0, '没有旧窗口时 close_stale_windows 返回 0')
finally:
    d._enum_windows = real_enum

# ------------------------------------------------------------ 现场取证
info = d.foreground_info()
ok('前台窗口' in info, f'foreground_info 可用：{info[:40]}…')
ok(d._win_title(0) == '', '_win_title(无效句柄) 返回空串')
ok(d._is_minimized(0) is False, '_is_minimized(无效句柄) 返回 False')
ok('python' in d.tasklist_snapshot(), 'tasklist_snapshot 能读进程')
snap = d.visible_windows_snapshot(5)
ok(isinstance(snap, str) and len(snap) > 0, 'visible_windows_snapshot 有输出')
ok('\u200b' not in snap and '\ufeff' not in snap, '快照里没有零宽字符')
ok(d._clean_text('\u200babc\u200d', 10) == 'abc', '_clean_text 清掉零宽字符')
ok(d._clean_text('x' * 100, 10) == 'x' * 10, '_clean_text 按长度截断')

os.environ['ZHS_NO_MINIMIZE_GUARD'] = '1'
ok(d.start_minimize_guard(None) is None, 'ZHS_NO_MINIMIZE_GUARD 可关闭看门狗')
del os.environ['ZHS_NO_MINIMIZE_GUARD']

# ------------------------------------------------------------ 版本 / 日志
ver = d.app_version()
ok(ver[0].isdigit() and ver.count('.') == 2, f'读到版本号 v{ver}')

logp = d.RUN_LOG
old = None
if os.path.exists(logp):
    old = open(logp, encoding='utf-8').read()
d.rlog('单测写入一行')
ok(os.path.exists(logp) and '单测写入一行' in open(logp, encoding='utf-8').read(),
   'rlog 能写运行日志')
if old is None:
    os.remove(logp)
else:
    with open(logp, 'w', encoding='utf-8') as f:
        f.write(old)

print(f'\n全部通过：{N} 项')
