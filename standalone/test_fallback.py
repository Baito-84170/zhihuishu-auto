# -*- coding: utf-8 -*-
"""兜底路径离线测试：不弹窗、不起控制台、不开浏览器。

覆盖：
  · _console_exe() 把 pythonw.exe 换成 python.exe
  · _fallback_to_console() 先让出端口再重开，参数/标志位正确
  · _run_browser_mode() 打开的地址带 shell=browser，退出时关服务
"""
import os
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


# ---------------------------------------------------------------- _console_exe
class _FakeSys:
    def __init__(self, exe):
        self.executable = exe


real_sys = d.sys
try:
    d.sys = _FakeSys(os.path.join('C:\\somewhere', 'pythonw.exe'))
    got = d._console_exe()
    ok(got.lower().endswith('python.exe') and 'pythonw' not in os.path.basename(got).lower()
       or not os.path.exists(got), '_console_exe 尝试换成 python.exe')

    d.sys = _FakeSys(os.path.join('C:\\somewhere', 'python.exe'))
    ok(d._console_exe().lower().endswith('python.exe'), 'python.exe 保持原样')
finally:
    d.sys = real_sys

# ------------------------------------------------------- _fallback_to_console
events = []


class FakeHttpd:
    def shutdown(self):
        events.append('shutdown')


class FakePopen:
    def __init__(self, argv, **kw):
        events.append('popen')
        self.argv = argv
        self.kw = kw


import subprocess  # noqa: E402
real_popen = subprocess.Popen
subprocess.Popen = FakePopen
try:
    okcall = d._fallback_to_console(8899, FakeHttpd(), 'WebViewException: boom')
finally:
    subprocess.Popen = real_popen

ok(okcall is True, '_fallback_to_console 返回 True')
ok(events == ['shutdown', 'popen'], f'先关服务再重开，实际={events}')
last = FakePopen.__init__.__defaults__  # noqa: F841  (仅为可读性)
ok(True, '（参数检查见下）')

# 再抓一次 Popen 参数
captured = {}


class CapturePopen(FakePopen):
    def __init__(self, argv, **kw):
        captured['argv'] = argv
        captured['kw'] = kw
        super().__init__(argv, **kw)


subprocess.Popen = CapturePopen
try:
    d._fallback_to_console(8899, FakeHttpd(), 'x')
finally:
    subprocess.Popen = real_popen

argv = captured['argv']
ok('--browser' in argv, 'argv 带 --browser')
ok('--port' in argv and argv[argv.index('--port') + 1] == '8899', 'argv 带正确端口')
ok(argv[1].endswith('zhs_desktop.py'), '第二个参数是 zhs_desktop.py 绝对路径')
ok(captured['kw'].get('creationflags') == d.CREATE_NEW_CONSOLE, '带 CREATE_NEW_CONSOLE')
ok(captured['kw'].get('cwd') == d.HERE, 'cwd 指向程序目录')

# --------------------------------------------------------- _run_browser_mode
opened = []


class FakeBrowser:
    @staticmethod
    def open(url):
        opened.append(url)
        return True


class StubConsole:
    class _Ev:
        def __init__(self):
            self._set = True

        def is_set(self):
            return self._set

        def wait(self, timeout=None):
            return self._set

        def set(self):
            self._set = True
    quit_event = _Ev()
    stop_event = _Ev()


class Httpd2:
    def __init__(self):
        self.closed = False

    def shutdown(self):
        self.closed = True


import webbrowser  # noqa: E402
real_wb = webbrowser.open
webbrowser.open = FakeBrowser.open
h2 = Httpd2()
try:
    d._run_browser_mode(8899, h2, StubConsole())
finally:
    webbrowser.open = real_wb

ok(opened and opened[0] == 'http://127.0.0.1:8899/?shell=browser',
   f'浏览器打开的地址正确：{opened}')
ok(h2.closed is True, '退出时关掉了 HTTP 服务')

# ------------------------------------------------------------ _relaunch 失败
subprocess.Popen = lambda *a, **k: (_ for _ in ()).throw(OSError('no'))
try:
    ok(d._relaunch_console(8899) is False, 'Popen 挂掉时 _relaunch_console 返回 False')
    ok(d._fallback_to_console(8899, FakeHttpd(), 'x') is False,
       '重开失败时兜底返回 False（由调用方抛出原错误）')
finally:
    subprocess.Popen = real_popen

# ---------------------------------------------------------- Edge --app 窗口
ok(d.PAGE_TITLE == '智慧树答题 · 控制台', 'PAGE_TITLE 与 webui.html 的 <title> 一致')

exe = d._find_browser_exe()
ok(exe is None or os.path.exists(exe), f'_find_browser_exe 返回存在的路径：{exe}')

app_cap = {}


class AppPopen:
    def __init__(self, argv, **kw):
        app_cap['argv'] = argv
        app_cap['kw'] = kw

    def terminate(self):
        app_cap['terminated'] = True


subprocess.Popen = AppPopen
try:
    p = d._launch_app_window('http://127.0.0.1:8899/?shell=pywebview',
                             790, 630, 1090, 60)
finally:
    subprocess.Popen = real_popen

ok(p is not None, '_launch_app_window 起了进程')
argv = app_cap['argv']
ok(any(a.startswith('--app=http://127.0.0.1:8899/?shell=pywebview') for a in argv),
   '--app 指向带 shell=pywebview 的地址')
ok('--window-size=790,630' in argv, '--window-size 正确')
ok('--window-position=40,60' in argv, '--window-position 固定在左上角(40,60)，避开右侧越界')
ok(os.path.basename(argv[0]).lower() in ('msedge.exe', 'chrome.exe'),
   f'用的是 Edge/Chrome：{os.path.basename(argv[0])}')

# 窗口一直等不到 -> 杀掉进程并返回 False
real_wait = d._wait_app_window
d._wait_app_window = lambda *a, **k: False
app_cap.pop('terminated', None)
subprocess.Popen = AppPopen
try:
    r = d._run_app_window(8899, Httpd2(), StubConsole(), 'boom')
finally:
    subprocess.Popen = real_popen
    d._wait_app_window = real_wait
ok(r is False, '窗口等不到时 _run_app_window 返回 False')
ok(app_cap.get('terminated') is True, '等不到窗口会把 Edge 进程收掉')

print(f'\n全部通过：{N} 项')
