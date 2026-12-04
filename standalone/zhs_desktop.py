#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智慧树答题 · 桌面版（pywebview 原生窗）
================================================================================
为什么这么搭：
    界面用 HTML/CSS 画（好看），窗口用 pywebview 开（真原生窗体，能置顶），
    数据通路仍然走本地 HTTP —— 和浏览器版**完全同一条路**，不多一个失败点。

启动：
    python  zhs_desktop.py
    pythonw zhs_desktop.py            # 不弹控制台
    python  zhs_desktop.py --debug    # 开 WebView2 开发者工具
    python  zhs_desktop.py --browser  # 强制不开原生窗，界面走默认浏览器

两条兜底，都是为了"起不来时别让用户对着一个弹窗干瞪眼"：
    1. 所有重依赖（webview / zhs_web / 核心库）都在 main() 里才 import。
       pythonw 没有控制台，模块级 import 一炸就是"闪一下就没了"，什么都看不到。
       现在任何异常都会被 _fatal() 接住 → 弹 MessageBox + 写 启动失败.log。
    2. 原生窗口这条路断掉（最常见：没装 WebView2，或者 pythonnet / .NET 起不来）
       就自动换成"控制台 + 默认浏览器"，功能一个不少，只是没有置顶。
       浏览器模式由一个新开的控制台窗口承载，关掉那个黑窗口就退出程序。
