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

# Windows 窗口置顶：直接改扩展样式，不经过 pywebview。
# 为什么不直接用 window.on_top = True —— 那要跨线程回到 UI 线程，
# 从 HTTP 处理线程调用会卡死（实测第二次调用就超时）。SetWindowPos 是线程无关的。
HWND_TOPMOST = ctypes.c_void_p(-1)
HWND_NOTOPMOST = ctypes.c_void_p(-2)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010

CREATE_NEW_CONSOLE = 0x00000010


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


def set_always_on_top(title, on):
    u = ctypes.windll.user32
    u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                               ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               ctypes.c_uint]
    u.SetWindowPos.restype = ctypes.c_bool
    hwnd = u.FindWindowW(None, title)
    if not hwnd:
        raise RuntimeError('找不到窗口句柄')
    if not u.SetWindowPos(hwnd, HWND_TOPMOST if on else HWND_NOTOPMOST,
                          0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE):
        raise ctypes.WinError()


def is_always_on_top(title):
    u = ctypes.windll.user32
    hwnd = u.FindWindowW(None, title)
    if not hwnd:
        return None
    ex = u.GetWindowLongW(hwnd, -20)      # GWL_EXSTYLE
    return bool(ex & 0x8)                 # WS_EX_TOPMOST


def _screen_size():
    try:
        u = ctypes.windll.user32
        return u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    except Exception:
        return 1920, 1080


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


def _launch_app_window(url, w, h, sw):
    exe = _find_browser_exe()
    if not exe:
        return None
    x = max(0, sw - w - 40)
    argv = [
        exe,
        f'--app={url}',
        f'--window-size={w},{h}',
        f'--window-position={x},60',
        '--no-first-run',
        '--no-default-browser-check',
    ]
    try:
        import subprocess
        return subprocess.Popen(argv, cwd=HERE)
    except Exception:
        return None


def _window_handle(title):
    try:
        return ctypes.windll.user32.FindWindowW(None, title)
    except Exception:
        return 0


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
    sw, sh = _screen_size()
    w, h = 790, 630
    url = f'http://127.0.0.1:{port}/?shell=pywebview'   # 这个壳会显示「置顶」开关

    proc = _launch_app_window(url, w, h, sw)
    if proc is None:
        return False
    if not _wait_app_window(PAGE_TITLE):
        try:
            proc.terminate()
        except Exception:
            pass
        return False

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
    args = ap.parse_args()

    console = Console(args.config)
    Handler.console = console

    httpd, port = serve(args.port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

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

        sw, sh = _screen_size()
        w, h = 790, 630
        url = f'http://127.0.0.1:{port}/?shell=pywebview'

        window = webview.create_window(
            WINDOW_TITLE,
            url=url,
            width=w, height=h,
            x=max(0, sw - w - 40), y=60,
            min_size=(560, 430),
            resizable=True,
            background_color='#0d0e12',
            on_top=True,            # ← 真·置顶，默认开
            text_select=True,
            confirm_close=False,
        )

        # 页面上的「置顶」开关 → 真实窗体（Win32，线程无关）
        def set_top(on):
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

        say(f'桌面版启动：窗口 {w}×{h}，置顶已开，内部接口 127.0.0.1:{port}')
        webview.start(debug=args.debug)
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
