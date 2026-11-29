#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智慧树答题 · 桌面版（pywebview 原生窗）
================================================================================
为什么这么搭：
    界面用 HTML/CSS 画（好看），窗口用 pywebview 开（真原生窗体，能置顶），
    数据通路仍然走本地 HTTP —— 和浏览器版**完全同一条路**，不多一个失败点。

    试过 pywebview 的 js_api 桥（window.pywebview.api.xxx），在 WebView2 下
    容易撞线程/时序问题，且置顶开关还得跨线程操作窗体；换成 HTTP 之后
    浏览器版和桌面版共用一份代码，只有"有没有原生窗口"这一点区别。

启动：
    python  zhs_desktop.py
    pythonw zhs_desktop.py            # 不弹控制台
    python  zhs_desktop.py --debug    # 开 WebView2 开发者工具
================================================================================
"""

import argparse
import ctypes
import logging
import os
import sys
import threading

try:
    import webview
except ImportError:
    raise SystemExit('缺少依赖: pip install pywebview')

# WebView2 的无障碍树被外部 UIA 客户端扫到时，pywebview 会往 stderr 狂刷
# "CoreWebView2 ... only be accessed from the UI thread"，纯噪音，压掉。
for _name in ('pywebview', 'webview', ''):
    try:
        logging.getLogger(_name).setLevel(logging.CRITICAL)
    except Exception:
        pass

from zhs_web import Console, Handler, serve

import zhs_standalone as _core


HERE = os.path.dirname(os.path.abspath(__file__))
WINDOW_TITLE = '智慧树答题'

# Windows 窗口置顶：直接改扩展样式，不经过 pywebview。
# 为什么不直接用 window.on_top = True —— 那要跨线程回到 UI 线程，
# 从 HTTP 处理线程调用会卡死（实测第二次调用就超时）。SetWindowPos 是线程无关的。
HWND_TOPMOST = ctypes.c_void_p(-1)
HWND_NOTOPMOST = ctypes.c_void_p(-2)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010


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


def main():
    ap = argparse.ArgumentParser(description='智慧树答题 · 桌面版')
    ap.add_argument('--config',
                    default=_core.resolve_side_file('config.json'),
                    help='配置文件')
    ap.add_argument('--port', type=int, default=8765, help='内部接口起始端口')
    ap.add_argument('--debug', action='store_true', help='开 WebView2 开发者工具')
    args = ap.parse_args()

    console = Console(args.config)
    Handler.console = console

    httpd, port = serve(args.port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    sw, sh = _screen_size()
    w, h = 790, 630
    url = f'http://127.0.0.1:{port}/?shell=pywebview'

    window = webview.create_window(
        '智慧树答题',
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
        console.stop_event.set()
        # shutdown() 会一直阻塞到 serve_forever 退出；在 UI 线程里直接调用
        # 有可能卡住关窗流程，扔到后台线程最稳。
        threading.Thread(target=_safe_shutdown, args=(httpd,), daemon=True).start()

    try:
        window.events.closing += on_closing
    except Exception:
        pass

    print(f'桌面版启动：窗口 790×630，置顶已开，内部接口 127.0.0.1:{port}')
    try:
        webview.start(debug=args.debug)
    finally:
        _safe_shutdown(httpd)


def _safe_shutdown(httpd):
    try:
        httpd.shutdown()
    except Exception:
        pass


if __name__ == '__main__':
    main()