================================================================================
"""

import argparse
import ctypes
import logging
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOW_TITLE = '智慧树答题'
FAIL_LOG = os.path.join(HERE, '启动失败.log')
RUN_LOG = os.path.join(HERE, '运行日志.log')
MUTEX_NAME = 'Local\\ZhsAssistant-SingleInstance'
_MUTEX_HANDLE = None

# Windows 窗口置顶：直接改扩展样式，不经过 pywebview。
# 为什么不直接用 window.on_top = True —— 那要跨线程回到 UI 线程，
# 从 HTTP 处理线程调用会卡死（实测第二次调用就超时）。SetWindowPos 是线程无关的。
HWND_TOPMOST = ctypes.c_void_p(-1)
HWND_NOTOPMOST = ctypes.c_void_p(-2)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x8
SW_RESTORE = 9
SPI_GETWORKAREA = 0x0030
ERROR_ALREADY_EXISTS = 183

CREATE_NEW_CONSOLE = 0x00000010


class _RECT(ctypes.Structure):
    _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long),
                ('right', ctypes.c_long), ('bottom', ctypes.c_long)]


def rlog(*a):
    """运行日志：出问题时让用户直接把文件发过来，不用猜。

    超过 200KB 就滚一次，不要无限长；但绝不在这里清空 ——
    清空了就没法判断"是不是又开了第二份"。
    """
    line = time.strftime('%Y-%m-%d %H:%M:%S ') + ' '.join(str(x) for x in a)
    say(line)
    try:
        if os.path.exists(RUN_LOG) and os.path.getsize(RUN_LOG) > 200 * 1024:
            try:
                os.replace(RUN_LOG, RUN_LOG + '.old')
            except Exception:
                pass
        with open(RUN_LOG, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def app_version():
    try:
        with open(os.path.join(HERE, 'VERSION'), encoding='utf-8') as f:
            return f.read().strip() or '?'
    except Exception:
        return '?'


# ── 单实例 ─────────────────────────────────────────────────────────────────
# 双击两次 = 两个进程 = 两个都置顶的窗口，一个盖一个，看起来就是窗口
# "自己消失"又在旁边冒出来。用命名互斥体挡住第二个。
def acquire_single_instance():
    global _MUTEX_HANDLE
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = ctypes.c_void_p
        _MUTEX_HANDLE = k32.CreateMutexW(None, False, MUTEX_NAME)
        return k32.GetLastError() != ERROR_ALREADY_EXISTS
    except Exception:
        return True          # 拿不到互斥体就别拦用户


# ── 找窗口 ─────────────────────────────────────────────────────────────────
# 不再用 FindWindowW(类名, 精确标题)：页面里的 <title> 会覆盖标题栏，
# 精确匹配就永远找不到，置顶开关会莫名其妙失效。
# 改成"标题前缀 + 可选进程过滤"，两种模式（原生窗 / Edge 窗口）都能命中。
def _enum_windows(prefix, pid=None):
    u = ctypes.windll.user32
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _lparam):
        try:
            if not u.IsWindowVisible(hwnd):
                return True
            if pid is not None:
                p = ctypes.c_ulong()
                u.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
                if p.value != pid:
                    return True
            n = u.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value.startswith(prefix):
                out.append(hwnd)
        except Exception:
            pass
        return True

    try:
        u.EnumWindows(cb, 0)
    except Exception:
        pass
    return out


def find_own_window(title=WINDOW_TITLE):
    hits = _enum_windows(title, pid=os.getpid())
    if hits:
        return hits[0]
    hits = _enum_windows(title)          # Edge 窗口不在本进程里
    return hits[0] if hits else 0


def find_any_instance_window():
    hits = _enum_windows(WINDOW_TITLE)
    return hits[0] if hits else 0


def close_stale_windows(wait=3.0):
    """关掉"旧版本"留下的窗口。

    互斥体只能拦住新进程，拦不住之前版本已经在跑的 pythonw ——
    v1.0.0/v1.0.1 没有互斥体，那些进程还活着、窗口也还置顶，
    于是仍然互相顶，看起来还是"窗口在飞"。启动时先把它们收干净。
    """
    u = ctypes.windll.user32
    mine = os.getpid()
    stale = {}
    for hwnd in _enum_windows(WINDOW_TITLE):
        p = ctypes.c_ulong()
        try:
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        except Exception:
            continue
        if p.value and p.value != mine:
            stale.setdefault(p.value, []).append(hwnd)

    if not stale:
        return 0

    rlog(f'发现 {len(stale)} 个旧实例窗口 pid={sorted(stale)}，准备关掉')
    WM_CLOSE = 0x0010
    for hwnds in stale.values():
        for hwnd in hwnds:
            try:
                u.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass

    deadline = time.time() + wait
    while time.time() < deadline:
        if not _enum_windows(WINDOW_TITLE):
            break
        time.sleep(0.2)

    left = len(_enum_windows(WINDOW_TITLE))
    rlog(f'旧实例清理完成，还剩 {left} 个同类窗口')
    return len(stale)


def focus_window(hwnd):
    try:
        u = ctypes.windll.user32
        u.ShowWindow(hwnd, SW_RESTORE)
        u.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


# ── 现场取证 / 最小化看门狗 ────────────────────────────────────────────────
# 有台机器上窗口每 2~3 秒被最小化再还原一次（"在屏幕右边飞来飞去"）。
# 本机复现不出来，代码里也没有任何对我们窗口调 minimize 的地方 ——
# 只能是外部程序干的。所以先抓现场：被最小化那一刻谁在前台。
def _clean_text(s, limit=60):
    """窗口标题里什么都有：零宽空格、控制字符、emoji。
    写日志前清一遍，免得日志文件或控制台编码炸掉。"""
    try:
        s = ''.join(ch for ch in s
                    if ch.isprintable() and ch not in '\u200b\u200c\u200d\ufeff')
    except Exception:
        s = ''
    return s[:limit]


def _win_title(hwnd):
    try:
        n = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
    except Exception:
        return ''


def _win_proc(hwnd):
    try:
        pid = ctypes.c_ulong(0)
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return '', 0
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
        if not h:
            return '?', pid.value
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(1024)
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(
                    h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value), pid.value
            return '?', pid.value
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        return '?', 0


def foreground_info():
    """前台窗口是谁 —— 判断"是谁在最小化我们"的关键证据。"""
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return '前台窗口=无'
        title = _clean_text(_win_title(hwnd))
        proc, pid = _win_proc(hwnd)
        return f'前台窗口="{_clean_text(title)}" 进程={proc} pid={pid}'
    except Exception:
        return '前台窗口=读取失败'


def _is_minimized(hwnd):
    try:
        return bool(ctypes.windll.user32.IsIconic(hwnd))
    except Exception:
        return False


def visible_windows_snapshot(limit=20):
    """当前所有可见窗口（标题+进程）。用来找出是谁在动我们的窗口。"""
    rows = []
    for hwnd in _enum_windows(''):
        title = _clean_text(_win_title(hwnd), 40)
        proc, pid = _win_proc(hwnd)
        if not title and not proc:
            continue
        rows.append(f'{title or "(无标题)"}[{proc}:{pid}]')
        if len(rows) >= limit:
            break
    return ' | '.join(rows) if rows else '(读不到)'


def tasklist_snapshot():
    """当前还有几个 python/pythonw 在跑 —— 僵尸进程是最常见的外部干扰源。"""
    try:
        import subprocess
        p = subprocess.run(['tasklist', '/fo', 'csv', '/nh'],
                           capture_output=True, timeout=6)
        text = (p.stdout or b'').decode('gbk', 'replace')
        rows = [ln for ln in text.splitlines()
                if 'python.exe' in ln.lower() or 'pythonw.exe' in ln.lower()]
        if not rows:
            return '没有其它 python 进程'
        pids = []
        for ln in rows[:12]:
            parts = [x.strip('"') for x in ln.split('","')]
            if len(parts) >= 2:
                pids.append(f'{parts[0]}#{parts[1]}')
        return f'{len(rows)} 个 python 进程: ' + ', '.join(pids)
    except Exception as e:
        return f'(读取失败 {type(e).__name__})'


def start_minimize_guard(console, max_fight=5):
    """窗口被外部反复最小化时的处置。

    先还原两次（如果是偶发误触就没事）；30 秒里被压到第 max_fight 次，
    说明是某个后台程序在跟我们抢 —— 继续对抗只会让窗口一直闪，
    所以停下来、留证据、告诉用户去找谁。
    """
    if os.environ.get('ZHS_NO_MINIMIZE_GUARD'):
        return None

    def loop():
        last = 0.0
        hits = 0
        gave_up = False
        while True:
            time.sleep(0.8)
            try:
                if console.stop_event.is_set():
                    return
            except Exception:
                pass
            hwnd = find_own_window()
            if not hwnd or not _is_minimized(hwnd):
                continue
            now = time.time()
            if (now - last) > 30.0:
                hits = 0                      # 跨过 30 秒窗口就重新计数
            hits += 1
            last = now

            if hits == 1:
                rlog('窗口被最小化（第一次，先不干预）。' + foreground_info())
                continue

            if gave_up:
                continue

            if hits < max_fight:
                try:
                    ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
                    set_topmost(hwnd, True)
                    rlog(f'窗口又被最小化，已还原（第 {hits} 次）。' + foreground_info())
                except Exception as e:
                    rlog(f'还原失败：{e}。' + foreground_info())
                continue

            # 有人一直在压 —— 别闪了，留证据然后收手
            gave_up = True
            rlog(f'窗口在 30 秒内被最小化 {hits} 次，判定为外部程序干扰，停止对抗')
            rlog('  当时的前台: ' + foreground_info())
            rlog('  可见窗口: ' + visible_windows_snapshot())
            rlog('  进程: ' + tasklist_snapshot())
            try:
                ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
                set_topmost(hwnd, True)
            except Exception:
                pass

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


def set_topmost(hwnd, on):
    u = ctypes.windll.user32
    u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                               ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               ctypes.c_uint]
    u.SetWindowPos.restype = ctypes.c_bool
    if not u.SetWindowPos(hwnd, HWND_TOPMOST if on else HWND_NOTOPMOST,
                          0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE):
        raise ctypes.WinError()


def window_rect(hwnd):
    """窗口在屏幕上的矩形 (l, t, r, b)，拿不到返回 None。"""
    try:
        r = _RECT()
        if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    return None


def _rect_far(rect, mine, tol=160):
    """窗口跑得离"原位"太远了吗（比容差还远）。"""
    if not rect or not mine:
        return False
    dx = abs(rect[0] - mine[0])
    dy = abs(rect[1] - mine[1])
    return dx > tol or dy > tol


def _is_max_or_off(rect, mine):
    """被最大化 / 被拉到屏幕外 —— 这两种也算"位置被抢了"。"""
    if not rect or not mine:
        return False
    w = rect[2] - rect[0]
    h = rect[3] - rect[1]
    w0 = mine[2] - mine[0]
    h0 = mine[3] - mine[1]
    # 明显变大（最大化）或者整块跑到可视区外
    if w > w0 * 1.35 or h > h0 * 1.35:
        return True
    sw, sh = _work_area()[2], _work_area()[3]
    return rect[2] < 0 or rect[3] < 0 or rect[0] > sw or rect[1] > sh


def start_window_guard(console):
    """
    守住本窗口的位置。

    **这才是"乱飞"的真正原因**：程序在动浏览器窗口的时候
    （`ScreenReader.bring_to_front()` / `maximize()`），`FindWindowW` 之类
    的句柄一旦拿到我们这个壳的 hwnd，就会把壳也 SW_MAXIMIZE / SW_MINIMIZE
    一遍 —— 看起来就是小窗在右边上来下去地飞。两台笔记本都这样，说明跟
    具体机器无关，是我们自己动的手。

    这里做两件事：
      1. 每 1 秒记一次位置，被移动/被最大化/被最小化就立刻摆回去
      2. 每次纠正都写日志（带 hwnd 和矩形），下次能一眼看出是谁干的
    """
    def loop():
        time.sleep(1.5)                       # 等窗口自己摆好位置
        hwnd = find_own_window()
        base = window_rect(hwnd)
        rlog(f'位置守卫启动 hwnd={hwnd} 原位={base}')
        fixed = 0
        while True:
            time.sleep(1.0)
            try:
                if console.stop_event.is_set():
                    return
            except Exception:
                pass
            if not hwnd or not ctypes.windll.user32.IsWindow(hwnd):
                hwnd = find_own_window()
                if not hwnd:
                    continue
                base = window_rect(hwnd)
                continue
            rect = window_rect(hwnd)
            iconic = _is_minimized(hwnd)
            moved = _rect_far(rect, base)
            big = _is_max_or_off(rect, base)
            if not (iconic or moved or big):
                continue
            fixed += 1
            try:
                if iconic:
                    ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
                if moved or big:
                    l, t, r, b = base
                    ctypes.windll.user32.SetWindowPos(
                        hwnd, HWND_TOPMOST, l, t, max(1, r - l), max(1, b - t),
                        SWP_NOACTIVATE)
                else:
                    set_topmost(hwnd, True)
                rlog(f'窗口位置被抢，已摆回原位（第 {fixed} 次）'
                     f' 当前={rect} 原位={base}')
            except Exception as e:
                rlog(f'窗口位置纠正失败：{e}')
            time.sleep(0.4)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


def set_always_on_top(title, on):
    hwnd = find_own_window(title) or find_any_instance_window()
    if not hwnd:
        raise RuntimeError('找不到窗口句柄')
    set_topmost(hwnd, bool(on))


def is_always_on_top(title=WINDOW_TITLE):
    hwnd = find_own_window(title)
    if not hwnd:
        return None
    ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    return bool(ex & WS_EX_TOPMOST)


# ── 窗口摆位 ───────────────────────────────────────────────────────────────
# 高 DPI 或副屏上，用 GetSystemMetrics 直接减，算出来可能在屏幕外：
# 用户看到的就是"窗口只露一条边"甚至完全看不见。改成按工作区夹紧。
def _work_area():
    try:
        r = _RECT()
        if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0,
                                                      ctypes.byref(r), 0):
            return r.left, r.top, r.right - r.left, r.bottom - r.top
    except Exception:
        pass
    return 0, 0, 1920, 1040


def window_geometry():
    """返回 (x, y, w, h)，保证整窗落在工作区内。"""
    wa_x, wa_y, wa_w, wa_h = _work_area()
    w = max(560, min(790, wa_w - 80))
    h = max(430, min(630, wa_h - 80))
    x = wa_x + wa_w - w - 40
    y = wa_y + 60
    x = max(wa_x, min(x, wa_x + wa_w - w))
    y = max(wa_y, min(y, wa_y + wa_h - h))
    return x, y, w, h


def _msgbox(text, title, flags):
    try:
        return ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except Exception:
        return 0


def _fatal(msg):
    """pythonw 下唯一能被用户看见的报错通道。"""
    text = (
        '智慧树助手启动失败。\n\n'
        + msg.strip()[-1200:]
        + '\n\n完整信息已写入：\n' + FAIL_LOG
        + '\n\n点「是」打开日志文件。'
    )
    try:
        with open(FAIL_LOG, 'w', encoding='utf-8') as f:
            f.write(msg)
    except Exception:
        pass
    try:
        sys.stderr.write(msg)
    except Exception:
        pass
    if os.environ.get('ZHS_NO_DIALOG'):      # 自动化测试用，不弹框
        return
    MB_YESNO = 0x04
    MB_ICONERROR = 0x10
    IDYES = 6
    if _msgbox(text, '智慧树答题 · 启动失败', MB_YESNO | MB_ICONERROR) == IDYES:
        try:
            os.startfile(FAIL_LOG)
        except Exception:
            pass


def _notify(title, text):
    """纯提示，不写日志、不中断流程。"""
    if os.environ.get('ZHS_NO_DIALOG'):
        return
    MB_OK = 0x00
    MB_ICONINFORMATION = 0x40
    _msgbox(text, title, MB_OK | MB_ICONINFORMATION)


def say(*a):
    try:
        print(*a)
    except Exception:
        pass


def _safe_shutdown(httpd):
    try:
        httpd.shutdown()
    except Exception:
        pass


def _console_exe():
    """pythonw.exe 自己开不出控制台，换成同目录的 python.exe。"""
    exe = sys.executable
    base = os.path.basename(exe).lower()
    if base.startswith('pythonw'):
        cand = os.path.join(os.path.dirname(exe), 'python.exe')
        if os.path.exists(cand):
            return cand
    return exe


def _relaunch_console(port):
    """在独立控制台里重开一份自己，界面交给默认浏览器。"""
    try:
        import subprocess
        # 父进程持有 UDP/文件句柄都无所谓，控制台是新的，关掉它 = 杀掉子进程
        subprocess.Popen(
            [_console_exe(), os.path.abspath(__file__), '--browser', '--port', str(port)],
            cwd=HERE, creationflags=CREATE_NEW_CONSOLE,
        )
        return True
    except Exception:
        return False


def _fallback_to_console(port, httpd, reason):
    """原生窗口这条路断了：让出端口，另起控制台 + 浏览器继续跑。"""
    _safe_shutdown(httpd)
    if not _relaunch_console(port):
        return False
    _notify(
        '已切换到浏览器模式',
        reason.strip() + '\n\n'
        '原生窗口起不来，已自动换成「控制台 + 浏览器」继续运行，\n'
        '功能完全一样，只是没有「置顶」。\n\n'
        '马上会弹出一个黑色窗口 —— 那是程序本体，不要关它；\n'
        '关掉它就退出程序。界面会自动在浏览器里打开。'
    )
    return True


def _run_browser_mode(port, httpd, console):
    """--browser：不开原生窗，起服务 + 打开默认浏览器。"""
    import webbrowser

    url = f'http://127.0.0.1:{port}/?shell=browser'
    say('=' * 60)
    say(' 智慧树答题 · 浏览器模式')
    say('=' * 60)
    say(f' 界面地址 : {url}')
    say(' 这个是程序本体，不要关；关掉它 = 退出程序')
    say(' 浏览器模式下没有「置顶」功能')
    say('=' * 60)

    try:
        webbrowser.open(url)
    except Exception:
        pass

    try:
        while True:
            time.sleep(0.5)
            ev = getattr(console, 'quit_event', None)
            if ev is not None and ev.is_set():
                break
    except KeyboardInterrupt:
        pass
    finally:
        say('正在退出 ...')
        _safe_shutdown(httpd)


# ── 二级兜底：拿 Edge / Chrome 的 --app 模式当原生窗 ────────────────────────
# pywebview 走的是 pythonnet → .NET，机器上 .NET 或 VC++ 运行库缺一块就整条断。
# 而 Edge 是 WebView2 的前提，几乎必然存在；`--app=` 出来的窗口没有地址栏和
# 标签栏，看着就是一个独立小窗，再用 Win32 设 TOPMOST，置顶也回来了。
PAGE_TITLE = '智慧树答题 · 控制台'


def _find_browser_exe():
    cands = []
    for env in ('PROGRAMFILES(X86)', 'PROGRAMFILES', 'LOCALAPPDATA'):
        base = os.environ.get(env)
        if not base:
            continue
        cands.append(os.path.join(base, r'Microsoft\Edge\Application\msedge.exe'))
        cands.append(os.path.join(base, r'Google\Chrome\Application\chrome.exe'))
    for p in cands:
        if os.path.exists(p):
            return p
    return None


def _launch_app_window(url, w, h, x, y):
    exe = _find_browser_exe()
    if not exe:
        return None
    argv = [
        exe,
        f'--app={url}',
        f'--window-size={w},{h}',
        f'--window-position={x},{y}',
        '--no-first-run',
        '--no-default-browser-check',
    ]
    try:
        import subprocess
        return subprocess.Popen(argv, cwd=HERE)
    except Exception:
        return None


def _window_handle(title):
    """Edge 窗口不在本进程，按标题前缀找。"""
    hits = _enum_windows(title)
    return hits[0] if hits else 0


def _wait_app_window(title, timeout=12.0):
    """Edge 可能把 --app 请求转给已经在跑的进程，所以按窗口标题等，不看进程。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _window_handle(title):
            return True
        time.sleep(0.25)
    return False


