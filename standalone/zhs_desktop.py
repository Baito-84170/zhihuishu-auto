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

注意：所有重依赖（webview / zhs_web / 核心库）都放到 main() 里面再 import。
pythonw 没有控制台，模块级 import 一炸就是"闪一下就没了"，什么都看不到。
现在任何异常都会被 _fatal() 接住 → 弹 MessageBox + 写 启动失败.log。
================================================================================
"""

import argparse
import ctypes
import logging
import os
import sys
import threading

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


def _fatal(msg):
    """pythonw 下唯一能被用户看见的报错通道。"""
    text = (
        '智慧树助手启动失败。\n\n'
        + msg.strip()[-1200:]
        + '\n\n完整信息已写入：\n' + FAIL_LOG
        + '\n\n点「否」打开日志文件。'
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
    try:
        MB_YESNO = 0x04
        MB_ICONERROR = 0x10
        IDYES = 6
        if ctypes.windll.user32.MessageBoxW(None, text, '智慧树答题 · 启动失败',
                                            MB_YESNO | MB_ICONERROR) == IDYES:
            try:
                os.startfile(FAIL_LOG)
            except Exception:
                pass
    except Exception:
        pass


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


def main():
    # ---- 重依赖在这里才 import（见文件头说明）----
    try:
        import webview
    except Exception as e:
        raise RuntimeError(
            '缺少 pywebview，界面开不出来。\n'
            f'原始错误：{type(e).__name__}: {e}\n\n'
            '免安装版请确认 runtime\\Lib\\site-packages 里存在 webview 目录；\n'
            '开发环境执行：pip install pywebview'
        )

    # WebView2 的无障碍树被外部 UIA 客户端扫到时，pywebview 会往 stderr 狂刷
    # "CoreWebView2 ... only be accessed from the UI thread"，纯噪音，压掉。
    for _name in ('pywebview', 'webview', ''):
        try:
            logging.getLogger(_name).setLevel(logging.CRITICAL)
        except Exception:
            pass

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
    args = ap.parse_args()

    console = Console(args.config)
    Handler.console = console

    httpd, port = serve(args.port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    sw, sh = _screen_size()
    w, h = 790, 630
    url = f'http://127.0.0.1:{port}/?shell=pywebview'

    try:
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
    except Exception as e:
        raise RuntimeError(
            '创建窗口失败，通常是 WebView2 运行时没装或版本太旧。\n'
            f'原始错误：{type(e).__name__}: {e}\n\n'
            '装一下：https://developer.microsoft.com/microsoft-edge/webview2/'
            '（选「常青独立安装程序 x64」）'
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
    try:
        webview.start(debug=args.debug)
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
