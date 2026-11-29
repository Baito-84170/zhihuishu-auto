# -*- coding: utf-8 -*-
"""
把浏览器窗口强制提到前台。
Windows 有前台窗口锁（SetForegroundWindow 在无用户输入时会失败），
这里用 AttachThreadInput 把本线程挂到当前前台线程的输入队列上绕过限制。
"""
import sys
import ctypes
from ctypes import wintypes

sys.stdout.reconfigure(encoding='utf-8')

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

SW_RESTORE = 9
SW_SHOW = 5


def force_foreground(hwnd: int) -> bool:
    fg = user32.GetForegroundWindow()
    if fg == hwnd:
        return True

    tid_fg = user32.GetWindowThreadProcessId(fg, None)
    tid_me = kernel32.GetCurrentThreadId()

    attached = False
    if tid_fg and tid_fg != tid_me:
        attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))

    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(hwnd, SW_SHOW)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(tid_me, tid_fg, False)

    return user32.GetForegroundWindow() == hwnd


def find_edge_hwnd():
    """用 UIA 找 Edge 窗口句柄"""
    import uiautomation as auto
    auto.SetGlobalSearchTimeout(2.0)
    root = auto.GetRootControl()
    for w in root.GetChildren():
        try:
            if 'Chrome_WidgetWin' not in (w.ClassName or ''):
                continue
            nm = (w.Name or '').replace('\u200b', '').lower()
            if 'edge' in nm:
                return int(w.NativeWindowHandle), (w.Name or '')
        except Exception:
            pass
    return None, None


def main():
    hwnd, name = find_edge_hwnd()
    if not hwnd:
        print('❌ 没找到 Edge 窗口')
        return 1

    print(f'Edge 窗口: hwnd=0x{hwnd:X}  {name.replace(chr(0x200b),"")[:60]}')
    fg_before = user32.GetForegroundWindow()
    print(f'当前前台: 0x{fg_before:X}')

    ok = force_foreground(hwnd)
    print(f'置前台结果: {"成功" if ok else "失败"}')

    fg_after = user32.GetForegroundWindow()
    print(f'现在前台: 0x{fg_after:X}  {"✅ 是 Edge" if fg_after == hwnd else "❌ 不是 Edge"}')
    return 0 if ok else 2


if __name__ == '__main__':
    sys.exit(main())