def _run_app_window(port, httpd, console, reason):
    """用 Edge/Chrome 的 --app 窗口顶替原生窗。成功接管返回 True。"""
    x, y, w, h = window_geometry()
    url = f'http://127.0.0.1:{port}/?shell=pywebview'   # 这个壳会显示「置顶」开关

    proc = _launch_app_window(url, w, h, x, y)
    if proc is None:
        return False
    if not _wait_app_window(PAGE_TITLE):
        try:
            proc.terminate()
        except Exception:
            pass
        return False
    rlog(f'Edge 兼容窗口已接管 pid={proc.pid} 位置=({x},{y}) 尺寸={w}x{h}')

    # 置顶开关接上：页面上那个开关 → Win32（跟原生窗模式同一套代码）
    def set_top(on):
        set_always_on_top(PAGE_TITLE, bool(on))

    try:
        Handler.top_setter = set_top
    except Exception:
        pass
    try:
        set_always_on_top(PAGE_TITLE, True)
    except Exception:
        pass

    threading.Thread(
        target=_notify,
        args=('已切换到兼容窗口',
              (reason or '原生窗口起不来').strip()[-500:] + '\n\n'
              '原生窗口（pywebview）没起来，已改用 Edge 的独立窗口接管。\n'
              '功能完全一样，「置顶」也能用。\n\n'
              '关掉那个窗口程序就退出。'),
        daemon=True,
    ).start()

    # 窗口关掉就退出：找不到句柄连续 8 秒算关闭
    missing = 0
    try:
        while True:
            time.sleep(1.0)
            try:
                if console.stop_event.is_set():
                    break
            except Exception:
                pass
            if _window_handle(PAGE_TITLE):
                missing = 0
            else:
                missing += 1
                if missing >= 8:
                    break
    except KeyboardInterrupt:
        pass
    finally:
        _safe_shutdown(httpd)
    return True


def main():
    # ---- 后端（只要 bottle）先起来，浏览器模式不依赖 webview ----
    try:
        from zhs_web import Console, Handler, serve
    except Exception as e:
        raise RuntimeError(
            '界面后端模块加载失败（zhs_web.py）。\n'
            f'原始错误：{type(e).__name__}: {e}'
        )

    try:
        import zhs_standalone as _core
    except Exception as e:
        raise RuntimeError(
            '核心模块加载失败（zhs_standalone.py）。\n'
            f'原始错误：{type(e).__name__}: {e}\n\n'
            '常见原因：VC++ 运行库缺失（uiautomation 的 DLL 起不来）、\n'
            '或 comtypes 装坏了。跑一遍「环境自检.cmd」能看到具体是哪一步。'
        )

    ap = argparse.ArgumentParser(description='智慧树答题 · 桌面版')
    ap.add_argument('--config',
                    default=_core.resolve_side_file('config.json'),
                    help='配置文件')
    ap.add_argument('--port', type=int, default=8765, help='内部接口起始端口')
    ap.add_argument('--debug', action='store_true', help='开 WebView2 开发者工具')
    ap.add_argument('--browser', action='store_true',
                    help='不开原生窗口，界面用默认浏览器（原生窗起不来时的兜底）')
    ap.add_argument('--no-top', action='store_true',
                    help='不置顶启动（排查"窗口被外部最小化"时用）')
    args = ap.parse_args()

    # ---- 单实例：双击两次不再叠出两个抢置顶的窗口 ----
    if not acquire_single_instance():
        # 另一个实例可能刚拿到锁、窗口还没建好，等它一下再判断
        hwnd = 0
        deadline = time.time() + 10
        while time.time() < deadline:
            hwnd = find_any_instance_window()
            if hwnd:
                break
            time.sleep(0.3)
        rlog(f'已有实例在运行，本次不再开窗 pid={os.getpid()} 找到窗口={bool(hwnd)}')
        if hwnd:
            focus_window(hwnd)
            _notify('已经在运行了',
                    '智慧树助手已经开着一个窗口，已帮你切过去。\n\n'
                    '重复打开会叠出多个都置顶的窗口，互相顶，'
                    '看起来就像窗口自己在乱跳 —— 所以这里只保留一个。')
        else:
            _notify('已经在运行了',
                    '智慧树助手已经在运行，但没找到它的窗口。\n'
                    '它可能被最小化到任务栏，或者卡在启动中。'
                    '实在不行用任务管理器结束 pythonw.exe 再试。')
        return

    # ---- 收掉之前版本遗留的窗口（它们没有互斥体，拦不住）----
    stale = close_stale_windows()

    rlog(f'=== 启动 v{app_version()} pid={os.getpid()} 参数={vars(args)} ===')
    rlog('进程: ' + tasklist_snapshot())
    if stale:
        threading.Thread(
            target=_notify,
            args=('清理了旧窗口',
                  f'发现 {stale} 个之前启动留下的窗口（旧版本还在后台跑），已帮你关掉。\n\n'
                  '那些旧进程没有"只开一个"的限制，窗口又都是置顶的，'
                  '会互相顶 —— 你之前看到的"窗口自己隐藏、在右边飞来飞去"就是这个。\n\n'
                  '现在只剩当前这一个窗口。'),
            daemon=True,
        ).start()

    console = Console(args.config)
    Handler.console = console

    httpd, port = serve(args.port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    rlog(f'HTTP 服务就绪 127.0.0.1:{port}')

    # ---- 显式要求浏览器模式 ----
    if args.browser:
        return _run_browser_mode(port, httpd, console)

    # ---- 原生窗这条路：任何一步挂了都退到浏览器模式 ----
    try:
        import webview

        # WebView2 的无障碍树被外部 UIA 客户端扫到时，pywebview 会往 stderr 狂刷
        # "CoreWebView2 ... only be accessed from the UI thread"，纯噪音，压掉。
        for _name in ('pywebview', 'webview', ''):
            try:
                logging.getLogger(_name).setLevel(logging.CRITICAL)
            except Exception:
                pass

        x, y, w, h = window_geometry()
        wa = _work_area()
        rlog(f'工作区={wa} 窗口位置=({x},{y}) 尺寸={w}x{h}')
        url = f'http://127.0.0.1:{port}/?shell=pywebview'

        want_top = not (args.no_top or os.environ.get('ZHS_NO_TOPMOST'))
        rlog(f'置顶启动={want_top}')

        window = webview.create_window(
            WINDOW_TITLE,
            url=url,
            width=w, height=h,
            x=x, y=y,
            min_size=(560, 430),
            resizable=True,
            background_color='#0d0e12',
            on_top=want_top,        # ← 真·置顶，默认开
            text_select=True,
            confirm_close=False,
        )

        # 页面上的「置顶」开关 → 真实窗体（Win32，线程无关）
        def set_top(on):
            rlog(f'界面请求置顶={bool(on)}')
            set_always_on_top(WINDOW_TITLE, bool(on))

        Handler.top_setter = set_top

        def on_closing():
            # 别让鼠标留在半路上
            try:
                console.stop_event.set()
            except Exception:
                pass
            # shutdown() 会一直阻塞到 serve_forever 退出；在 UI 线程里直接调用
            # 有可能卡住关窗流程，扔到后台线程最稳。
            threading.Thread(target=_safe_shutdown, args=(httpd,), daemon=True).start()

        try:
            window.events.closing += on_closing
        except Exception:
            pass

        # 窗口到底有没有真的显示出来、什么时候被关 —— 这两条是判断
        # "窗口自己隐藏"到底是没显示、还是被别的窗口盖住的关键证据。
        def _log_min():
            rlog('窗口被最小化 ← ' + foreground_info())

        for ev_name, label in (('shown', '窗口已显示'),
                               ('loaded', '页面已加载'),
                               ('closed', '窗口已关闭')):
            try:
                ev = getattr(window.events, ev_name, None)
                if ev is not None:
                    ev += (lambda *a, _l=label: rlog(_l))
            except Exception:
                pass
        try:
            window.events.minimized += (lambda *a: _log_min())
        except Exception:
            pass
        try:
            window.events.restored += (lambda *a: rlog('窗口已还原（事件）'))
        except Exception:
            pass

        rlog(f'原生窗已创建 {w}x{h} @ ({x},{y})，开始 webview.start()')
        start_minimize_guard(console)
        start_window_guard(console)
        webview.start(debug=args.debug)
        rlog('webview.start() 返回，窗口已关闭')
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        say('原生窗口启动失败：' + f'{type(e).__name__}: {e}')
        say(tb)
        # 二级：Edge / Chrome 的 --app 独立窗口（不需要 pythonnet）
        if _run_app_window(port, httpd, console, tb):
            return
        # 三级：控制台 + 默认浏览器
        if _fallback_to_console(port, httpd, tb):
            return
        raise
    finally:
        _safe_shutdown(httpd)


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        import traceback
        _fatal(traceback.format_exc())
        sys.exit(1)
